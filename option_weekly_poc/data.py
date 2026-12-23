"""Data layer: S3 sync, front-month futures 1-min bars, Upstox option chains,
lot sizes and the monthly-expiry calendar.
"""
from __future__ import annotations

import re
import threading
import time as _time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from functools import lru_cache

import numpy as np
import pandas as pd

import config as C

OPT_RE = re.compile(r"([a-z]+)_data_(\d{4}-\d{2}-\d{2})\.parquet$")
FUTC_RE = re.compile(r"\.(\d{8})\.parquet\.gz$")


def log(msg: str) -> None:
    print(f"[{datetime.now():%H:%M:%S}] {msg}", flush=True)


def hhmm(s: str) -> int:
    h, m = s.split(":")[:2]
    return int(h) * 60 + int(m)


def fmt_min(m: int) -> str:
    return f"{m // 60:02d}:{m % 60:02d}"


# =================================================================== S3 sync
def _s3_sync(prefix: str, dst_dir, key_filter, rel=False) -> int:
    import boto3

    s3 = boto3.client("s3")
    keys = []
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=C.S3_BUCKET, Prefix=prefix):
        keys += [(o["Key"], o["Size"]) for o in page.get("Contents", []) if key_filter(o["Key"])]

    def dst(k):
        return dst_dir / (k[len(prefix):] if rel else k.rsplit("/", 1)[-1])

    todo = [(k, sz) for k, sz in keys if not dst(k).exists() or dst(k).stat().st_size != sz]
    log(f"  s3://{C.S3_BUCKET}/{prefix}: {len(keys)} files, {len(todo)} to download "
        f"({sum(s for _, s in todo) / 1e6:,.0f} MB)")
    lock, done = threading.Lock(), [0]

    def get(item):
        k, _ = item
        p = dst(k)
        p.parent.mkdir(parents=True, exist_ok=True)
        s3.download_file(C.S3_BUCKET, k, str(p))
        with lock:
            done[0] += 1
            if done[0] % 10 == 0 or done[0] == len(todo):
                log(f"    {done[0]}/{len(todo)}")

    dst_dir.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(8) as ex:
        list(ex.map(get, todo))
    return len(keys)


def sync_from_s3() -> None:
    for sym in C.INDICES:
        _s3_sync(C.S3_FUT_CONTINUOUS.format(sym=sym), C.DATA_DIR / "fut_cont" / sym, lambda k: k.endswith(".parquet.gz"))
        _s3_sync(C.S3_FUT_CONTRACTS.format(sym=sym), C.DATA_DIR / "fut_contracts" / sym, lambda k: k.endswith(".parquet.gz"))
        _s3_sync(C.S3_OPT_UPSTOX.format(sym=sym), C.DATA_DIR / "options" / sym, lambda k: bool(OPT_RE.search(k)))
    sync_instruments()
    p = C.DATA_DIR / "ohlcv_idx.parquet"
    if not p.exists():
        import boto3

        log(f"  downloading {C.S3_INDEX_OHLCV}")
        boto3.client("s3").download_file(C.S3_BUCKET, C.S3_INDEX_OHLCV, str(p))


# =================================================================== option chains
@lru_cache(maxsize=None)
def option_files(sym: str) -> dict:
    out = {}
    for p in (C.DATA_DIR / "options" / sym).glob("*_data_*.parquet"):
        m = OPT_RE.search(p.name)
        if m:
            e = date.fromisoformat(m.group(2))
            if e <= pd.Timestamp(C.OPTIONS_DATA_END).date() + pd.Timedelta(days=40):
                out[e] = p
    return dict(sorted(out.items()))


def expiries(sym: str) -> list[date]:
    return list(option_files(sym))


