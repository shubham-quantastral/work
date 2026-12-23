"""Direct S3 read/write helpers — no local files."""

import io
import os

import boto3
import s3fs
import pandas as pd
import matplotlib.pyplot as plt

import config

BUCKET  = "your-s3-bucket"
PREFIX  = config.S3_PATH_PREFIX   # userwise/strategy/shubham/Option_Quiet_Day_Harvest/result


def _fs() -> s3fs.S3FileSystem:
    return s3fs.S3FileSystem(
        key=os.environ["AWS_ACCESS_KEY_ID"],
        secret=os.environ["AWS_SECRET_ACCESS_KEY"],
        client_kwargs={"region_name": os.environ.get("AWS_REGION", "ap-south-1")},
    )


def _client():
    return boto3.client(
        "s3",
        aws_access_key_id=os.environ["AWS_ACCESS_KEY_ID"],
        aws_secret_access_key=os.environ["AWS_SECRET_ACCESS_KEY"],
        region_name=os.environ.get("AWS_REGION", "ap-south-1"),
    )


def _key(suffix: str) -> str:
    return f"{PREFIX}/{suffix}"


def _uri(suffix: str) -> str:
    return f"s3://{BUCKET}/{_key(suffix)}"


# ── CSV ───────────────────────────────────────────────────────────────────────

def write_csv(df: pd.DataFrame, filename: str) -> str:
    """Write DataFrame as CSV directly to S3. Returns s3:// URI."""
    uri = _uri(filename)
    df.to_csv(
        uri,
        index=False,
        storage_options={
            "key":    os.environ["AWS_ACCESS_KEY_ID"],
            "secret": os.environ["AWS_SECRET_ACCESS_KEY"],
            "client_kwargs": {"region_name": os.environ.get("AWS_REGION", "ap-south-1")},
        },
    )
    print(f"  ↑ s3 → {uri}")
    return uri


def read_csv(filename: str, **kwargs) -> pd.DataFrame:
    """Read CSV directly from S3."""
    uri = _uri(filename)
    return pd.read_csv(
        uri,
        storage_options={
            "key":    os.environ["AWS_ACCESS_KEY_ID"],
            "secret": os.environ["AWS_SECRET_ACCESS_KEY"],
            "client_kwargs": {"region_name": os.environ.get("AWS_REGION", "ap-south-1")},
        },
        **kwargs,
    )


def exists(filename: str) -> bool:
    """Check if a file exists on S3."""
    try:
        _client().head_object(Bucket=BUCKET, Key=_key(filename))
        return True
    except Exception:
        return False


# ── Charts ────────────────────────────────────────────────────────────────────

def save_fig(fig: plt.Figure, filename: str) -> str:
    """Save matplotlib figure directly to S3 via in-memory buffer. Returns s3:// URI."""
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=150, bbox_inches="tight",
                facecolor=fig.get_facecolor())
    buf.seek(0)
    _client().put_object(
        Bucket=BUCKET,
        Key=_key(filename),
        Body=buf,
        ContentType="image/png",
    )
    uri = _uri(filename)
    print(f"  ↑ s3 → {uri}")
    plt.close(fig)
    return uri
