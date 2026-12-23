"""Data layer: S3 download/cache of the option chain and derived tables.

Derived tables (cached in config.CACHE_DIR):
  snapshots.parquet : option close at ENTRY_TIME and WEEKLY_EXIT_TIME for every
                      (date, expiry, strike, type) -> used for fills / greeks
  synth_1min.parquet: synthetic NIFTY forward per minute (put-call parity at the
                      ATM strike of the nearest expiry strictly after the day),
                      carry-adjusted to spot, with total chain volume -> used
                      for the 15:25 NIFTY price (and profiles when no futures)
  lots.parquet      : lot size per (expiry, date) inferred from traded volumes

Volume profiles use 1-min NIFTY futures (config.FUT_SOURCE) when available.
"""
from __future__ import annotations

import re
import threading
import time as _time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time

import numpy as np
import pandas as pd

import config as C

FILE_RE = re.compile(r"nifty_data_(\d{4}-\d{2}-\d{2})\.parquet$")


def log(msg: str) -> None:
    """Timestamped progress line, flushed immediately (visible even when piped to a file)."""
    print(f"[{datetime.now():%H:%M:%S}] {msg}", flush=True)


# ----------------------------------------------------------------- download
def _s3_sync(bucket, prefix, dst_dir, key_filter, force=False, rel=False):
    import boto3

    s3 = boto3.client("s3")
    log(f"listing s3://{bucket}/{prefix} ...")
    keys = []
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
        for o in page.get("Contents", []):
            if key_filter(o["Key"]):
                keys.append((o["Key"], o["Size"]))

    def dst_of(key):
        return dst_dir / (key[len(prefix):] if rel else key.rsplit("/", 1)[-1])

    todo = [(k, sz) for k, sz in keys if force or not dst_of(k).exists() or dst_of(k).stat().st_size != sz]
    total_mb = sum(sz for _, sz in todo) / 1e6
    log(f"  {len(keys)} files on S3, {len(keys) - len(todo)} already local, "
        f"{len(todo)} to download ({total_mb:,.0f} MB)")
    if not todo:
        return len(keys)

    lock = threading.Lock()
    done = {"n": 0, "mb": 0.0}
    t0 = _time.time()

    def get(item):
        key, size = item
        dst = dst_of(key)
        dst.parent.mkdir(parents=True, exist_ok=True)
        s3.download_file(bucket, key, str(dst))
        with lock:
            done["n"] += 1
            done["mb"] += size / 1e6
            el = _time.time() - t0
            log(f"  [{done['n']}/{len(todo)}] {dst.name}  {size / 1e6:,.1f} MB  "
                f"({done['mb']:,.0f}/{total_mb:,.0f} MB, {done['mb'] / max(el, 1e-9):.1f} MB/s)")

    dst_dir.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(8) as ex:
        list(ex.map(get, todo))
    log(f"  download done in {_time.time() - t0:,.0f}s")
    return len(keys)


def sync_from_s3(force: bool = False) -> None:
    """Download the upstox option chain, futures and index."""
    src = C.CHAIN_SOURCE
    k = _s3_sync(src["s3_bucket"], src["s3_prefix"], src["local_dir"], lambda k: bool(FILE_RE.search(k)), force)
    log(f"synced {k} upstox files -> {src['local_dir']}")
    if C.USE_FUTURES:
        f = C.FUT_SOURCE
        k = _s3_sync(f["s3_bucket"], f["s3_prefix"], f["local_dir"], lambda k: k.endswith(".parquet.gz"), force)
        log(f"synced {k} futures files -> {f['local_dir']}")
    sync_index()


def sync_index() -> None:
    if C.INDEX_LOCAL.exists():
        return
    import boto3

    log(f"downloading index OHLC s3://{C.S3_BUCKET}/{C.S3_INDEX_OHLCV} ...")

    C.INDEX_LOCAL.parent.mkdir(parents=True, exist_ok=True)
    boto3.client("s3").download_file(C.S3_BUCKET, C.S3_INDEX_OHLCV, str(C.INDEX_LOCAL))


