import os
import boto3
import pandas as pd
from io import BytesIO
from dotenv import load_dotenv
from config import S3_BUCKET, S3_KEY_PARQUET_5MINUTE, OUTPUT_FOLDER_FOR_1H, MARKET_START, MARKET_END, CONSTITUENT_FILE_FOLDER, INDEX_TO_CALCULATE_MRS

load_dotenv()


def get_s3_client():
    return boto3.client("s3")


def get_symbols_from_constituent(s3_client) -> list[str]:
    """Fetch latest constituent file from S3 and return symbols for INDEX_TO_CALCULATE_MRS."""
    path = CONSTITUENT_FILE_FOLDER.replace("s3://", "")
    bucket, prefix = path.split("/", 1)

    paginator = s3_client.get_paginator("list_objects_v2")
    pages = paginator.paginate(Bucket=bucket, Prefix=prefix)

    files = []
    for page in pages:
        for obj in page.get("Contents", []):
            key = obj["Key"]
            if not key.endswith("/"):
                files.append((obj["LastModified"], key))

    if not files:
        raise FileNotFoundError(f"No constituent files found at {CONSTITUENT_FILE_FOLDER}")

    latest_key = max(files, key=lambda x: x[0])[1]
    response = s3_client.get_object(Bucket=bucket, Key=latest_key)
    content = response["Body"].read()

    if latest_key.endswith(".parquet"):
        df = pd.read_parquet(BytesIO(content))
    else:
        df = pd.read_csv(BytesIO(content))

    df.columns = [c.strip() for c in df.columns]
    df = df[df["index_name"].isin(INDEX_TO_CALCULATE_MRS)]
    return df["Symbol"].dropna().str.strip().unique().tolist()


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


def create_1h() -> set[str]:
    """Resample 5-min S3 data to 1H and save per-symbol CSVs. Returns symbols missing from S3."""
    os.makedirs(OUTPUT_FOLDER_FOR_1H, exist_ok=True)
    s3 = get_s3_client()

    symbols = get_symbols_from_constituent(s3)
    print(f"[create_1h] Loaded {len(symbols)} symbols from constituent file")

    missing_5min: set[str] = set()

    for symbol in symbols:
        key = f"{S3_KEY_PARQUET_5MINUTE}{symbol.upper()}.NSE.5min.parquet"

        try:
            df = load_parquet_from_s3(s3, key)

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


if __name__ == "__main__":
    missing = create_1h()
    if missing:
        print(f"\n[create_1h] Missing symbols: {sorted(missing)}")
