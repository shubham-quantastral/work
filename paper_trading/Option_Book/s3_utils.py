"""S3 helpers. Objects for this strategy live under
s3://S3_BUCKET/S3_PATH_PREFIX/<subpath>; inputs are read by full key."""
from __future__ import annotations

import os

import boto3
from botocore.exceptions import ClientError, ProfileNotFound

import config

_CLIENT = None


def get_s3_client():
    """Credentials, first match wins:
    1. AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY from .env (loaded by config),
    2. config.AWS_PROFILE_NAME if that profile exists on this box,
    3. boto3's default chain (e.g. the EC2 instance role)."""
    global _CLIENT
    if _CLIENT is None:
        region = os.environ.get("AWS_REGION", "ap-south-1")
        key, secret = os.environ.get("AWS_ACCESS_KEY_ID"), os.environ.get("AWS_SECRET_ACCESS_KEY")
        if key and secret:
            session = boto3.Session(aws_access_key_id=key, aws_secret_access_key=secret,
                                    aws_session_token=os.environ.get("AWS_SESSION_TOKEN") or None)
            source = ".env keys"
        else:
            try:
                session = boto3.Session(profile_name=config.AWS_PROFILE_NAME)
                source = f"profile {config.AWS_PROFILE_NAME!r}"
            except ProfileNotFound:
                session = boto3.Session()
                source = "default chain"
        print(f"[s3_utils] S3 credentials: {source} (region {region})")
        _CLIENT = session.client("s3", region_name=region)
    return _CLIENT


def upload_file(local_path: str, s3_subpath: str) -> str:
    key = f"{config.S3_PATH_PREFIX}/{s3_subpath}"
    get_s3_client().upload_file(local_path, config.S3_BUCKET, key)
    return f"s3://{config.S3_BUCKET}/{key}"


def download_file(s3_subpath: str, local_path: str) -> bool:
    """False if the object does not exist."""
    key = f"{config.S3_PATH_PREFIX}/{s3_subpath}"
    client = get_s3_client()
    try:
        client.head_object(Bucket=config.S3_BUCKET, Key=key)
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") in ("404", "403", "NoSuchKey", "NotFound"):
            return False
        raise
    os.makedirs(os.path.dirname(local_path) or ".", exist_ok=True)
    client.download_file(config.S3_BUCKET, key, local_path)
    print(f"  [s3_utils] downloaded s3://{config.S3_BUCKET}/{key} -> {local_path}")
    return True