# ----------------------------------------------------------------- basics
def _source_files() -> dict:
    """expiry -> upstox chain file path."""
    files = {}
    for p in C.CHAIN_SOURCE["local_dir"].glob("nifty_data_*.parquet"):
        m = FILE_RE.search(p.name)
        if m:
            files[date.fromisoformat(m.group(1))] = p
    return files


_FILES = None


def expiries() -> list[date]:
    global _FILES
    _FILES = _source_files()
    return sorted(_FILES)


def chain_file(exp: date):
    if _FILES is None:
        expiries()
    return _FILES[exp]


def source_of(exp: date) -> str:
    chain_file(exp)
    return C.CHAIN_SOURCE["name"]


def load_chain(exp: date) -> pd.DataFrame:
    df = pd.read_parquet(chain_file(exp), columns=["timestamp", "high", "low", "close", "volume", "strike", "type"])
    ts = df["timestamp"]
    if ts.dt.tz is not None:
        ts = ts.dt.tz_convert("Asia/Kolkata").dt.tz_localize(None)
    df["timestamp"] = ts
    df = df[ts < pd.Timestamp(C.OPTIONS_DATA_END) + pd.Timedelta(days=1)].copy()
    df["date"] = df["timestamp"].dt.date
    df["mins"] = df["timestamp"].dt.hour * 60 + df["timestamp"].dt.minute
    return df


def hhmm_to_min(s: str) -> int:
    h, m = s.split(":")[:2]
    return int(h) * 60 + int(m)


def _sched(schedule, d):
    d = pd.Timestamp(d)
    v = schedule[0][1]
    for start, x in schedule:
        if d >= pd.Timestamp(start):
            v = x
    return v


def lot_size_fallback(d) -> int:
    return _sched(C.LOT_SIZE_SCHEDULE, d)


_LOTS = None


def lot_size(d, exp=None) -> int:
    """Lot size for contract `exp` on date `d` (inferred from volumes), else schedule."""
    global _LOTS
    if exp is not None:
        if _LOTS is None:
            p = C.CACHE_DIR / "lots.parquet"
            _LOTS = pd.read_parquet(p).set_index(["expiry", "date"])["lot"].to_dict() if p.exists() else {}
        v = _LOTS.get((exp, d))
        if v:
            return int(v)
    return lot_size_fallback(d)


def _infer_lots(df: pd.DataFrame, exp: date) -> pd.DataFrame:
    rows = []
    for d, g in df[df["volume"] > 0].groupby("date"):
        v = g["volume"].to_numpy()
        lot = None
        for c in sorted(C.LOT_CANDIDATES, reverse=True):
            if (v % c == 0).mean() >= 0.98:
                lot = c
                break
        if lot:
            rows.append({"expiry": exp, "date": d, "lot": lot})
    return pd.DataFrame(rows)


def stt_rate(d) -> float:
    return _sched(C.STT_SCHEDULE, d)


def exch_rate(d) -> float:
    return _sched(C.EXCH_TXN_SCHEDULE, d)


def load_index_daily() -> pd.DataFrame:
    sync_index()
    df = pd.read_parquet(C.INDEX_LOCAL)
    df = df[df["SYMBOL"] == C.INDEX_SYMBOL].copy()
    df["date"] = pd.to_datetime(df["DATE_YYMMDD"]).dt.date
    df = df.rename(columns=str.lower)[["date", "open", "high", "low", "close"]]
    return df.drop_duplicates("date").sort_values("date").set_index("date")


