"""Data layer: S3 sync, option-chain access, trading calendar, lot sizes and the
sleeve-2 signal series.

Derived tables (config.CACHE_DIR, built once by build_cache()):
  sessions.parquet   : per chain date first/last bar -> full sessions (Muhurat dropped)
  lots.parquet       : lot size per (expiry, date) inferred from traded volumes
  proxy_1min.parquet : per-minute parity forward of the nearest expiry strictly
                       after the day, carry-adjusted to spot (sleeve-2 signal series
                       on days without futures)
"""
from __future__ import annotations

import re
import threading
import time as _time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time

import numpy as np
import pandas as pd

import config as C

FILE_RE = re.compile(r"nifty_data_(\d{4}-\d{2}-\d{2})\.parquet$")
SESSION_OPEN = 9 * 60 + 15
SESSION_CLOSE = 15 * 60 + 30


def log(msg: str) -> None:
    print(f"[{datetime.now():%H:%M:%S}] {msg}", flush=True)


def hhmm(s: str) -> int:
    h, m = s.split(":")[:2]
    return int(h) * 60 + int(m)


def mstr(m: int) -> str:
    return f"{m // 60:02d}:{m % 60:02d}"


# ================================================================= S3 sync
def _s3_sync(bucket, prefix, dst_dir, key_filter, force=False):
    import boto3

    s3 = boto3.client("s3")
    log(f"listing s3://{bucket}/{prefix} ...")
    keys = []
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
        for o in page.get("Contents", []):
            if key_filter(o["Key"]):
                keys.append((o["Key"], o["Size"]))

    def dst_of(key):
        return dst_dir / key.rsplit("/", 1)[-1]

    todo = [(k, sz) for k, sz in keys if force or not dst_of(k).exists() or dst_of(k).stat().st_size != sz]
    total_mb = sum(sz for _, sz in todo) / 1e6
    log(f"  {len(keys)} files on S3, {len(keys) - len(todo)} already local, {len(todo)} to download ({total_mb:,.0f} MB)")
    if not todo:
        return len(keys)
    lock, done, t0 = threading.Lock(), {"n": 0, "mb": 0.0}, _time.time()

    def get(item):
        key, size = item
        s3.download_file(bucket, key, str(dst_of(key)))
        with lock:
            done["n"] += 1
            done["mb"] += size / 1e6
            log(f"  [{done['n']}/{len(todo)}] {dst_of(key).name} {size / 1e6:,.1f} MB")

    dst_dir.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(8) as ex:
        list(ex.map(get, todo))
    log(f"  download done in {_time.time() - t0:,.0f}s")
    return len(keys)


def sync_from_s3(force: bool = False) -> None:
    src, fut = C.CHAIN_SOURCE, C.FUT_SOURCE
    _s3_sync(src["s3_bucket"], src["s3_prefix"], src["local_dir"], lambda k: bool(FILE_RE.search(k)), force)
    _s3_sync(fut["s3_bucket"], fut["s3_prefix"], fut["local_dir"], lambda k: k.endswith(".parquet.gz"), force)
    fc = C.FUT_CONTRACT_SOURCE
    _s3_sync(fc["s3_bucket"], fc["s3_prefix"], fc["local_dir"], lambda k: k.endswith(".parquet.gz"), force)
    if force or not C.INDEX_LOCAL.exists():
        import boto3

        log(f"downloading s3://{C.S3_BUCKET}/{C.S3_INDEX_OHLCV}")
        C.INDEX_LOCAL.parent.mkdir(parents=True, exist_ok=True)
        boto3.client("s3").download_file(C.S3_BUCKET, C.S3_INDEX_OHLCV, str(C.INDEX_LOCAL))


# ================================================================= chain files
_FILES: dict | None = None


def _files() -> dict:
    global _FILES
    if _FILES is None:
        _FILES = {}
        for p in C.CHAIN_SOURCE["local_dir"].glob("nifty_data_*.parquet"):
            m = FILE_RE.search(p.name)
            if m:
                _FILES[date.fromisoformat(m.group(1))] = p
    return _FILES


