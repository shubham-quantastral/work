"""Data layer: S3 sync of the option chains, and the derived caches.

Derived tables (config.CACHE_DIR, built once from every expiry file):
  forward_<INDEX>.parquet : 1-min option-implied forward (put-call parity, median
                            over the strikes nearest ATM) from the nearest expiry
                            strictly after the day -> the chart the signals use
  lots_<INDEX>.parquet    : lot size per (expiry, date), inferred from volumes

The simulation reads the trading expiry's chain only on days with a signal.
"""
from __future__ import annotations

import re
import threading
import time as _time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime
from functools import lru_cache

import numpy as np
import pandas as pd

import config as C


def log(msg: str) -> None:
    print(f"[{datetime.now():%H:%M:%S}] {msg}", flush=True)


def hhmm(s: str) -> int:
    """'HH:MM' -> minutes after midnight."""
    h, m = s.split(":")[:2]
    return int(h) * 60 + int(m)


def mm_str(m: int) -> str:
    return f"{m // 60:02d}:{m % 60:02d}"


S_OPEN, S_CLOSE = hhmm(C.SESSION_OPEN), hhmm(C.SESSION_CLOSE)
N_MIN = S_CLOSE - S_OPEN + 1


def _sched(schedule, d):
    d = pd.Timestamp(d)
    v = schedule[0][1]
    for start, x in schedule:
        if d >= pd.Timestamp(start):
            v = x
    return v


def stt_rate(d) -> float:
    return _sched(C.STT_SCHEDULE, d)


def exch_rate(index: str, d) -> float:
    return _sched(C.EXCH_TXN_SCHEDULE[C.INDICES[index]["exchange"]], d)


# ----------------------------------------------------------------- download
def _s3_sync(bucket, prefix, dst_dir, key_filter, force=False):
    import boto3

    s3 = boto3.client("s3")
    log(f"listing s3://{bucket}/{prefix} ...")
    keys = []
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
        keys += [(o["Key"], o["Size"]) for o in page.get("Contents", []) if key_filter(o["Key"])]

    def dst_of(key):
        return dst_dir / key.rsplit("/", 1)[-1]

    todo = [(k, sz) for k, sz in keys if force or not dst_of(k).exists() or dst_of(k).stat().st_size != sz]
    total = sum(sz for _, sz in todo) / 1e6
    log(f"  {len(keys)} files on S3, {len(keys) - len(todo)} already local, {len(todo)} to download ({total:,.0f} MB)")
    if not todo:
        return len(keys)
    lock, done, t0 = threading.Lock(), {"n": 0, "mb": 0.0}, _time.time()

    def get(item):
        key, size = item
        tmp = dst_of(key).with_suffix(".part")
        s3.download_file(bucket, key, str(tmp))
        tmp.rename(dst_of(key))
        with lock:
            done["n"] += 1
            done["mb"] += size / 1e6
            log(f"  [{done['n']}/{len(todo)}] {dst_of(key).name} {size / 1e6:,.1f} MB "
                f"({done['mb']:,.0f}/{total:,.0f} MB, {done['mb'] / max(_time.time() - t0, 1e-9):.1f} MB/s)")

    dst_dir.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(8) as ex:
        list(ex.map(get, todo))
    return len(keys)


def sync_from_s3(indices, force: bool = False) -> None:
    for ix in indices:
        n = _s3_sync(C.S3_BUCKET, C.CHAIN_S3_PREFIX.format(index=ix), C.CHAIN_DIR / ix,
                     lambda k, ix=ix: bool(_file_re(ix).search(k)), force)
        log(f"synced {n} {ix} chain files -> {C.CHAIN_DIR / ix}")


# ----------------------------------------------------------------- chain files
def _file_re(index: str):
    return re.compile(rf"{C.INDICES[index]['file_prefix']}(\d{{4}}-\d{{2}}-\d{{2}})\.parquet$")


@lru_cache(maxsize=None)
def expiry_files(index: str) -> dict:
    """expiry date -> local parquet path."""
    rx, out = _file_re(index), {}
    for p in (C.CHAIN_DIR / index).glob("*.parquet"):
        m = rx.search(p.name)
        if m:
            out[date.fromisoformat(m.group(1))] = p
    return dict(sorted(out.items()))