class Chains:
    """Lazy, LRU-cached access to per-expiry Upstox 1-min option files."""

    def __init__(self, sym: str, cache_files: int = 10):
        self.sym = sym
        self.files = option_files(sym)
        self.exps = list(self.files)
        self._cache: OrderedDict = OrderedDict()
        self._n = cache_files
        self._day_cache: dict = {}

    # -------------------------------------------------- raw loading
    def _load(self, exp: date) -> dict:
        if exp in self._cache:
            self._cache.move_to_end(exp)
            return self._cache[exp]
        df = pd.read_parquet(self.files[exp], columns=["timestamp", "close", "volume", "strike", "type"])
        ts = df["timestamp"]
        if ts.dt.tz is not None:
            ts = ts.dt.tz_convert("Asia/Kolkata").dt.tz_localize(None)
        df["timestamp"] = ts
        df["mins"] = (ts.dt.hour * 60 + ts.dt.minute).astype(np.int16)
        lo, hi = (hhmm(x) for x in C.SESSION)
        df = df[(df["mins"] >= lo) & (df["mins"] <= hi) & (ts < pd.Timestamp(C.OPTIONS_DATA_END) + pd.Timedelta(days=1))]
        df = df[np.isfinite(df["close"]) & (df["close"] > 0)]
        df = df.drop_duplicates(["timestamp", "strike", "type"], keep="last")
        df["date"] = df["timestamp"].dt.date
        days = {d: g.sort_values(["type", "strike", "mins"]).reset_index(drop=True) for d, g in df.groupby("date")}
        self._cache[exp] = days
        if len(self._cache) > self._n:
            self._cache.popitem(last=False)
        return days

    def day(self, exp: date, d: date) -> pd.DataFrame | None:
        if exp not in self.files:
            return None
        return self._load(exp).get(d)

    def has_day(self, exp: date, d: date) -> bool:
        g = self.day(exp, d)
        return g is not None and len(g) > 0

    # -------------------------------------------------- snapshots
    def snapshot(self, exp: date, d: date, minute: int, from_min: int | None = None) -> pd.DataFrame | None:
        """Per (type, strike): last close at or before `minute` on day d (optionally
        only prints at/after from_min). Columns: type, strike, close, mins, printed
        (True if the strike printed exactly at `minute`)."""
        g = self.day(exp, d)
        if g is None:
            return None
        m = g["mins"].to_numpy()
        sel = m <= minute
        if from_min is not None:
            sel &= m >= from_min
        s = g[sel]
        if s.empty:
            return None
        last = s.drop_duplicates(["type", "strike"], keep="last")[["type", "strike", "close", "mins"]].copy()
        last["printed"] = last["mins"] == minute
        return last.reset_index(drop=True)

    def eod(self, exp: date, d: date) -> pd.DataFrame | None:
        """End-of-day prices: last 1-min close at/after 15:20 (fallback: last print of the day)."""
        end = hhmm(C.SESSION[1])
        s = self.snapshot(exp, d, end, hhmm(C.QUARTERLY["eod_fill_from"]))
        full = self.snapshot(exp, d, end)
        if full is None:
            return None
        if s is None:
            return full
        rest = full.merge(s[["type", "strike"]], how="left", indicator=True)
        rest = rest[rest["_merge"] == "left_only"].drop(columns="_merge")
        return pd.concat([s, rest], ignore_index=True)

    def price_at(self, exp, d, typ, k, minute, exact=True):
        """1-min close of one leg at `minute` (exact print required unless exact=False)."""
        g = self.day(exp, d)
        if g is None:
            return None
        r = g[(g["type"] == typ) & (g["strike"] == float(k)) & (g["mins"] <= minute)]
        if r.empty:
            return None
        if exact and int(r["mins"].iloc[-1]) != minute:
            return None
        return float(r["close"].iloc[-1])

    def minute_forward(self, exp: date, d: date) -> pd.DataFrame | None:
        """Put-call parity forward and total option volume per minute for one day."""
        g = self.day(exp, d)
        if g is None or g.empty:
            return None
        vol = g.groupby("mins")["volume"].sum()
        ce = g[g["type"] == "CE"].pivot_table(index="mins", columns="strike", values="close").sort_index()
        pe = g[g["type"] == "PE"].pivot_table(index="mins", columns="strike", values="close").sort_index()
        ks = ce.columns.intersection(pe.columns)
        if len(ks) == 0:
            return None
        idx = ce.index.union(pe.index)
        ce, pe = ce.reindex(idx).ffill()[ks], pe.reindex(idx).ffill()[ks]
        diff = (ce - pe).to_numpy()
        absd = np.where(np.isnan(diff), np.inf, np.abs(diff))
        j = absd.argmin(axis=1)
        ok = np.isfinite(absd[np.arange(len(j)), j])
        fwd = ks.to_numpy()[j] + diff[np.arange(len(j)), j]
        out = pd.DataFrame({"mins": idx, "fwd": fwd, "volume": vol.reindex(idx).fillna(0).to_numpy()})
        return out[ok]