def expiries() -> list[date]:
    return sorted(_files())


_CHAIN_LRU: OrderedDict = OrderedDict()
_CHAIN_LRU_SIZE = 6


def load_chain(exp: date) -> pd.DataFrame:
    """All 1-min bars of one expiry file: [ts, date, mins, strike, type, close, volume] (IST, naive)."""
    if exp in _CHAIN_LRU:
        _CHAIN_LRU.move_to_end(exp)
        return _CHAIN_LRU[exp]
    df = _read_chain(exp, ["close", "volume"])
    _CHAIN_LRU[exp] = df
    while len(_CHAIN_LRU) > _CHAIN_LRU_SIZE:
        _CHAIN_LRU.popitem(last=False)
        _DAY_LRU.clear()
        _SERIES.clear()
    return df


def _read_chain(exp: date, cols: list[str]) -> pd.DataFrame:
    df = pd.read_parquet(_files()[exp], columns=["timestamp", "strike", "type", *cols])
    ts = df["timestamp"]
    if ts.dt.tz is not None:
        ts = ts.dt.tz_convert("Asia/Kolkata").dt.tz_localize(None)
    df["ts"] = ts.astype("datetime64[ns]")
    df = df.drop(columns="timestamp")
    df = df[df["ts"] < pd.Timestamp(C.OPTIONS_DATA_END) + pd.Timedelta(days=1)]
    df["date"] = df["ts"].dt.date
    df["mins"] = (df["ts"].dt.hour * 60 + df["ts"].dt.minute).astype(np.int16)
    df = df[(df["mins"] >= SESSION_OPEN) & (df["mins"] < SESSION_CLOSE)]
    return df.drop_duplicates(["ts", "strike", "type"], keep="last").reset_index(drop=True)


_DAY_LRU: dict = {}


def day_quotes(exp: date, d: date):
    """(ce, pe): minute-of-day x strike matrices of 1-min closes for one session,
    forward-filled within the day (LTP stays valid until the next print)."""
    key = (exp, d)
    if key in _DAY_LRU:
        return _DAY_LRU[key]
    df = load_chain(exp)
    day = df[df["date"] == d]
    if day.empty:
        _DAY_LRU[key] = (None, None)
        return None, None
    idx = pd.RangeIndex(SESSION_OPEN, SESSION_CLOSE)
    out = []
    for typ in ("CE", "PE"):
        p = day[day["type"] == typ].pivot_table(index="mins", columns="strike", values="close", aggfunc="last")
        out.append(p.reindex(idx).ffill())
    if len(_DAY_LRU) > 64:
        _DAY_LRU.clear()
    _DAY_LRU[key] = tuple(out)
    return _DAY_LRU[key]


def parity_forward(ce_row: pd.Series, pe_row: pd.Series):
    """k* = argmin |C(k) - P(k)| over strikes quoted on both sides; F = k* + C - P."""
    both = ce_row.dropna().index.intersection(pe_row.dropna().index)
    if len(both) == 0:
        return None, None
    diff = ce_row[both] - pe_row[both]
    k = float(diff.abs().idxmin())
    if abs(float(diff[k])) > C.MAX_PARITY_GAP:
        return None, k
    return k + float(diff[k]), k


def atm_strike(F: float, listed, step: int) -> float:
    k = round(F / step) * step
    listed = np.asarray(sorted(listed), dtype=float)
    if k in listed:
        return float(k)
    return float(listed[np.abs(listed - k).argmin()])


_SERIES: dict = {}


def option_series(exp: date, strike: float, typ: str) -> pd.Series:
    """1-min closes of one contract indexed by timestamp (no fill)."""
    key = (exp, float(strike), typ)
    if key not in _SERIES:
        df = load_chain(exp)
        s = df[(df["strike"] == strike) & (df["type"] == typ)].set_index("ts")["close"].sort_index()
        _SERIES[key] = s[~s.index.duplicated(keep="last")]
    return _SERIES[key]


