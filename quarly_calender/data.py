"""Data layer: download the monthly-expiry NIFTY option chains from S3 and
build a 15:20 snapshot table.

snapshots.parquet (CACHE_DIR): one row per (expiry, date, type, strike) with
  close   : close of the last 1-min bar at or before 15:20 that day
  fresh   : True if that strike traded (volume > 0) on that day up to 15:20
"""
from __future__ import annotations

import re
import time as _time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime

import pandas as pd

import config as C

FILE_RE = re.compile(r"nifty_data_(\d{4}-\d{2}-\d{2})\.parquet$")


def log(msg: str) -> None:
    print(f"[{datetime.now():%H:%M:%S}] {msg}", flush=True)


def _monthly_expiries(objs: dict) -> list[date]:
    """The monthly contract of each calendar month = the largest file of that month
    (it carries ~3 months of bars; weeklies carry ~1). Weekly files moved by a holiday
    (e.g. 2025-04-30) can sit after the monthly, so 'last of month' is not used.
    A month whose monthly file is missing/partial is rejected later by the span check."""
    by_month = {}
    for e, (_, size) in objs.items():
        by_month.setdefault((e.year, e.month), []).append((size, e))
    return sorted(max(v)[1] for v in by_month.values())


def sync_from_s3(force: bool = False) -> None:
    import boto3

    s3 = boto3.client("s3")
    log(f"listing s3://{C.S3_BUCKET}/{C.S3_CHAIN_PREFIX}")
    objs = {}
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=C.S3_BUCKET, Prefix=C.S3_CHAIN_PREFIX):
        for o in page.get("Contents", []):
            m = FILE_RE.search(o["Key"])
            if m:
                objs[date.fromisoformat(m.group(1))] = (o["Key"], o["Size"])
    exps = sorted(objs)
    monthly = _monthly_expiries(objs)
    C.CHAIN_DIR.mkdir(parents=True, exist_ok=True)
    todo = []
    for e in monthly:
        key, size = objs[e]
        dst = C.CHAIN_DIR / key.rsplit("/", 1)[-1]
        if force or not dst.exists() or dst.stat().st_size != size:
            todo.append((key, dst, size))
    log(f"{len(exps)} expiry files on S3, {len(monthly)} monthly; {len(todo)} to download "
        f"({sum(t[2] for t in todo) / 1e6:,.0f} MB)")

    def get(t):
        key, dst, size = t
        s3.download_file(C.S3_BUCKET, key, str(dst))
        log(f"  {dst.name} {size / 1e6:,.1f} MB")

    with ThreadPoolExecutor(8) as ex:
        list(ex.map(get, todo))


def monthly_files() -> dict[date, "Path"]:
    out = {}
    for p in C.CHAIN_DIR.glob("nifty_data_*.parquet"):
        out[date.fromisoformat(FILE_RE.search(p.name).group(1))] = p
    return dict(sorted(out.items()))


def _snap_one(exp: date, path) -> pd.DataFrame:
    df = pd.read_parquet(path, columns=["timestamp", "close", "volume", "strike", "type"])
    if len(df) < C.MIN_MONTHLY_ROWS:
        log(f"  {exp}: only {len(df):,} rows -> treated as missing")
        return pd.DataFrame()
    ts = df["timestamp"]
    if ts.dt.tz is not None:
        ts = ts.dt.tz_convert("Asia/Kolkata").dt.tz_localize(None)
    df["timestamp"] = ts
    h, m = map(int, C.SNAP_TIME.split(":"))
    df = df[(ts.dt.hour * 60 + ts.dt.minute) <= h * 60 + m]
    df["date"] = df["timestamp"].dt.date
    span = (df["date"].max() - df["date"].min()).days
    if span < C.MIN_MONTHLY_SPAN_DAYS:
        log(f"  {exp}: only {span} days of history -> not a monthly contract, skipped")
        return pd.DataFrame()
    df = df.sort_values("timestamp")
    keys = ["date", "type", "strike"]
    last = df.groupby(keys, as_index=False).last()[keys + ["close"]]
    traded = df[df["volume"] > 0].groupby(keys).size().rename("n").reset_index()
    last = last.merge(traded, on=keys, how="left")
    last["fresh"] = last["n"].fillna(0) > 0
    last["expiry"] = exp
    return last.drop(columns="n")


def build_cache(rebuild: bool = False) -> pd.DataFrame:
    p = C.CACHE_DIR / "snapshots.parquet"
    if p.exists() and not rebuild:
        return pd.read_parquet(p)
    files = monthly_files()
    if not files:
        raise SystemExit("no chain files: run  python backtest.py --sync")
    C.CACHE_DIR.mkdir(parents=True, exist_ok=True)
    t0 = _time.time()
    parts = []
    for exp, path in files.items():
        s = _snap_one(exp, path)
        if len(s):
            parts.append(s)
            log(f"  snapshot {exp}: {s['date'].nunique()} days {s['date'].min()} -> {s['date'].max()}")
    snaps = pd.concat(parts, ignore_index=True)
    snaps.to_parquet(p)
    log(f"snapshots built in {_time.time() - t0:,.0f}s")
    return snaps
