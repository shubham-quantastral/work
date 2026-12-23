import os

import boto3
import pandas as pd
from dotenv import load_dotenv

import config

load_dotenv()


def _download_from_s3(s3_path: str, local_path: str) -> None:
    assert s3_path.startswith("s3://"), f"expected an s3:// path, got {s3_path}"
    bucket, key = s3_path[len("s3://"):].split("/", 1)
    os.makedirs(os.path.dirname(local_path), exist_ok=True)
    print(f"Downloading {s3_path} -> {local_path} ...")
    s3 = boto3.client("s3", region_name=config.AWS_REGION)
    s3.download_file(bucket, key, local_path)
    print("Download complete.")


def _load_universe() -> set:
    symbols = pd.read_csv(config.SYMBOL_CSV_PATH)["Symbol"].astype(str).str.strip()
    return set(symbols.unique())


def load_price_data(force_download: bool = False) -> pd.DataFrame:
    """Load OHLCV data for every symbol in Symbol.csv, filtered to config.EXCHANGE.

    Downloads and caches the parquet file from config.S3_DATA_PATH on first use.
    Returns a long-format DataFrame sorted by (underlying, date).
    """
    if force_download or not os.path.exists(config.LOCAL_DATA_CACHE):
        _download_from_s3(config.S3_DATA_PATH, config.LOCAL_DATA_CACHE)

    df = pd.read_parquet(
        config.LOCAL_DATA_CACHE,
        columns=["date", "underlying", "exchange", "open", "high", "low", "close", "volume"],
    )

    df = df[df["exchange"] == config.EXCHANGE]

    universe = _load_universe()
    available = set(df["underlying"].unique())
    missing = sorted(universe - available)
    if missing:
        preview = ", ".join(missing[:10]) + ("..." if len(missing) > 10 else "")
        print(f"Warning: {len(missing)} symbols from Symbol.csv have no {config.EXCHANGE} data and will be skipped: {preview}")

    df = df[df["underlying"].isin(universe)].copy()

    df["date"] = pd.to_datetime(df["date"]).dt.tz_localize(None).dt.normalize()
    df = df.drop_duplicates(subset=["underlying", "date"], keep="last")
    df = df.sort_values(["underlying", "date"]).reset_index(drop=True)

    for col in ("open", "high", "low", "close"):
        df[col] = df[col].astype("float32")
    df["volume"] = df["volume"].astype("float32")

    return df