# ----------------------------------------------------------------- derived
def _snapshots(df: pd.DataFrame, exp: date) -> pd.DataFrame:
    out = []
    for label, t in (("entry", C.ENTRY_TIME), ("exit", C.WEEKLY_EXIT_TIME)):
        tm = hhmm_to_min(t)
        sub = df[df["mins"] <= tm]
        last = sub.sort_values("mins").groupby(["date", "strike", "type"], as_index=False).last()
        last = last[["date", "strike", "type", "close", "mins"]]
        last["slot"] = label
        out.append(last)
    s = pd.concat(out, ignore_index=True)
    s["expiry"] = exp
    return s


def _synthetic(df: pd.DataFrame, exp: date, days: list[date]) -> pd.DataFrame:
    end = hhmm_to_min(C.PROFILE_END_TIME)
    exp_dt = datetime.combine(exp, time(15, 30))
    rows = []
    for d in days:
        day = df[(df["date"] == d) & (df["mins"] <= max(end, hhmm_to_min(C.ENTRY_TIME)))]
        if day.empty:
            continue
        vol = day.groupby("timestamp")["volume"].sum()
        ce = day[day["type"] == "CE"].pivot_table(index="timestamp", columns="strike", values="close").sort_index().ffill()
        pe = day[day["type"] == "PE"].pivot_table(index="timestamp", columns="strike", values="close").sort_index().ffill()
        ks = ce.columns.intersection(pe.columns)
        if len(ks) == 0:
            log(f"    WARN {d} (expiry {exp}): no strike has both CE and PE quotes "
                f"({day['strike'].nunique()} strikes, {len(day)} rows) -> no synthetic spot, day skipped")
            continue
        idx = ce.index.union(pe.index)
        ce = ce.reindex(idx).ffill()[ks]
        pe = pe.reindex(idx).ffill()[ks]
        diff = (ce - pe).to_numpy()
        absd = np.where(np.isnan(diff), np.inf, np.abs(diff))
        j = absd.argmin(axis=1)
        ok = np.isfinite(absd[np.arange(len(j)), j])
        fwd = ks.to_numpy()[j] + diff[np.arange(len(j)), j]
        dte = np.array([(exp_dt - t).total_seconds() / 86400 for t in idx])
        spot = fwd / (1 + C.CARRY_RATE * dte / 365)
        r = pd.DataFrame({"timestamp": idx, "fwd": fwd, "spot": spot, "volume": vol.reindex(idx).fillna(0).to_numpy()})
        r = r[ok]
        r["date"] = d
        r["expiry"] = exp
        rows.append(r)
    return pd.concat(rows, ignore_index=True) if rows else pd.DataFrame()


def build_cache(rebuild: bool = False) -> None:
    C.CACHE_DIR.mkdir(parents=True, exist_ok=True)
    snap_p, syn_p = C.CACHE_DIR / "snapshots.parquet", C.CACHE_DIR / "synth_1min.parquet"
    lot_p = C.CACHE_DIR / "lots.parquet"
    if snap_p.exists() and syn_p.exists() and lot_p.exists() and not rebuild:
        return
    exps = expiries()
    if not exps:
        raise SystemExit("No chain files in local cache. Run: python backtest.py --sync")
    log(f"building derived cache from {len(exps)} expiry files -> {C.CACHE_DIR}")
    t0 = _time.time()
    snaps, syns, lots = [], [], []
    pending: set = set()
    for i, exp in enumerate(exps):
        df = load_chain(exp)
        snaps.append(_snapshots(df, exp))
        lots.append(_infer_lots(df, exp))
        prev = exps[i - 1] if i else date.min
        # days for which this is the nearest expiry strictly after the day, plus days the
        # previous expiry's file could not price (broken data) -> fall back to this expiry
        have = set(df["date"].unique())
        days = sorted(d for d in have if prev <= d < exp)
        retry = sorted(d for d in pending if d in have and d < exp)
        syn = _synthetic(df, exp, sorted(set(days) | set(retry)))
        syns.append(syn)
        got = set(syn["date"]) if len(syn) else set()
        for d in retry:
            if d in got:
                log(f"    {d}: synthetic spot taken from next expiry {exp} instead")
        pending = (pending - got) | {d for d in days if d not in got}
        log(f"  [{i + 1}/{len(exps)}] cached {exp} [{source_of(exp)}]  rows={len(df):,}  synth_days={len(days)}")
    if pending:
        log(f"  WARN no synthetic spot for {len(pending)} days (excluded from backtest): {sorted(pending)}")
    pd.concat(snaps, ignore_index=True).to_parquet(snap_p)
    pd.concat(lots, ignore_index=True).to_parquet(lot_p)
    pd.concat([s for s in syns if len(s)], ignore_index=True).to_parquet(syn_p)
    log(f"cache built in {_time.time() - t0:,.0f}s")


