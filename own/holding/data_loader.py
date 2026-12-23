import os
import time

import boto3
import pandas as pd

import config


def _download_from_s3(local_path: str) -> None:
    os.makedirs(os.path.dirname(local_path) or ".", exist_ok=True)
    assert config.S3_DATA_PATH.startswith("s3://")
    bucket, key = config.S3_DATA_PATH[len("s3://"):].split("/", 1)

    session = boto3.session.Session(
        aws_access_key_id=config.AWS_ACCESS_KEY_ID,
        aws_secret_access_key=config.AWS_SECRET_ACCESS_KEY,
        region_name=config.AWS_REGION,
    )
    s3 = session.client("s3")
    tmp_path = local_path + ".tmp"
    s3.download_file(bucket, key, tmp_path)
    os.replace(tmp_path, local_path)


def _ensure_local_cache() -> str:
    local_path = config.LOCAL_DATA_CACHE_PATH
    stale = True
    if os.path.exists(local_path):
        age_hours = (time.time() - os.path.getmtime(local_path)) / 3600
        stale = age_hours > config.CACHE_TTL_HOURS
    if stale:
        _download_from_s3(local_path)
    return local_path


def load_symbols() -> list:
    df = pd.read_csv(config.SYMBOL_CSV_PATH)
    return sorted(df[config.SYMBOL_COLUMN].dropna().unique().tolist())


def load_price_matrices(symbols: list, start_date: str, warmup_days: int) -> tuple:
    """Returns (close_wide, high_wide): wide DataFrames indexed by date, one
    column per symbol, values = close / intraday-high price respectively.

    `warmup_days` extra *calendar* days are fetched before `start_date` so the
    longest moving average / lookback has enough history right at the
    backtest start.
    """
    local_path = _ensure_local_cache()

    fetch_start = pd.Timestamp(start_date) - pd.Timedelta(days=warmup_days)

    df = pd.read_parquet(
        local_path,
        columns=["date", "close", "high", "underlying", "exchange"],
        filters=[
            ("exchange", "==", config.EXCHANGE),
            ("underlying", "in", symbols),
        ],
    )

    df["date"] = pd.to_datetime(df["date"]).dt.tz_localize(None).dt.normalize()
    df = df[df["date"] >= fetch_start]

    if config.BACKTEST_END_DATE:
        df = df[df["date"] <= pd.Timestamp(config.BACKTEST_END_DATE)]

    close_wide = df.pivot_table(index="date", columns="underlying", values="close", aggfunc="last").sort_index()
    high_wide = df.pivot_table(index="date", columns="underlying", values="high", aggfunc="last").sort_index()

    missing = sorted(set(symbols) - set(close_wide.columns))
    if missing:
        print(f"[data_loader] {len(missing)} symbols from {config.SYMBOL_CSV_PATH} "
              f"had no {config.EXCHANGE} price data and will be skipped: {missing[:10]}"
              f"{'...' if len(missing) > 10 else ''}")

    return close_wide, high_wide