# ================================================================= calendar / lots
def load_index_daily() -> pd.DataFrame:
    df = pd.read_parquet(C.INDEX_LOCAL)
    df = df[df["SYMBOL"] == C.INDEX_SYMBOL].copy()
    df["date"] = pd.to_datetime(df["DATE_YYMMDD"]).dt.date
    df = df.rename(columns=str.lower)[["date", "open", "high", "low", "close"]]
    return df.drop_duplicates("date").sort_values("date").set_index("date")


_CAL = None


def calendar() -> list[date]:
    """Trading sessions: NIFTY index dates; inside the chain's coverage only full
    sessions (span >= FULL_SESSION_MIN_HOURS, so Muhurat sessions are excluded)."""
    global _CAL
    if _CAL is None:
        build_cache()
        ses = pd.read_parquet(C.CACHE_DIR / "sessions.parquet")
        full = set(ses.loc[ses["hours"] >= C.FULL_SESSION_MIN_HOURS, "date"])
        lo, hi = min(full), ses["date"].max()
        idx = load_index_daily().index
        _CAL = sorted(d for d in idx if (d < lo) or (lo <= d <= hi and d in full))
        _CAL += sorted(d for d in full if d not in set(_CAL))
        _CAL = sorted(set(_CAL))
    return _CAL


def _sched(schedule, d):
    v = schedule[0][1]
    for start, x in schedule:
        if pd.Timestamp(d) >= pd.Timestamp(start):
            v = x
    return v


_LOTS = None


def lot_size(d, exp=None) -> int:
    global _LOTS
    if _LOTS is None:
        build_cache()
        _LOTS = pd.read_parquet(C.CACHE_DIR / "lots.parquet").set_index(["expiry", "date"])["lot"].to_dict()
    if C.LOT_SIZE_SOURCE == "schedule":
        return _sched(C.LOT_SIZE_SCHEDULE, d)
    v = _LOTS.get((exp, d)) if exp is not None else None
    return int(v) if v else _sched(C.LOT_SIZE_SCHEDULE, d)


def _infer_lots(df: pd.DataFrame, exp: date) -> list[dict]:
    rows = []
    for d, g in df[df["volume"] > 0].groupby("date"):
        v = g["volume"].to_numpy()
        for c in sorted(C.LOT_CANDIDATES, reverse=True):
            if (v % c == 0).mean() >= 0.98:
                rows.append({"expiry": exp, "date": d, "lot": c})
                break
    return rows


# ================================================================= derived cache
def _proxy_day(df_day: pd.DataFrame, exp: date) -> pd.DataFrame | None:
    """Per-minute parity forward F = k* + C - P (k* = argmin |C - P| on closes), with a
    synthetic intraminute range from the same strike: high = k* + C_high - P_low,
    low = k* + C_low - P_high (delta-one synthetic), all carry-adjusted to spot."""
    piv = {}
    for typ in ("CE", "PE"):
        d = df_day[df_day["type"] == typ]
        for f in ("open", "high", "low", "close"):
            piv[typ, f] = d.pivot_table(index="ts", columns="strike", values=f, aggfunc="last")
    ks = piv["CE", "close"].columns.intersection(piv["PE", "close"].columns)
    if len(ks) == 0:
        return None
    idx = piv["CE", "close"].index.union(piv["PE", "close"].index)
    ce, pe = piv["CE", "close"].reindex(idx).ffill()[ks], piv["PE", "close"].reindex(idx).ffill()[ks]
    diff = (ce - pe).to_numpy()
    absd = np.where(np.isnan(diff), np.inf, np.abs(diff))
    j = absd.argmin(axis=1)
    r = np.arange(len(j))
    ok = np.isfinite(absd[r, j])
    k = ks.to_numpy()[j]
    fwd = k + diff[r, j]

    def leg(typ, f):  # this minute's own bar (no fill) at strike k*, else the close
        a = piv[typ, f].reindex(index=idx, columns=ks).to_numpy()[r, j]
        return np.where(np.isfinite(a), a, (ce if typ == "CE" else pe).to_numpy()[r, j])

    f_open = k + leg("CE", "open") - leg("PE", "open")
    f_high = k + leg("CE", "high") - leg("PE", "low")
    f_low = k + leg("CE", "low") - leg("PE", "high")
    f_high = np.fmax.reduce([f_high, f_open, fwd])
    f_low = np.fmin.reduce([f_low, f_open, fwd])
    T = (pd.Timestamp(datetime.combine(exp, time(15, 30))) - idx).total_seconds().to_numpy() / 86400 / 365
    kf = 1 + C.CARRY_RATE * np.clip(T, 0, None)
    out = pd.DataFrame({"ts": idx, "open": f_open / kf, "high": f_high / kf, "low": f_low / kf, "close": fwd / kf,
                        "fwd": fwd, "k": k})[ok]
    return out


