"""
S3 data loaders for Rich & Quiet strategy.

S3_FUTURES : 1-min continuous futures, one .parquet.gz per year
             columns: open, high, low, close, datetime, volume, ...
S3_CHAINS  : weekly options chain, one .parquet per expiry
             filename: Chain_YYYYMMDD.parquet (YYYYMMDD = expiry date)
             columns: DATETIME, EXPIRY_DATE, UNDERLYING_PRICE, STRIKE_PRICE,
                      CALL_IV, CALL_LTP, PUT_IV, PUT_LTP, ...
"""

import io
import os
from datetime import datetime, date
from functools import lru_cache

import boto3
import pandas as pd

import config


def _s3():
    return boto3.client(
        "s3",
        aws_access_key_id=os.environ["AWS_ACCESS_KEY_ID"],
        aws_secret_access_key=os.environ["AWS_SECRET_ACCESS_KEY"],
        region_name=os.environ.get("AWS_REGION", "ap-south-1"),
        config=boto3.session.Config(read_timeout=300, connect_timeout=30),
    )


FUTURES_COLS = ["datetime", "open", "high", "low", "close"]

CHAIN_COLS = [
    "DATETIME", "UNDERLYING_PRICE", "STRIKE_PRICE",
    "CALL_IV", "CALL_LTP",
    "PUT_IV",  "PUT_LTP",
]

def _read_parquet(key: str, columns: list | None = None) -> pd.DataFrame:
    obj = _s3().get_object(Bucket=config.S3_BUCKET, Key=key)
    return pd.read_parquet(io.BytesIO(obj["Body"].read()), columns=columns)


# ── Futures / index data ─────────────────────────────────────────────────────

def load_daily_futures(start_year: int, end_year: int) -> pd.DataFrame:
    """
    Load 1-min futures data for the given year range and resample to daily OHLCV.
    Returns DataFrame indexed by date with columns: open, high, low, close.
    """
    frames = []
    for year in range(start_year, end_year + 1):
        key = f"{config.S3_FUTURES}/continuous_futures_{year}.parquet.gz"
        try:
            df = _read_parquet(key, columns=FUTURES_COLS)
            frames.append(df)
        except Exception as e:
            print(f"  [WARN] Futures {year} not loaded: {e}")
    if not frames:
        raise RuntimeError("No futures data loaded from S3")

    raw = pd.concat(frames, ignore_index=True)
    raw["datetime"] = pd.to_datetime(raw["datetime"])
    raw = raw.set_index("datetime").sort_index()

    daily = raw[["open", "high", "low", "close"]].resample("B").agg(
        open=("open", "first"),
        high=("high", "max"),
        low=("low", "min"),
        close=("close", "last"),
    ).dropna()
    daily.index = pd.to_datetime(daily.index)
    return daily


# ── Options chain data ───────────────────────────────────────────────────────

def list_chain_expiries() -> list:
    """Return sorted list of available expiry dates (as datetime) from S3."""
    s3 = _s3()
    paginator = s3.get_paginator("list_objects_v2")
    expiries = []
    for page in paginator.paginate(Bucket=config.S3_BUCKET,
                                   Prefix=config.S3_CHAINS + "/"):
        for obj in page.get("Contents", []):
            fname = obj["Key"].split("/")[-1]
            if fname.startswith("Chain_") and fname.endswith(".parquet"):
                try:
                    expiries.append(datetime.strptime(fname[6:14], "%Y%m%d"))
                except ValueError:
                    pass
    return sorted(expiries)


@lru_cache(maxsize=3)
def load_chain(expiry_dt: datetime) -> pd.DataFrame:
    """Load and cache the option chain file for a given expiry date.
    Cache kept tiny (3 slots) so memory stays low on small EC2 instances."""
    key = f"{config.S3_CHAINS}/Chain_{expiry_dt.strftime('%Y%m%d')}.parquet"
    df = _read_parquet(key, columns=CHAIN_COLS)
    df["DATETIME"] = pd.to_datetime(df["DATETIME"])
    return df


def load_chain_nocache(expiry_dt: datetime) -> pd.DataFrame:
    """Load chain without caching — use for one-shot passes (IV history build)."""
    key = f"{config.S3_CHAINS}/Chain_{expiry_dt.strftime('%Y%m%d')}.parquet"
    df = _read_parquet(key, columns=CHAIN_COLS)
    df["DATETIME"] = pd.to_datetime(df["DATETIME"])
    return df


def find_chain_expiry(entry_date, expiries: list):
    """
    Given an entry date, find the best chain expiry that satisfies
    DTE_MIN <= DTE <= DTE_MAX (closest to DTE_TARGET wins).
    Returns datetime or None.
    """
    entry = pd.Timestamp(entry_date).date()
    candidates = []
    for exp in expiries:
        dte = (exp.date() - entry).days
        if config.DTE_MIN <= dte <= config.DTE_MAX:
            candidates.append((abs(dte - config.DTE_TARGET), exp))
    return min(candidates)[1] if candidates else None


# ── Chain snapshot helpers ───────────────────────────────────────────────────

def _snap(chain_df: pd.DataFrame, query_date, target_time: pd.Timestamp) -> pd.DataFrame:
    """Return the snapshot row(s) closest to target_time on query_date."""
    qdate = pd.Timestamp(query_date).date()
    day = chain_df[chain_df["DATETIME"].dt.date == qdate]
    if day.empty:
        return pd.DataFrame()
    closest_t = min(day["DATETIME"].unique(), key=lambda t: abs(t - target_time))
    return day[day["DATETIME"] == closest_t]


def eod_snapshot(chain_df: pd.DataFrame, query_date) -> pd.DataFrame:
    """EOD snapshot (~15:25) for a given date."""
    qdate = pd.Timestamp(query_date).date()
    target = pd.Timestamp(qdate) + pd.Timedelta(
        hours=config.EOD_HOUR, minutes=config.EOD_MINUTE
    )
    return _snap(chain_df, qdate, target)


def open_snapshot(chain_df: pd.DataFrame, query_date) -> pd.DataFrame:
    """Opening snapshot (~09:15) for a given date."""
    qdate = pd.Timestamp(query_date).date()
    target = pd.Timestamp(qdate) + pd.Timedelta(hours=9, minutes=15)
    return _snap(chain_df, qdate, target)


# ── S3 upload helper ─────────────────────────────────────────────────────────

def upload_s3(content: bytes, key: str, content_type: str = "application/octet-stream"):
    _s3().put_object(
        Bucket=config.S3_BUCKET,
        Key=key,
        Body=content,
        ContentType=content_type,
    )
    print(f"  → s3://{config.S3_BUCKET}/{key}")
