"""Upload local paper-trade CSVs to S3 under config.S3_PATH_PREFIX.

S3 has no real append; we emulate it by keeping one dated object per day
(the local CSV is itself appended to all day, then re-uploaded -- new days
land as new keys, so history under the prefix only grows).

Ported from Option_Quiet_Day_Harvest/s3_utils.py.
"""

import os

import boto3

import config


def get_s3_client():
    # Default credential chain -- picks up AWS_ACCESS_KEY_ID/SECRET_ACCESS_KEY
    # from the environment (.env, sourced by run.sh), not a named profile.
    session = boto3.Session()
    return session.client("s3", region_name=os.environ.get("AWS_REGION", "ap-south-1"))


def upload_file(local_path: str, s3_subpath: str) -> str:
    """Upload local_path to s3://S3_BUCKET/S3_PATH_PREFIX/s3_subpath."""
    key = f"{config.S3_PATH_PREFIX}/{s3_subpath}"
    get_s3_client().upload_file(local_path, config.S3_BUCKET, key)
    uri = f"s3://{config.S3_BUCKET}/{key}"
    print(f"  [s3_utils] uploaded -> {uri}")
    return uri


def sync_paper_trade_files(log_dir: str, today_str: str) -> None:
    """Push today's ticks/paper_trades/results CSVs (if present) to S3."""
    candidates = [
        f"{today_str}_ticks.csv",
        f"{today_str}_paper_trades.csv",
        f"{today_str}_rich_and_quiet_results.csv",
    ]
    for filename in candidates:
        local_path = os.path.join(log_dir, filename)
        if os.path.isfile(local_path):
            upload_file(local_path, f"paper_trades/{filename}")


def sync_daily_history(log_dir: str) -> None:
    """Push the persisted daily_history.csv to S3 (backup of RV/IV-rank/CPR state)."""
    local_path = os.path.join(log_dir, config.DAILY_HISTORY_FILE)
    if os.path.isfile(local_path):
        upload_file(local_path, f"state/{config.DAILY_HISTORY_FILE}")