def load_snapshots() -> pd.DataFrame:
    build_cache()
    return pd.read_parquet(C.CACHE_DIR / "snapshots.parquet")


def _proxy_offsets(s: pd.DataFrame) -> pd.Series:
    """Per-day additive bias correction for the synthetic spot:
    offset_t = index_close_{t-1} - proxy_last_{t-1} (no lookahead)."""
    last = s.sort_values("timestamp").groupby("date")["spot"].last()
    idx = load_index_daily()["close"]
    diff = (idx.reindex(last.index) - last)
    return diff.shift(1).fillna(diff.median()).fillna(0.0)


def _synth() -> pd.DataFrame:
    build_cache()
    s = pd.read_parquet(C.CACHE_DIR / "synth_1min.parquet")
    s["timestamp"] = pd.to_datetime(s["timestamp"])
    s["date"] = s["timestamp"].dt.date
    if C.PROXY_BIAS_CORRECT:
        s["spot"] = s["spot"] + s["date"].map(_proxy_offsets(s))
    return s


_FUT = None


def _futures_bars() -> pd.DataFrame:
    """NIFTY futures 1-min bars in session, with the carry divisor k (1 when
    FUT_CARRY_ADJUST is False). [timestamp, date, mins, high, low, close, volume, k]"""
    global _FUT
    if _FUT is not None:
        return _FUT
    files = sorted(C.FUT_SOURCE["local_dir"].glob("*.parquet*"))
    if not files:
        _FUT = pd.DataFrame(columns=["timestamp", "date", "mins", "high", "low", "close", "volume", "k"])
        return _FUT
    log(f"loading {len(files)} futures 1-min files ...")
    f = pd.concat([pd.read_parquet(x, columns=["datetime", "high", "low", "close", "volume", "expiry_date"]) for x in files])
    f["timestamp"] = pd.to_datetime(f["datetime"])
    if f["timestamp"].dt.tz is not None:
        f["timestamp"] = f["timestamp"].dt.tz_convert("Asia/Kolkata").dt.tz_localize(None)
    f["mins"] = f["timestamp"].dt.hour * 60 + f["timestamp"].dt.minute
    lo, hi = (hhmm_to_min(x) for x in C.FUT_SESSION)
    f = f[(f["mins"] >= lo) & (f["mins"] <= hi)].drop_duplicates("timestamp").sort_values("timestamp")
    if C.FUT_CARRY_ADJUST:
        exp_dt = pd.to_datetime(f["expiry_date"]) + pd.Timedelta(hours=15, minutes=30)
        dte = ((exp_dt - f["timestamp"]).dt.total_seconds() / 86400).clip(lower=0)
        f["k"] = 1 + C.CARRY_RATE * dte / 365
    else:
        f["k"] = 1.0
    f["date"] = f["timestamp"].dt.date
    _FUT = f[["timestamp", "date", "mins", "high", "low", "close", "volume", "k"]].reset_index(drop=True)
    return _FUT


def load_futures_1min() -> pd.DataFrame:
    """NIFTY futures 1-min typical price (carry-adjusted only if FUT_CARRY_ADJUST).
    [timestamp, date, price, volume]"""
    f = _futures_bars().copy()
    f["price"] = (f["high"] + f["low"] + f["close"]) / 3 / f["k"]
    return f[["timestamp", "date", "price", "volume"]]


