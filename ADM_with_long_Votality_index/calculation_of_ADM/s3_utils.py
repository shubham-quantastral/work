import os
from io import BytesIO

import boto3
import pandas as pd
from botocore.exceptions import ClientError


def get_s3_client():
    return boto3.client("s3", region_name=os.environ.get("AWS_REGION"))


def s3_exists(client, bucket: str, key: str) -> bool:
    try:
        client.head_object(Bucket=bucket, Key=key)
        return True
    except ClientError as e:
        if e.response["Error"]["Code"] == "404":
            return False
        raise


def read_csv_from_s3(client, bucket: str, key: str) -> pd.DataFrame:
    buf = BytesIO()
    client.download_fileobj(bucket, key, buf)
    buf.seek(0)
    return pd.read_csv(buf)


def export_to_s3_csv(client, bucket: str, df: pd.DataFrame, key: str) -> str:
    buf = BytesIO()
    buf.write(df.to_csv(index=False).encode("utf-8"))
    buf.seek(0)
    client.upload_fileobj(buf, bucket, key)
    print(f"Uploaded: s3://{bucket}/{key}")
    return f"s3://{bucket}/{key}"



def get_latest_s3_file(client, bucket: str, prefix: str) -> str | None:
    paginator = client.get_paginator("list_objects_v2")
    latest = None
    for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
        for obj in page.get("Contents", []):
            if latest is None or obj["LastModified"] > latest["LastModified"]:
                latest = obj
    return latest["Key"] if latest else None


def load_symbols_from_s3(client, bucket: str, prefix: str, col: str) -> list[str]:
    key = get_latest_s3_file(client, bucket, prefix)
    if key is None:
        raise FileNotFoundError(f"No files found under s3://{bucket}/{prefix}")
    df = read_csv_from_s3(client, bucket, key)
    print(f"Loaded {len(df)} symbols from s3://{bucket}/{key}")
    return df[col].unique().tolist()