def forward_from_snapshot(snap: pd.DataFrame) -> float | None:
    """F = K* + C(K*) - P(K*), K* = strike with both quotes minimising |C - P|."""
    if snap is None:
        return None
    ce = snap[snap["type"] == "CE"].set_index("strike")["close"]
    pe = snap[snap["type"] == "PE"].set_index("strike")["close"]
    ks = ce.index.intersection(pe.index)
    if len(ks) == 0:
        return None
    diff = ce[ks] - pe[ks]
    k = diff.abs().idxmin()
    return float(k + diff[k])


# =================================================================== lots / calendar
def _sched(schedule, d) -> int:
    d = pd.Timestamp(d)
    v = schedule[0][1]
    for start, x in schedule:
        if d >= pd.Timestamp(start):
            v = x
    return v


@lru_cache(maxsize=None)
def _inferred_lot(sym: str, exp: date) -> int | None:
    p = C.CACHE_DIR / f"lots_{sym}.csv"
    if p.exists():
        t = pd.read_csv(p, parse_dates=["expiry"])
        t = dict(zip(t["expiry"].dt.date, t["lot"]))
        if exp in t:
            return int(t[exp]) if t[exp] > 0 else None
    f = option_files(sym).get(exp)
    if f is None:
        return None
    v = pd.read_parquet(f, columns=["volume"])["volume"].to_numpy()
    v = v[v > 0]
    lot = 0
    for c in sorted(C.LOT_CANDIDATES, reverse=True):
        if len(v) and (v % c == 0).mean() >= 0.98:
            lot = c
            break
    C.CACHE_DIR.mkdir(parents=True, exist_ok=True)
    row = pd.DataFrame({"expiry": [exp], "lot": [lot]})
    row.to_csv(p, mode="a", header=not p.exists(), index=False)
    return lot or None


def lot_size(sym: str, exp: date, mode: str | None = None) -> int:
    if mode != "flat" and (sym == "NIFTY" or C.BANKNIFTY_LOT_MODE != "flat"):
        listed = instrument_lot(sym, exp)       # contracts still listed: the exchange's own lot
        if listed:
            return listed
    if sym == "NIFTY":
        return _sched(C.NIFTY_LOTS, exp)
    mode = mode or C.BANKNIFTY_LOT_MODE
    if mode == "flat":
        return C.BANKNIFTY_FLAT_LOT
    return _inferred_lot(sym, exp) or _sched(C.BANKNIFTY_LOTS_FALLBACK, exp)


@lru_cache(maxsize=None)
def futures_contract_expiries(sym: str) -> tuple:
    out = []
    for p in (C.DATA_DIR / "fut_contracts" / sym).glob("*.parquet.gz"):
        m = FUTC_RE.search(p.name)
        if m and p.stat().st_size > 50_000:  # a few tiny files carry a wrong expiry label
            out.append(datetime.strptime(m.group(1), "%Y%m%d").date())
    return tuple(sorted(out))


INSTRUMENTS_DIR = C.DATA_DIR / "instruments"
INSTRUMENTS_LATEST = INSTRUMENTS_DIR / "instruments_kite_latest.parquet"


def sync_instruments() -> None:
    """Download today's Kite instruments snapshot. The S3 file is overwritten daily, so a dated
    copy is kept (instruments_kite_<YYYY-MM-DD>.parquet) plus instruments_kite_latest.parquet."""
    import shutil

    import boto3

    bucket, key = C.INSTRUMENTS_S3_URI[5:].split("/", 1)
    INSTRUMENTS_DIR.mkdir(parents=True, exist_ok=True)
    boto3.client("s3").download_file(bucket, key, str(INSTRUMENTS_LATEST))
    dated = INSTRUMENTS_DIR / f"instruments_kite_{date.today():%Y-%m-%d}.parquet"
    shutil.copyfile(INSTRUMENTS_LATEST, dated)
    # CSV copies for opening in a spreadsheet
    df = pd.read_parquet(INSTRUMENTS_LATEST)
    df.to_csv(dated.with_suffix(".csv"), index=False)
    df.to_csv(INSTRUMENTS_LATEST.with_suffix(".csv"), index=False)
    log(f"  downloaded {C.INSTRUMENTS_S3_URI} -> {dated} (+ .csv)")