def expiries(index: str) -> list[date]:
    return list(expiry_files(index))


def load_chain(index: str, exp: date) -> pd.DataFrame:
    """Session bars of one expiry file: timestamp (IST, naive), date, mins, OHLC, volume, strike, type."""
    df = pd.read_parquet(expiry_files(index)[exp],
                         columns=["timestamp", "open", "close", "volume", "strike", "type"])
    ts = df["timestamp"]
    if ts.dt.tz is not None:
        ts = ts.dt.tz_convert("Asia/Kolkata").dt.tz_localize(None)
    df["timestamp"] = ts
    df["mins"] = (ts.dt.hour * 60 + ts.dt.minute).astype(np.int32)
    df = df[(df["mins"] >= S_OPEN) & (df["mins"] <= S_CLOSE)
            & (ts < pd.Timestamp(C.OPTIONS_DATA_END) + pd.Timedelta(days=1))].copy()
    df["date"] = df["timestamp"].dt.date
    df["type"] = df["type"].astype(str)
    return df


def minutes_to_expiry(d: date, exp: date, mins: np.ndarray) -> np.ndarray:
    """Calendar minutes from (d, mins) to expiry 15:30."""
    return (exp - d).days * 1440 + (15 * 60 + 30) - np.asarray(mins, dtype=np.int64)


# ----------------------------------------------------------------- derived cache
def _infer_lots(df: pd.DataFrame, exp: date, candidates) -> list[dict]:
    rows = []
    for d, v in df.loc[df["volume"] > 0].groupby("date")["volume"]:
        v = v.to_numpy()
        for c in sorted(candidates, reverse=True):
            if (v % c == 0).mean() >= 0.98:
                rows.append({"expiry": exp, "date": d, "lot": c})
                break
    return rows


def parity_forward(ce: np.ndarray, pe: np.ndarray, strikes: np.ndarray, k: int) -> np.ndarray:
    """Rows = minutes, cols = strikes. Median of K + C - P over the k strikes with smallest |C - P|."""
    diff = ce - pe
    absd = np.where(np.isnan(diff), np.inf, np.abs(diff))
    k = min(k, diff.shape[1])
    idx = np.argsort(absd, axis=1)[:, :k]
    fw = strikes[idx] + np.take_along_axis(diff, idx, axis=1)
    fw[~np.isfinite(np.take_along_axis(absd, idx, axis=1))] = np.nan
    with np.errstate(all="ignore"):
        return np.nanmedian(fw, axis=1) if fw.shape[1] else np.full(len(fw), np.nan)


def _day_forward(df: pd.DataFrame, d: date, exp: date) -> pd.DataFrame | None:
    day = df[df["date"] == d]
    if day.empty:
        return None
    piv = {t: day[day["type"] == t].pivot_table(index="mins", columns="strike", values="close").sort_index()
           for t in ("CE", "PE")}
    ks = piv["CE"].columns.intersection(piv["PE"].columns)
    if len(ks) == 0:
        return None
    idx = piv["CE"].index.union(piv["PE"].index)
    ce = piv["CE"].reindex(idx).ffill()[ks].to_numpy()
    pe = piv["PE"].reindex(idx).ffill()[ks].to_numpy()
    fwd = parity_forward(ce, pe, ks.to_numpy(dtype=float), C.PARITY_STRIKES)
    mins = idx.to_numpy()
    t_years = minutes_to_expiry(d, exp, mins) / (365 * 1440)
    out = pd.DataFrame({"date": d, "mins": mins, "fwd": fwd,
                        "spot": fwd / (1 + C.RISK_FREE * t_years), "fwd_expiry": exp})
    return out.dropna(subset=["fwd"])


