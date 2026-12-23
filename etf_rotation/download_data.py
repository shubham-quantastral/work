"""Fetch 5-min bars for the study's ETFs that are not cached yet (./data/5min or ../etf_strategy/data/5min).
Currently only INFRABEES is missing locally.

    python download_data.py            # fetch missing only
    python download_data.py --refresh  # re-download all strategy ETFs into ./data/5min
"""
import io
import os
import sys

import boto3
import pandas as pd
from dotenv import load_dotenv

import config
from universe import ALL_ETFS

load_dotenv(config.ENV_FILE)


def cached(sym):
    return any(os.path.exists(os.path.join(d, f"{sym}.parquet")) for d in config.FIVE_MIN_DIRS)


if __name__ == "__main__":
    refresh = "--refresh" in sys.argv
    s3 = boto3.client("s3")
    out_dir = config.FIVE_MIN_DIRS[0]
    os.makedirs(out_dir, exist_ok=True)
    for sym in ALL_ETFS:
        if cached(sym) and not refresh:
            continue
        key = f"{config.FIVE_MIN_S3_PREFIX}{sym}.NSE.5min.parquet"
        try:
            b = s3.get_object(Bucket=config.S3_BUCKET, Key=key)["Body"].read()
        except s3.exceptions.NoSuchKey:
            print(f"{sym}: missing on S3")
            continue
        df = pd.read_parquet(io.BytesIO(b), columns=["date", "open", "high", "low", "close", "volume"])
        df.to_parquet(os.path.join(out_dir, f"{sym}.parquet"))
        print(f"{sym}: {len(df)} bars {df['date'].min()} -> {df['date'].max()}")
    print("missing after download:", [s for s in ALL_ETFS if not cached(s)])