@lru_cache(maxsize=None)
def _instruments(sym: str) -> pd.DataFrame:
    """Today's listed contracts for sym (same filter as paper_trading/Option_Quiet_Day_Harvest:
    name == sym, segment NFO-OPT for options; NFO-FUT for futures)."""
    p = INSTRUMENTS_LATEST
    if not p.exists():
        return pd.DataFrame(columns=["segment", "expiry", "lot_size"])
    d = pd.read_parquet(p, columns=["name", "segment", "instrument_type", "expiry", "lot_size"])
    d = d[(d["name"].astype(str).str.strip().str.upper() == sym)
          & d["segment"].astype(str).str.upper().isin(["NFO-OPT", "NFO-FUT"])].copy()
    d["expiry"] = pd.to_datetime(d["expiry"], errors="coerce").dt.date
    return d.dropna(subset=["expiry"])


def instrument_monthly_expiries(sym: str) -> tuple:
    """Upcoming monthly expiries = listed futures contracts (NFO-FUT)."""
    d = _instruments(sym)
    return tuple(sorted(d.loc[d["segment"].str.upper() == "NFO-FUT", "expiry"].unique()))


def instrument_option_expiries(sym: str) -> tuple:
    """Upcoming option expiries (weekly + monthly), NFO-OPT."""
    d = _instruments(sym)
    return tuple(sorted(d.loc[d["segment"].str.upper() == "NFO-OPT", "expiry"].unique()))


@lru_cache(maxsize=None)
def instrument_lot(sym: str, exp: date) -> int | None:
    """Exchange lot size of a contract still listed today (NFO-OPT rows of that expiry)."""
    d = _instruments(sym)
    v = d.loc[(d["segment"].str.upper() == "NFO-OPT") & (d["expiry"] == exp), "lot_size"]
    v = sorted(pd.to_numeric(v, errors="coerce").dropna().unique())
    return int(v[0]) if v else None


@lru_cache(maxsize=None)
def monthly_expiries(sym: str) -> tuple:
    """Monthly expiry = last option expiry of its calendar month. In the last month
    of the data the last listed expiry is only taken if it is a known futures expiry
    or falls on/after the 21st (monthlies are the last Tue/Thu), so a month cut off by
    the data edge shows up as a roll failure instead of a fake 'monthly'."""
    exps = expiries(sym)
    listed = set(instrument_monthly_expiries(sym))
    known = set(futures_contract_expiries("NIFTY")) | set(futures_contract_expiries("BANKNIFTY")) | listed
    by_month: dict = {}
    for e in exps:
        by_month.setdefault((e.year, e.month), []).append(e)
    out = []
    months = sorted(by_month)
    for i, ym in enumerate(months):
        last = max(by_month[ym])
        if i + 1 < len(months) or last in known or last.day >= 21:
            out.append(last)
    # upcoming monthlies from the instruments file (no chain on S3 yet -> roll fails as "no chain")
    lastm = max(out) if out else date.min
    out += [e for e in sorted(listed) if e > lastm and (e.year, e.month) not in {(x.year, x.month) for x in out}]
    return tuple(sorted(out))


# =================================================================== futures 1-min
def _read_fut(p) -> pd.DataFrame:
    f = pd.read_parquet(p, columns=["datetime", "open", "high", "low", "close", "volume", "expiry_date"])
    ts = pd.to_datetime(f["datetime"])
    if ts.dt.tz is not None:
        ts = ts.dt.tz_convert("Asia/Kolkata").dt.tz_localize(None)
    f["timestamp"] = ts
    f["expiry"] = pd.to_datetime(f["expiry_date"], format="mixed").dt.date
    return f.drop(columns=["datetime", "expiry_date"])


def _front_month_contracts(sym: str) -> pd.DataFrame:
    parts = []
    for p in sorted((C.DATA_DIR / "fut_contracts" / sym).glob("*.parquet.gz")):
        if p.stat().st_size < 50_000:
            continue
        m = FUTC_RE.search(p.name)
        f = _read_fut(p)
        f["expiry"] = datetime.strptime(m.group(1), "%Y%m%d").date()
        parts.append(f)
    if not parts:
        return pd.DataFrame()
    f = pd.concat(parts, ignore_index=True)
    f["date"] = f["timestamp"].dt.date
    f = f[f["expiry"] >= f["date"]]
    # front month = nearest expiry on/after the day (expiring contract still front on its expiry day)
    front = f.groupby("date")["expiry"].min().rename("front")
    f = f.join(front, on="date")
    return f[f["expiry"] == f["front"]].drop(columns="front")


