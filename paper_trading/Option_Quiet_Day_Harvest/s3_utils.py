"""Upload local paper-trade CSVs to S3 under config.S3_PATH_PREFIX.

S3 has no real append; we emulate it by keeping one dated object per day
(the local CSV is itself appended to all day, then re-uploaded — new days
land as new keys, so history under the prefix only grows).
"""

import os

import boto3
from botocore.exceptions import ClientError

import config


def get_s3_client():
    # Explicit profile session, not the default credential chain -- the
    # default chain can resolve to a different, less-privileged identity
    # than AWS_PROFILE_NAME (see the same note in _spot_reference() in
    # nifty_live_option_quiet_day_harvest.py).
    session = boto3.Session(profile_name=config.AWS_PROFILE_NAME)
    return session.client("s3", region_name=os.environ.get("AWS_REGION", "ap-south-1"))


def upload_file(local_path: str, s3_subpath: str) -> str:
    """Upload local_path to s3://S3_BUCKET/S3_PATH_PREFIX/s3_subpath."""
    key = f"{config.S3_PATH_PREFIX}/{s3_subpath}"
    get_s3_client().upload_file(local_path, config.S3_BUCKET, key)
    uri = f"s3://{config.S3_BUCKET}/{key}"
    print(f"  [s3_utils] uploaded -> {uri}")
    return uri


def download_file(s3_subpath: str, local_path: str) -> bool:
    """Download s3://S3_BUCKET/S3_PATH_PREFIX/s3_subpath to local_path.
    Returns True on success, False if the object does not exist."""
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


def sync_paper_trade_files(log_dir: str, today_str: str, s3_subpath: str = "trades") -> None:
    """Push today's ticks/trades/results CSVs (if present) to S3 under
    S3_PATH_PREFIX/<s3_subpath>/."""
    candidates = [
        f"{today_str}_ticks.csv",
        f"{today_str}_paper_trades.csv",
        f"{today_str}_quiet_day_harvest_results.csv",
    ]
    for filename in candidates:
        local_path = os.path.join(log_dir, filename)
        if os.path.isfile(local_path):
            upload_file(local_path, f"{s3_subpath}/{filename}")