def build_cache(rebuild: bool = False) -> None:
    C.CACHE_DIR.mkdir(parents=True, exist_ok=True)
    paths = [C.CACHE_DIR / x for x in ("sessions.parquet", "lots.parquet", "proxy_1min.parquet")]
    if all(p.exists() for p in paths) and not rebuild:
        return
    exps = expiries()
    if not exps:
        raise SystemExit(f"No chain files in {C.CHAIN_SOURCE['local_dir']}. Run: python backtest.py --sync")
    log(f"building derived cache from {len(exps)} expiry files -> {C.CACHE_DIR}")
    t0 = _time.time()
    spans, lots, proxies = [], [], []
    pending: set = set()
    for i, exp in enumerate(exps):
        df = _read_chain(exp, ["open", "high", "low", "close", "volume"])
        spans.append(df.groupby("date")["ts"].agg(["min", "max"]))
        lots += _infer_lots(df, exp)
        prev = exps[i - 1] if i else date.min
        have = set(df["date"].unique())
        days = sorted(d for d in have if prev <= d < exp) + sorted(d for d in pending if d in have and d < exp)
        got = set()
        for d in sorted(set(days)):
            r = _proxy_day(df[df["date"] == d], exp)
            if r is not None and len(r):
                r["date"], r["expiry"] = d, exp
                proxies.append(r)
                got.add(d)
        pending = (pending | set(days)) - got
        log(f"  [{i + 1}/{len(exps)}] {exp}  rows={len(df):,}  proxy days={len(got)}")
    if pending:
        log(f"  WARN no parity forward for {len(pending)} days: {sorted(pending)}")
    sp = pd.concat(spans)
    sp = sp.groupby(level=0).agg({"min": "min", "max": "max"})
    sp["hours"] = (sp["max"] - sp["min"]).dt.total_seconds() / 3600
    sp.index.name = "date"
    sp.reset_index().to_parquet(paths[0])
    pd.DataFrame(lots).to_parquet(paths[1])
    pd.concat(proxies, ignore_index=True).to_parquet(paths[2])
    log(f"cache built in {_time.time() - t0:,.0f}s")


# ================================================================= sleeve-2 signal series
def _read_fut(files) -> pd.DataFrame:
    cols = ["datetime", "open", "high", "low", "close", "expiry_date"]
    if not files:
        return pd.DataFrame(columns=cols)
    f = pd.concat([pd.read_parquet(x, columns=cols) for x in files], ignore_index=True)
    f["datetime"] = pd.to_datetime(f["datetime"])
    if f["datetime"].dt.tz is not None:
        f["datetime"] = f["datetime"].dt.tz_convert("Asia/Kolkata").dt.tz_localize(None)
    f["expiry_date"] = pd.to_datetime(f["expiry_date"], format="mixed").dt.normalize()
    return f