def futures_1min(sym: str) -> pd.DataFrame:
    """Front-month futures 1-min bars, session 09:15-15:29, duplicates dropped, days
    with < MIN_DAY_BARS bars removed. Days after the futures data (or missing) get
    the option-chain proxy if FUT_PROXY_FALLBACK. Columns:
    timestamp, date, mins, open, high, low, close, volume, src ('fut' | 'proxy')."""
    p = C.CACHE_DIR / f"fut1m_{sym}_{C.FUT_SOURCE}_{int(C.DROP_SHORT_DAYS)}.parquet"
    if p.exists():
        return pd.read_parquet(p)
    log(f"building {sym} front-month futures 1-min series ...")
    con = _front_month_contracts(sym)
    cont = [_read_fut(x) for x in sorted((C.DATA_DIR / "fut_cont" / sym).glob("*.parquet.gz"))]
    cont = pd.concat(cont, ignore_index=True) if cont else pd.DataFrame()
    if len(cont):
        cont["date"] = cont["timestamp"].dt.date
    lo, hi = (hhmm(x) for x in C.SESSION)

    def clean(f):
        f = f.copy()
        f["mins"] = f["timestamp"].dt.hour * 60 + f["timestamp"].dt.minute
        f = f[(f["mins"] >= lo) & (f["mins"] <= hi)]
        f = f.drop_duplicates("timestamp", keep="last").sort_values("timestamp")
        if C.DROP_SHORT_DAYS:
            n = f.groupby("date")["timestamp"].transform("size")
            f = f[n >= C.MIN_DAY_BARS]
        return f

    # FUT_SOURCE "continuous": the continuous file as-is (what the prototype used;
    # it reproduces the reference levels); per-contract front month only after it ends.
    # "clean": continuous where it holds the true front month, per-contract front month
    # on days the continuous file skips or carries a far-month contract.
    con = clean(con) if len(con) else con
    cont = clean(cont) if len(cont) else cont
    cont_end = cont["date"].max() if len(cont) else date.min
    if C.FUT_SOURCE == "clean" and len(cont) and len(con):
        fx = futures_contract_expiries(sym)
        ce = cont.groupby("date")["expiry"].agg(lambda s: s.mode().iloc[0])
        good = {d for d, e in ce.items() if next((x for x in fx if x >= d), e) == e}
        con_days = set(con["date"])
        bad = sorted(set(ce.index) - good)
        if bad:
            log(f"  {sym}: continuous file not front month on {len(bad)} days -> per-contract: {bad}")
        keep_cont = cont[cont["date"].isin(good) | ~cont["date"].isin(con_days)]
        fill = con[~con["date"].isin(set(keep_cont["date"]))]
    else:
        keep_cont = cont
        fill = con[con["date"] > cont_end] if len(con) else con
    f = pd.concat([keep_cont, fill], ignore_index=True).sort_values("timestamp")
    f["src"] = "fut"
    cols = ["timestamp", "date", "mins", "open", "high", "low", "close", "volume", "src"]
    f = f[cols]
    if C.FUT_PROXY_FALLBACK:
        px = _proxy_bars(sym, set(f["date"]))
        if len(px):
            # option volume is on a different scale: give each proxy day the mean
            # daily volume of the last 20 futures days, keeping its intraday shape
            dv = f.groupby("date")["volume"].sum().iloc[-20:].mean()
            px["volume"] = px["volume"] / px.groupby("date")["volume"].transform("sum") * dv
            f = pd.concat([f, px[cols]], ignore_index=True).sort_values("timestamp")
    f = f.reset_index(drop=True)
    C.CACHE_DIR.mkdir(parents=True, exist_ok=True)
    f.to_parquet(p)
    log(f"  {sym}: {f['date'].nunique()} days ({(f.groupby('date')['src'].first() == 'proxy').sum()} proxy) "
        f"{f['date'].min()} -> {f['date'].max()}")
    return f


