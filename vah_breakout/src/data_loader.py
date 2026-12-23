"""Download 5-minute OHLCV bars from S3, resample to 1-hour."""
import io
import re
from urllib.parse import urlparse

import boto3
import pandas as pd

import config

_s3 = boto3.client("s3")


def _parse_s3_path(s3_path: str):
    parsed = urlparse(s3_path)
    return parsed.netloc, parsed.path.lstrip("/")


def _list_year_keys(symbol: str):
    bucket, prefix = _parse_s3_path(config.S3_SOURCE_FILE_PATH)
    full_prefix = f"{prefix}/{symbol.lower()}."
    paginator = _s3.get_paginator("list_objects_v2")
    keys = []
    for page in paginator.paginate(Bucket=bucket, Prefix=full_prefix):
        for obj in page.get("Contents", []):
            key = obj["Key"]
            fname = key.split("/")[-1]
            m = re.match(rf"^{re.escape(symbol.lower())}\.(\d{{4}})\.parquet\.gz$", fname)
            if m:
                keys.append((int(m.group(1)), key))
    return sorted(keys)


def load_raw_5min(symbol: str) -> pd.DataFrame:
    """Return 5-min OHLCV bars for a symbol across all available years, fetched fresh from S3."""
    bucket, _ = _parse_s3_path(config.S3_SOURCE_FILE_PATH)
    year_keys = _list_year_keys(symbol)
    if not year_keys:
        raise FileNotFoundError(f"No S3 objects found for symbol '{symbol}' under {config.S3_SOURCE_FILE_PATH}")

    frames = []
    for _, key in year_keys:
        obj = _s3.get_object(Bucket=bucket, Key=key)
        df = pd.read_parquet(io.BytesIO(obj["Body"].read()))
        frames.append(df)

    df = pd.concat(frames, ignore_index=True)
    df["datetime"] = pd.to_datetime(df["datetime"])
    df = df.dropna(subset=["open", "high", "low", "close"])
    df = df.drop_duplicates(subset=["datetime"]).sort_values("datetime")
    df = df.set_index("datetime")[["open", "high", "low", "close", "volume"]]
    df["volume"] = df["volume"].fillna(0.0)
    return df


def resample_to_hourly(df_5min: pd.DataFrame) -> pd.DataFrame:
    """Resample 5-min bars to 1-hour bars, anchored to each trading day's first bar
    (market open), rather than a fixed UTC hour grid — avoids spurious bins across
    the overnight/weekend gap and stays correct across DST transitions."""
    out_frames = []
    for _, day_df in df_5min.groupby(df_5min.index.date):
        day_df = day_df.sort_index()
        origin = day_df.index[0]
        agg = day_df.resample("1h", origin=origin).agg(
            {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}
        )
        agg = agg.dropna(subset=["open", "high", "low", "close"])
        out_frames.append(agg)
    if not out_frames:
        return pd.DataFrame(columns=["open", "high", "low", "close", "volume"])
    return pd.concat(out_frames).sort_index()


def load_hourly(symbol: str) -> pd.DataFrame:
    df_5min = load_raw_5min(symbol)
    return resample_to_hourly(df_5min)


def load_daily(symbol: str) -> pd.DataFrame:
    """Daily bars derived from 5-min data (used for stop/time-exit checks and RS ranking)."""
    df_5min = load_raw_5min(symbol)
    daily = df_5min.resample("1D").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}
    )
    return daily.dropna(subset=["open", "high", "low", "close"])
