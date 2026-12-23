import os
from io import BytesIO
from urllib.parse import urlparse

import boto3
import pandas as pd


def get_s3_client():
    return boto3.client("s3", region_name=os.environ.get("AWS_REGION"))


def split_s3_uri(uri: str) -> tuple[str, str]:
    parsed = urlparse(uri)
    return parsed.netloc, parsed.path.lstrip("/")


def get_latest_s3_file(client, bucket: str, prefix: str) -> str | None:
    paginator = client.get_paginator("list_objects_v2")
    latest = None
    for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
        for obj in page.get("Contents", []):
            if obj["Key"].endswith("/"):
                continue
            if latest is None or obj["LastModified"] > latest["LastModified"]:
                latest = obj
    return latest["Key"] if latest else None


def read_table_from_s3(client, bucket: str, key: str) -> pd.DataFrame:
    response = client.get_object(Bucket=bucket, Key=key)
    body = response["Body"].read()
    if key.endswith(".parquet"):
        return pd.read_parquet(BytesIO(body))
    return pd.read_csv(BytesIO(body))


def export_to_s3_csv(client, bucket: str, df: pd.DataFrame, key: str) -> str:
    buf = BytesIO()
    buf.write(df.to_csv(index=False).encode("utf-8"))
    buf.seek(0)
    client.upload_fileobj(buf, bucket, key)
    print(f"Uploaded: s3://{bucket}/{key}")
    return f"s3://{bucket}/{key}"


def export_file_to_s3(client, bucket: str, local_path: str, key: str) -> str:
    client.upload_file(local_path, bucket, key)
    print(f"Uploaded: s3://{bucket}/{key}")
    return f"s3://{bucket}/{key}"