def _proxy_bars(sym: str, have: set) -> pd.DataFrame:
    """Chain-proxy bars for option-data days that have no futures bars."""
    ch = Chains(sym, cache_files=3)
    monthly = monthly_expiries(sym)
    exps = ch.exps
    first = min(exps) if exps else None
    days = set()
    for e in exps:
        days |= {d for d in _file_days(ch, e)}
    end = pd.Timestamp(C.OPTIONS_DATA_END).date()
    todo = sorted(d for d in days if d not in have and d <= end and first and d >= first - pd.Timedelta(days=60))
    # only after the last futures day: earlier gaps are holidays / broken sessions
    last_fut = max(have) if have else date.min
    todo = [d for d in todo if d > last_fut]
    if not todo:
        return pd.DataFrame()
    log(f"  {sym}: building chain proxy for {len(todo)} days {todo[0]} -> {todo[-1]}")
    rows = []
    for d in todo:
        # front month = nearest monthly on/after d (or nearest listed expiry when the calendar ends)
        cands = [e for e in monthly if e >= d] or [e for e in exps if e >= d]
        got = None
        for e in cands[:2] + [e for e in exps if e >= d][:2]:
            mf = ch.minute_forward(e, d)
            if mf is not None and len(mf) >= C.MIN_DAY_BARS:
                got = mf
                break
        if got is None:
            continue
        got = got.copy()
        got["date"] = d
        got["timestamp"] = pd.to_datetime(d) + pd.to_timedelta(got["mins"].astype(int), unit="m")
        got["open"] = got["high"] = got["low"] = got["close"] = got["fwd"]
        got["src"] = "proxy"
        rows.append(got)
    return pd.concat(rows, ignore_index=True) if rows else pd.DataFrame()


def _file_days(ch: Chains, e: date) -> set:
    p = C.CACHE_DIR / f"days_{ch.sym}_{e}.npy"
    if p.exists():
        return {date.fromisoformat(x) for x in np.load(p)}
    ts = pd.read_parquet(ch.files[e], columns=["timestamp"])["timestamp"]
    if ts.dt.tz is not None:
        ts = ts.dt.tz_convert("Asia/Kolkata").dt.tz_localize(None)
    ds = sorted({x.isoformat() for x in ts.dt.date.unique()})
    C.CACHE_DIR.mkdir(parents=True, exist_ok=True)
    np.save(p, np.array(ds))
    return {date.fromisoformat(x) for x in ds}


def daily_from_minutes(f: pd.DataFrame, decision: str) -> pd.DataFrame:
    """Per day: close at the decision minute (last bar <= decision), session high / low, src."""
    dm = hhmm(decision)
    g = f.groupby("date")
    dec = f[f["mins"] <= dm].groupby("date")["close"].last()
    out = pd.DataFrame({"close": dec, "high": g["high"].max(), "low": g["low"].min(),
                        "last": g["close"].last(), "src": g["src"].first()})
    return out.dropna(subset=["close"])


def load_index_daily(sym: str) -> pd.DataFrame:
    sync_instruments()
    p = C.DATA_DIR / "ohlcv_idx.parquet"
    if not p.exists():
        return pd.DataFrame(columns=["open", "high", "low", "close"])
    df = pd.read_parquet(p)
    df = df[df["SYMBOL"] == C.INDEX_SYMBOL[sym]].copy()
    df["date"] = pd.to_datetime(df["DATE_YYMMDD"]).dt.date
    df = df.rename(columns=str.lower)[["date", "open", "high", "low", "close"]]
    return df.drop_duplicates("date").sort_values("date").set_index("date")


@lru_cache(maxsize=None)
def futures_contract_daily(sym: str) -> pd.DataFrame:
    """Every futures contract's 15:20 close and last close per day (section 7 study)."""
    rows = []
    for p in sorted((C.DATA_DIR / "fut_contracts" / sym).glob("*.parquet.gz")):
        if p.stat().st_size < 50_000:
            continue
        exp = datetime.strptime(FUTC_RE.search(p.name).group(1), "%Y%m%d").date()
        f = _read_fut(p)
        f["date"] = f["timestamp"].dt.date
        f["mins"] = f["timestamp"].dt.hour * 60 + f["timestamp"].dt.minute
        f = f[(f["mins"] >= hhmm(C.SESSION[0])) & (f["mins"] <= hhmm(C.SESSION[1]))]
        dm = hhmm(C.QUARTERLY["decision_time"])
        d = pd.DataFrame({"c1520": f[f["mins"] <= dm].groupby("date")["close"].last(),
                          "last": f.groupby("date")["close"].last()})
        d["expiry"] = exp
        rows.append(d.reset_index())
    return pd.concat(rows, ignore_index=True) if rows else pd.DataFrame()
