"""All S3 access for the POC backtest. No strategy logic here."""
import gzip
import io
import os
from urllib.parse import urlparse

import boto3
import pandas as pd
from botocore.config import Config as BotoConfig
from dotenv import load_dotenv

load_dotenv()

_GZIP_MAGIC = b"\x1f\x8b"
_client = None


def get_client():
    global _client
    if _client is None:
        _client = boto3.client(
            "s3",
            aws_access_key_id=os.environ.get("AWS_ACCESS_KEY_ID"),
            aws_secret_access_key=os.environ.get("AWS_SECRET_ACCESS_KEY"),
            aws_session_token=os.environ.get("AWS_SESSION_TOKEN"),
            region_name=os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION"),
            config=BotoConfig(max_pool_connections=64),
        )
    return _client


def parse_s3_uri(uri):
    p = urlparse(uri)
    if p.scheme != "s3":
        raise ValueError(f"not an s3:// uri: {uri}")
    return p.netloc, p.path.lstrip("/")


def join_key(*parts):
    return "/".join(p.strip("/") for p in parts if p)


def _decode_parquet(raw):
    # ".parquet.gz" objects are sometimes plain Parquet (magic "PAR1"), sometimes
    # really gzip-wrapped. Only unwrap when the gzip magic is actually present.
    if raw[:2] == _GZIP_MAGIC:
        with gzip.GzipFile(fileobj=io.BytesIO(raw)) as gz:
            raw = gz.read()
    return pd.read_parquet(io.BytesIO(raw))


def read_symbol_ohlcv(symbol, source_path):
    """Load one symbol's adjusted daily OHLCV from a single {sym}.parquet.gz
    file under `source_path`. Returns a DataFrame (date, open, high, low,
    close, volume) sorted by date, or None if the object does not exist.
    """
    bucket, base_key = parse_s3_uri(source_path)
    key = join_key(base_key, f"{symbol.lower()}.parquet.gz")
    try:
        obj = get_client().get_object(Bucket=bucket, Key=key)
    except get_client().exceptions.NoSuchKey:
        return None
    except Exception as exc:  # ClientError 404 also lands here in some botocore versions
        if "NoSuchKey" in str(exc) or "Not Found" in str(exc):
            return None
        raise

    df = _decode_parquet(obj["Body"].read())
    df.columns = [c.lower() for c in df.columns]
    df["date"] = pd.to_datetime(df["date"]).dt.tz_localize(None)
    df = (
        df[["date", "open", "high", "low", "close", "volume"]]
        .sort_values("date")
        .drop_duplicates("date")
        .reset_index(drop=True)
    )
    return df


def save_df_to_s3(df, s3_uri, index=False):
    bucket, key = parse_s3_uri(s3_uri)
    buf = io.StringIO()
    df.to_csv(buf, index=index)
    get_client().put_object(Bucket=bucket, Key=key, Body=buf.getvalue().encode("utf-8"))
    print(f"[s3] wrote {s3_uri} ({len(df)} rows)")


def save_bytes_to_s3(data: bytes, s3_uri: str):
    bucket, key = parse_s3_uri(s3_uri)
    get_client().put_object(Bucket=bucket, Key=key, Body=data)
    print(f"[s3] wrote {s3_uri} ({len(data)} bytes)")


def save_text_to_s3(text: str, s3_uri: str):
    save_bytes_to_s3(text.encode("utf-8"), s3_uri)