def load_ref_1525() -> pd.DataFrame:
    """Per date: 'price' = the 15:25 NIFTY price, 'low' / 'high' = the day's
    low / high used by the ITM call / ITM put sleeves.
    FUT_CARRY_ADJUST True : synthetic 15:25 spot and the index low / high (original).
    FUT_CARRY_ADJUST False: actual futures close of the last bar <= 15:25 and
                            futures low / high up to 15:25 (as the live code);
                            days without futures fall back to the synthetic
                            forward (index low / high scaled by fwd/spot)."""
    s = _synth()
    s = s[(s["timestamp"].dt.hour * 60 + s["timestamp"].dt.minute) <= hhmm_to_min(C.ENTRY_TIME)]
    last = s.sort_values("timestamp").groupby("date")[["spot", "fwd"]].last()
    idx = load_index_daily().reindex(last.index)
    if C.FUT_CARRY_ADJUST:
        return pd.DataFrame({"price": last["spot"], "low": idx["low"], "high": idx["high"]})
    f = _futures_bars()
    f = f[f["mins"] <= hhmm_to_min(C.PROFILE_END_TIME)]
    g = f.groupby("date")
    fut = pd.DataFrame({"price": g["close"].last(), "low": g["low"].min(), "high": g["high"].max()})
    ratio = last["fwd"] / last["spot"]
    proxy = pd.DataFrame({"price": last["fwd"], "low": idx["low"] * ratio, "high": idx["high"] * ratio})
    return fut.combine_first(proxy)


def _proxy_minutes() -> pd.DataFrame:
    s = _synth()
    col = "spot" if C.FUT_CARRY_ADJUST else "fwd"  # fwd: actual (unadjusted) synthetic forward
    return s.rename(columns={col: "price"})[["timestamp", "date", "price", "volume"]]


PROFILE_SOURCE = {}  # date -> "futures" | "proxy" (filled by load_minute_series)


def load_minute_series() -> pd.DataFrame:
    """1-min series used for profiles: columns [timestamp, date, price, volume]."""
    parts = []
    fut = load_futures_1min() if C.USE_FUTURES else pd.DataFrame(columns=["timestamp", "date", "price", "volume"])
    fut = fut[fut.groupby("date")["volume"].transform("sum") > 0] if len(fut) else fut
    if len(fut):
        parts.append(fut)
        PROFILE_SOURCE.update({d: "futures" for d in fut["date"].unique()})
    if not C.USE_FUTURES or C.FUT_FALLBACK_TO_PROXY:
        px = _proxy_minutes()
        px = px[~px["date"].isin(set(fut["date"]))] if len(fut) else px
        parts.append(px)
        PROFILE_SOURCE.update({d: "proxy" for d in px["date"].unique()})
    s = pd.concat(parts, ignore_index=True).sort_values("timestamp")
    if C.NORMALISE_DAILY_VOLUME:
        s["volume"] = s["volume"] / s.groupby("date")["volume"].transform("sum")
    return s


def load_spot_1525() -> pd.Series:
    """NIFTY spot proxy at ENTRY_TIME per date (from synthetic forward)."""
    s = _synth()
    s = s[(s["timestamp"].dt.hour * 60 + s["timestamp"].dt.minute) <= hhmm_to_min(C.ENTRY_TIME)]
    return s.sort_values("timestamp").groupby("date")["spot"].last()


def full_sessions() -> set:
    """Dates whose chain has a bar at/after ENTRY_TIME - 5min (drops Muhurat-type sessions)."""
    s = _synth()
    last = s.groupby("date")["timestamp"].max()
    cut = hhmm_to_min(C.ENTRY_TIME) - 5
    return set(last[(last.dt.hour * 60 + last.dt.minute) >= cut].index)
