import os
from io import BytesIO

import boto3
import pandas as pd
from botocore.exceptions import ClientError


def get_s3_client():
    return boto3.client("s3", region_name=os.environ.get("AWS_REGION"))


def export_to_s3_csv(client, bucket: str, df: pd.DataFrame, key: str) -> str:
    buf = BytesIO()
    buf.write(df.to_csv(index=False).encode("utf-8"))
    buf.seek(0)
    client.upload_fileobj(buf, bucket, key)
    print(f"Uploaded: s3://{bucket}/{key}")
    return f"s3://{bucket}/{key}"


def list_s3_files(client, bucket: str, prefix: str) -> list[str]:
    """List all object keys under an S3 prefix."""
    keys = []
    paginator = client.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
        for obj in page.get("Contents", []):
            key = obj["Key"]
            if not key.endswith("/"):
                keys.append(key)
    return keys


def read_s3_file(client, bucket: str, key: str) -> pd.DataFrame:
    """Read a single CSV or Parquet file from S3."""
    buf = BytesIO()
    client.download_fileobj(bucket, key, buf)
    buf.seek(0)
    if ".parquet" in key:
        return pd.read_parquet(buf, engine="pyarrow")
    return pd.read_csv(buf)


def load_all_etf_files(client, bucket: str, folder_prefix: str) -> pd.DataFrame:
    """Load all files from an S3 folder and concatenate into one DataFrame."""
    keys = list_s3_files(client, bucket, folder_prefix)
    if not keys:
        raise FileNotFoundError(f"No files found under s3://{bucket}/{folder_prefix}")

    frames = []
    for key in keys:
        print(f"  Reading s3://{bucket}/{key}")
        df = read_s3_file(client, bucket, key)
        frames.append(df)

    combined = pd.concat(frames, ignore_index=True)
    print(f"Loaded {len(combined)} rows from {len(keys)} files.")
    return combined
