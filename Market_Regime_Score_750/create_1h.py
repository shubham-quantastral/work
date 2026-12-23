import os
import boto3
import pandas as pd
from io import BytesIO
from dotenv import load_dotenv
from config import S3_BUCKET, S3_KEY_PARQUET_5MINUTE, OUTPUT_FOLDER_FOR_1H, MARKET_START, MARKET_END

load_dotenv()


def get_s3_client():
    return boto3.client("s3")


def list_5min_files(s3_client):
    paginator = s3_client.get_paginator("list_objects_v2")
    pages = paginator.paginate(Bucket=S3_BUCKET, Prefix=S3_KEY_PARQUET_5MINUTE)
    keys = []
    for page in pages:
        for obj in page.get("Contents", []):
            key = obj["Key"]
            if key.endswith(".parquet"):
                keys.append(key)
    return keys


def load_parquet_from_s3(s3_client, key):
    response = s3_client.get_object(Bucket=S3_BUCKET, Key=key)
    return pd.read_parquet(BytesIO(response["Body"].read()))


def resample_to_1h(df):
    df = df.copy()
    df.index = pd.to_datetime(df.index)

    # Filter to market hours
    df = df.between_time(MARKET_START, MARKET_END)

    ohlcv = df.resample("1h", label="left", closed="left", offset="15min").agg({
        "open": "first",
        "high": "max",
        "low": "min",
        "close": "last",
        "volume": "sum",
    }).dropna(subset=["open", "close"])

    return ohlcv


def create_1h(symbols: list[str]) -> set[str]:
    """Resample 5-min S3 data to 1H and save per-symbol CSVs. Returns symbols missing from S3."""
    os.makedirs(OUTPUT_FOLDER_FOR_1H, exist_ok=True)
    s3 = get_s3_client()

    keys = list_5min_files(s3)

    # Build symbol -> s3 key mapping (filename stem == symbol)
    key_map: dict[str, str] = {}
    for key in keys:
        stem = os.path.splitext(os.path.basename(key))[0].upper()
        key_map[stem] = key

    missing_5min: set[str] = set()

    for symbol in symbols:
        sym_upper = f'{symbol}.NSE.5min'.upper()
        
        if sym_upper not in key_map.keys():
            missing_5min.add(symbol)
            continue

        try:
            df = load_parquet_from_s3(s3, key_map[sym_upper])

            # Normalise column names
            df.columns = [c.lower() for c in df.columns]

            # Set datetime index if not already
            if not isinstance(df.index, pd.DatetimeIndex):
                date_col = next((c for c in df.columns if "date" in c or "time" in c), None)
                if date_col:
                    df = df.set_index(date_col)
                    df.index = pd.to_datetime(df.index)

            hourly = resample_to_1h(df)
            out_path = os.path.join(OUTPUT_FOLDER_FOR_1H, f"{symbol}.csv")
            hourly.to_csv(out_path)
            print(f"[create_1h] Saved {out_path}")

        except Exception as exc:
            print(f"[create_1h] ERROR for {symbol}: {exc}")
            missing_5min.add(symbol)

    return missing_5min