def build_cache(index: str, rebuild: bool = False) -> None:
    C.CACHE_DIR.mkdir(parents=True, exist_ok=True)
    fw_p, lot_p = C.CACHE_DIR / f"forward_{index}.parquet", C.CACHE_DIR / f"lots_{index}.parquet"
    if fw_p.exists() and lot_p.exists() and not rebuild:
        return
    exps = expiries(index)
    if not exps:
        raise SystemExit(f"No {index} chain files in {C.CHAIN_DIR / index}. Run: python backtest.py --sync")
    log(f"{index}: building forward/lot cache from {len(exps)} expiry files ...")
    t0 = _time.time()
    fwds, lots, pending = [], [], set()
    for i, exp in enumerate(exps):
        df = load_chain(index, exp)
        lots += _infer_lots(df, exp, C.INDICES[index]["lot_candidates"])
        prev = exps[i - 1] if i else date.min
        have = set(df["date"].unique())
        # days for which this is the nearest expiry strictly after the day, plus
        # days the previous file could not price
        days = sorted(d for d in have if prev <= d < exp)
        retry = sorted(d for d in pending if d in have and d < exp)
        got = set()
        for d in sorted(set(days) | set(retry)):
            f = _day_forward(df, d, exp)
            if f is not None and len(f):
                fwds.append(f)
                got.add(d)
        pending = (pending - got) | {d for d in days if d not in got}
        log(f"  [{i + 1}/{len(exps)}] {index} {exp}  rows={len(df):,}  forward days={len(got)}")
    if pending:
        log(f"  WARN {index}: no forward for {len(pending)} days: {sorted(pending)}")
    pd.concat(fwds, ignore_index=True).to_parquet(fw_p)
    pd.DataFrame(lots).to_parquet(lot_p)
    log(f"{index}: cache built in {_time.time() - t0:,.0f}s")


def load_forward(index: str) -> pd.DataFrame:
    """1-min underlying: date, mins, price (per config.UNDERLYING)."""
    build_cache(index)
    f = pd.read_parquet(C.CACHE_DIR / f"forward_{index}.parquet")
    f["date"] = pd.to_datetime(f["date"]).dt.date
    f["price"] = f["spot"] if C.UNDERLYING == "spot" else f["fwd"]
    return f.sort_values(["date", "mins"]).reset_index(drop=True)[["date", "mins", "price"]]


@lru_cache(maxsize=None)
def _lots(index: str) -> dict:
    build_cache(index)
    t = pd.read_parquet(C.CACHE_DIR / f"lots_{index}.parquet")
    if t.empty:
        return {}
    t["expiry"] = pd.to_datetime(t["expiry"]).dt.date
    t["date"] = pd.to_datetime(t["date"]).dt.date
    return t.set_index(["expiry", "date"])["lot"].to_dict()


def lot_size(index: str, d: date, exp: date) -> int:
    v = _lots(index).get((exp, d))
    return int(v) if v else int(_sched(C.INDICES[index]["lot_schedule"], d))


# ----------------------------------------------------------------- day chain for the simulation
@dataclass
class Book:
    """One option type of one expiry on one day; arrays are [strike, minute - S_OPEN]."""
    strikes: np.ndarray
    open: np.ndarray
    close: np.ndarray
    volume: np.ndarray


@lru_cache(maxsize=2)
def _chain_cached(index: str, exp: date) -> pd.DataFrame:
    return load_chain(index, exp)


def day_books(index: str, exp: date, d: date) -> dict | None:
    df = _chain_cached(index, exp)
    day = df[df["date"] == d]
    if day.empty:
        return None
    cols = np.arange(S_OPEN, S_CLOSE + 1)
    out = {}
    for t in ("CE", "PE"):
        g = day[day["type"] == t]
        if g.empty:
            return None
        o = g.pivot_table(index="strike", columns="mins", values="open").reindex(columns=cols)
        c = g.pivot_table(index="strike", columns="mins", values="close").reindex(columns=cols)
        v = g.pivot_table(index="strike", columns="mins", values="volume").reindex(columns=cols)
        # forward-fill prices across missing minutes (no quote -> last traded price)
        c = c.ffill(axis=1)
        o = o.fillna(c.shift(1, axis=1)).fillna(c)
        out[t] = Book(o.index.to_numpy(float), o.to_numpy(float), c.to_numpy(float), v.fillna(0).to_numpy(float))
    return out
