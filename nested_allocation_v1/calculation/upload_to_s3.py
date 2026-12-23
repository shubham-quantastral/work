"""
Upload output files to S3:
    - Per-stock CSVs → S3_PREFIX_EQ_SAVE/{SYMBOL}.csv
    - allocation_summary.csv → S3_PREFIX_AUX_SAVE/allocation_summary.csv
    - cap_allocation.csv → S3_PREFIX_AUX_SAVE/cap_allocation.csv

Usage:
    python upload_to_s3.py
"""

import os
import boto3
from dotenv import load_dotenv
from config import (
    S3_BUCKET, S3_PREFIX_EQ_SAVE, S3_PREFIX_AUX_SAVE,
    LOCAL_STOCK_DIR, ALLOCATION_SUMMARY_CSV, CAP_ALLOCATION_CSV,
)

load_dotenv(".env")


def upload_file(s3_client, local_path: str, s3_key: str):
    """Upload a single file to S3."""
    s3_client.upload_file(local_path, S3_BUCKET, s3_key)


def main():
    s3 = boto3.client("s3")

    # Upload per-stock files
    stock_dir = LOCAL_STOCK_DIR
    if os.path.isdir(stock_dir):
        files = [f for f in os.listdir(stock_dir) if f.endswith(".csv")]
        print(f"Uploading {len(files)} stock files to s3://{S3_BUCKET}/{S3_PREFIX_EQ_SAVE}")
        for i, fname in enumerate(files):
            local_path = os.path.join(stock_dir, fname)
            s3_key = S3_PREFIX_EQ_SAVE + fname
            upload_file(s3, local_path, s3_key)
            if (i + 1) % 100 == 0:
                print(f"  Uploaded {i + 1}/{len(files)}")
        print(f"  Done: {len(files)} stock files uploaded.")

    # Upload allocation files
    print(f"Uploading allocation files to s3://{S3_BUCKET}/{S3_PREFIX_AUX_SAVE}")
    for fname in [ALLOCATION_SUMMARY_CSV, CAP_ALLOCATION_CSV]:
        if os.path.exists(fname):
            s3_key = S3_PREFIX_AUX_SAVE + fname
            upload_file(s3, fname, s3_key)
            print(f"  Uploaded {fname}")

    print("All uploads complete.")


if __name__ == "__main__":
    main()