def front_month_futures() -> tuple[pd.DataFrame, dict]:
    """Continuous front-month 1-min series; days the continuous file misses, or where it is
    not on the front month (nearest contract expiry >= day), come from per-contract files.
    Returns (frame [datetime, OHLC, expiry_date], {date: 'continuous'|'contract'})."""
    cont = _read_fut(sorted(C.FUT_SOURCE["local_dir"].glob("*.parquet*")))
    con = _read_fut(sorted(C.FUT_CONTRACT_SOURCE["local_dir"].glob("*.parquet*")))
    cont["d"] = cont["datetime"].dt.date
    src = {d: "continuous" for d in cont["d"].unique()}
    if con.empty:
        return cont.drop(columns="d"), src
    con["d"] = con["datetime"].dt.date
    con_exps = sorted(set(con["expiry_date"].dt.date.unique()) | set(cont["expiry_date"].dt.date.unique()))
    front = {d: next((e for e in con_exps if e >= d), None) for d in con["d"].unique()}
    con = con[con["expiry_date"].dt.date.to_numpy() == np.array([front[d] for d in con["d"]])]
    cont_exp = cont.groupby("d")["expiry_date"].first().dt.date.to_dict()
    replace = {d for d in con["d"].unique() if d not in cont_exp or cont_exp[d] != front[d]}
    cont = cont[~cont["d"].isin(replace)]
    add = con[con["d"].isin(replace)]
    src.update({d: "contract" for d in replace})
    f = pd.concat([cont, add], ignore_index=True).drop(columns="d")
    return f, src


FUT_DAY_SOURCE: dict = {}


def load_futures_1min() -> pd.DataFrame:
    """Front-month futures 1-min, every OHLC / (1 + r x T) -> spot-equivalent."""
    f, src = front_month_futures()
    FUT_DAY_SOURCE.update(src)
    if f.empty:
        return pd.DataFrame(columns=["ts", "open", "high", "low", "close"])
    f["ts"] = pd.to_datetime(f["datetime"])
    if f["ts"].dt.tz is not None:
        f["ts"] = f["ts"].dt.tz_convert("Asia/Kolkata").dt.tz_localize(None)
    m = f["ts"].dt.hour * 60 + f["ts"].dt.minute
    f = f[(m >= SESSION_OPEN) & (m < SESSION_CLOSE)].drop_duplicates("ts", keep="last").sort_values("ts")
    exp_dt = pd.to_datetime(f["expiry_date"]).dt.normalize() + pd.Timedelta(hours=15, minutes=30)
    T = ((exp_dt - f["ts"]).dt.total_seconds() / 86400 / 365).clip(lower=0)
    k = 1 + C.CARRY_RATE * T
    for c in ("open", "high", "low", "close"):
        f[c] = f[c] / k
    return f[["ts", "open", "high", "low", "close"]].reset_index(drop=True)


def signal_1min() -> tuple[pd.DataFrame, dict]:
    """Sleeve-2 1-min spot-equivalent series [ts, open, high, low, close] on trading
    sessions, futures first, parity-forward proxy on days without futures.
    Returns (frame, {date: 'futures'|'proxy'})."""
    cal = set(calendar())
    fut = load_futures_1min()
    fut["date"] = fut["ts"].dt.date
    fut = fut[fut["date"].isin(cal)]
    src = {d: "futures" for d in fut["date"].unique()}
    parts = [fut]
    if C.SIGNAL_FALLBACK_TO_PROXY:
        build_cache()
        px = pd.read_parquet(C.CACHE_DIR / "proxy_1min.parquet")
        px["ts"] = pd.to_datetime(px["ts"])
        px["date"] = px["ts"].dt.date
        first_fut = min(src) if src else date.min
        px = px[px["date"].isin(cal) & ~px["date"].isin(set(src)) & (px["date"] > first_fut)]
        m = px["ts"].dt.hour * 60 + px["ts"].dt.minute
        px = px[(m >= SESSION_OPEN) & (m < SESSION_CLOSE)]
        if C.PROXY_RANGE == "close":
            px = px.assign(open=px["close"], high=px["close"], low=px["close"])
        src.update({d: "proxy" for d in px["date"].unique()})
        parts.append(px[["ts", "open", "high", "low", "close", "date"]])
    s = pd.concat(parts, ignore_index=True).sort_values("ts").reset_index(drop=True)
    return s, src
