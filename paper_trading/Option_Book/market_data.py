"""Historical inputs for the T-1 plan: 1-min NIFTY futures (S3, refreshed
each evening) and NIFTY 50 daily OHLC (S3). Every function takes `today` and
only returns data strictly before it."""
from __future__ import annotations

from datetime import date
from io import BytesIO

import numpy as np
import pandas as pd

import config as C
import s3_utils


def _read_s3_parquet(key: str) -> pd.DataFrame | None:
    s3 = s3_utils.get_s3_client()
    try:
        raw = s3.get_object(Bucket=C.S3_BUCKET, Key=key)["Body"].read()
    except s3.exceptions.NoSuchKey:
        return None
    return pd.read_parquet(BytesIO(raw))


def load_futures_raw(today: date) -> pd.DataFrame:
    """Raw 1-min futures rows before `today` (this year's + last year's file)."""
    parts = []
    for y in (today.year - 1, today.year):
        df = _read_s3_parquet(f"{C.FUT_HISTORY_S3_PREFIX}/continuous_futures_{y}.parquet.gz")
        if df is not None:
            parts.append(df)
    if not parts:
        raise RuntimeError(f"no futures history under s3://{C.S3_BUCKET}/{C.FUT_HISTORY_S3_PREFIX}/")
    return pd.concat(parts, ignore_index=True)


def prepare_futures(raw: pd.DataFrame, today: date) -> pd.DataFrame:
    """-> [timestamp, date, mins, tp, high, low, close, volume] for 09:15..15:29
    bars of full sessions before `today`. Raw futures prices (no carry
    adjustment); tp = typical price (H+L+C)/3."""
    f = raw[["datetime", "high", "low", "close", "volume"]].copy()
    f["timestamp"] = pd.to_datetime(f["datetime"])
    if f["timestamp"].dt.tz is not None:
        f["timestamp"] = f["timestamp"].dt.tz_convert(C.IST).dt.tz_localize(None)
    f = f[f["timestamp"].dt.date < today]
    f["mins"] = f["timestamp"].dt.hour * 60 + f["timestamp"].dt.minute
    f = f[(f["mins"] >= 9 * 60 + 15) & (f["mins"] <= 15 * 60 + 29)]
    f = f.drop_duplicates("timestamp").sort_values("timestamp")
    f["date"] = f["timestamp"].dt.date
    bars = f.groupby("date")["timestamp"].transform("size")
    f = f[bars >= C.MIN_BARS_PER_DAY]
    f["tp"] = (f["high"] + f["low"] + f["close"]) / 3
    days = sorted(f["date"].unique())[-C.HISTORY_SESSIONS:]
    f = f[f["date"].isin(set(days))]
    return f[["timestamp", "date", "mins", "tp", "high", "low", "close", "volume"]].reset_index(drop=True)


def profile_minutes(fut: pd.DataFrame) -> pd.DataFrame:
    end = int(C.PROFILE_END_IST[:2]) * 60 + int(C.PROFILE_END_IST[3:5])
    m = fut[fut["mins"] <= end]
    return m.rename(columns={"tp": "price"})[["date", "price", "volume"]]


def daily_futures(fut: pd.DataFrame) -> pd.DataFrame:
    """Per session: 'price' = futures close of the last bar <= 15:25 (the
    PDF's 15:25 NIFTY price), 'low' / 'high' = futures low / high up to 15:25."""
    end = int(C.PROFILE_END_IST[:2]) * 60 + int(C.PROFILE_END_IST[3:5])
    m = fut[fut["mins"] <= end]
    g = m.groupby("date")
    return pd.DataFrame({"price": g["close"].last(), "low": g["low"].min(), "high": g["high"].max()})


def load_index_daily(today: date) -> pd.DataFrame:
    """NIFTY 50 daily [open, high, low, close] indexed by date, before `today`."""
    df = _read_s3_parquet(C.S3_INDEX_OHLCV)
    if df is None:
        raise RuntimeError(f"index OHLC not found: {C.S3_INDEX_OHLCV}")
    df = df[df["SYMBOL"].astype(str).str.strip().str.upper() == C.INDEX_OHLCV_SYMBOL.upper()].copy()
    df["date"] = pd.to_datetime(df["DATE_YYMMDD"]).dt.date
    df = df.rename(columns=str.lower)[["date", "open", "high", "low", "close"]]
    df = df[df["date"] < today].drop_duplicates("date").sort_values("date").set_index("date")
    return df.astype(float)


def nan_to_none(d: dict) -> dict:
    out = {}
    for k, v in d.items():
        if isinstance(v, (float, np.floating)):
            out[k] = None if not np.isfinite(v) else float(v)
        elif isinstance(v, np.integer):
            out[k] = int(v)
        else:
            out[k] = v
    return out
