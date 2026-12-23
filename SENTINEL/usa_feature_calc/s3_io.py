"""All S3 access for SENTINEL. No strategy/feature logic lives here --
shared by feature_calc/ and strategy/, so it takes every pipeline-specific
value (source paths, worker counts, cache settings) as a parameter rather
than importing either pipeline's config module.
"""
import gzip
import io
import logging
import os
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urlparse

import boto3
import pandas as pd
from botocore.config import Config as BotoConfig
from dotenv import load_dotenv

load_dotenv()

log = logging.getLogger("sentinel.s3_io")

_KEY_RE = re.compile(r"([^/]+)\.(\d{4})\.parquet\.gz$")

# Generous fixed default -- larger than any single pipeline's worker count
# (feature_calc's PASS_A_YEAR_FETCH_WORKERS, the largest, is 200), so the
# connection pool is never the bottleneck.
_DEFAULT_POOL_SIZE = 256

_client = None


def get_client():
    global _client
    if _client is None:
        _client = boto3.client(
            "s3",
            aws_access_key_id=os.environ.get("AWS_ACCESS_KEY_ID"),
            aws_secret_access_key=os.environ.get("AWS_SECRET_ACCESS_KEY"),
            aws_session_token=os.environ.get("AWS_SESSION_TOKEN"),
            region_name=os.environ.get("AWS_DEFAULT_REGION") or os.environ.get("AWS_REGION"),
            config=BotoConfig(max_pool_connections=_DEFAULT_POOL_SIZE),
        )
    return _client


def parse_s3_uri(uri):
    parsed = urlparse(uri)
    if parsed.scheme != "s3":
        raise ValueError(f"Not an s3:// uri: {uri}")
    return parsed.netloc, parsed.path.lstrip("/")


def join_key(*parts):
    return "/".join(p.strip("/") for p in parts if p)


def list_available_symbol_years(symbols, source_path, listing_workers):
    """Return {symbol: set(years)} for files that actually exist under
    `source_path`, discovered via paginated listing partitioned by the
    symbol's first character so it can run across `listing_workers` threads.
    """
    bucket, base_key = parse_s3_uri(source_path)
    symbols_by_char = {}
    for sym in symbols:
        symbols_by_char.setdefault(sym[0].lower(), set()).add(sym)

    log.info("Listing S3 objects for %d symbols under %s (%d worker groups)...",
              len(symbols), source_path, min(listing_workers, len(symbols_by_char)))

    found = {}

    def list_group(chars):
        client = get_client()
        local = {}
        for ch in chars:
            wanted = symbols_by_char.get(ch)
            if not wanted:
                continue
            paginator = client.get_paginator("list_objects_v2")
            for page in paginator.paginate(Bucket=bucket, Prefix=join_key(base_key, ch)):
                for obj in page.get("Contents", []):
                    m = _KEY_RE.search(obj["Key"])
                    if not m:
                        continue
                    sym, year = m.group(1), int(m.group(2))
                    if sym in wanted:
                        local.setdefault(sym, set()).add(year)
        return local

    chars = sorted(symbols_by_char.keys())
    n_workers = max(1, min(listing_workers, len(chars))) if chars else 1
    groups = [chars[i::n_workers] for i in range(n_workers)]
    with ThreadPoolExecutor(max_workers=n_workers) as pool:
        futures = [pool.submit(list_group, g) for g in groups if g]
        for i, fut in enumerate(as_completed(futures), start=1):
            for sym, years in fut.result().items():
                found.setdefault(sym, set()).update(years)
            log.info("Listing: %d/%d worker groups done", i, len(futures))

    n_missing = len(symbols) - len(found)
    log.info("Listing done: %d/%d symbols have at least one year of data (%d missing)",
              len(found), len(symbols), n_missing)
    return found


_GZIP_MAGIC = b"\x1f\x8b"


def _read_year_object(bucket, key):
    client = get_client()
    obj = client.get_object(Bucket=bucket, Key=key)
    raw = obj["Body"].read()
    # Despite the ".parquet.gz" naming, these objects are often plain Parquet
    # (magic bytes "PAR1") with no outer gzip layer -- Parquet's own internal
    # column compression is a separate thing. Only unwrap gzip if it's really
    # there.
    if raw[:2] == _GZIP_MAGIC:
        with gzip.GzipFile(fileobj=io.BytesIO(raw)) as gz:
            raw = gz.read()
    return pd.read_parquet(io.BytesIO(raw))


def load_symbol_history(symbol, years, fetch_pool, source_path, use_local_cache=False, cache_dir=None):
    """Fetch every {symbol}.{year}.parquet.gz for `years` under `source_path`,
    concatenated and sorted by date. Uses the local OHLC cache when enabled;
    the cache holds raw *input* data only, never a deliverable.
    """
    cache_path = None
    if use_local_cache:
        os.makedirs(cache_dir, exist_ok=True)
        cache_path = os.path.join(cache_dir, f"{symbol}.parquet")
        if os.path.exists(cache_path):
            return pd.read_parquet(cache_path)

    bucket, base_key = parse_s3_uri(source_path)
    keys = [(year, join_key(base_key, f"{symbol}.{year}.parquet.gz")) for year in sorted(years)]

    futures = {fetch_pool.submit(_read_year_object, bucket, key): year for year, key in keys}
    parts = []
    for fut in as_completed(futures):
        try:
            parts.append(fut.result())
        except Exception as exc:
            log.warning("Failed to fetch %s year %s: %s", symbol, futures[fut], exc)
    if not parts:
        return None

    df = pd.concat(parts, ignore_index=True)
    del parts
    df["date"] = pd.to_datetime(df["date"])
    df = df.sort_values("date").drop_duplicates("date").reset_index(drop=True)

    if cache_path:
        df.to_parquet(cache_path, index=False)
    return df


def save_df_to_s3(df, s3_uri, index=False):
    bucket, key = parse_s3_uri(s3_uri)
    buf = io.StringIO()
    df.to_csv(buf, index=index)
    get_client().put_object(Bucket=bucket, Key=key, Body=buf.getvalue().encode("utf-8"))
    log.info("Saved %s (%d rows)", s3_uri, len(df))


def read_df_from_s3(s3_uri, **kwargs):
    bucket, key = parse_s3_uri(s3_uri)
    obj = get_client().get_object(Bucket=bucket, Key=key)
    return pd.read_csv(io.BytesIO(obj["Body"].read()), **kwargs)


def exists_on_s3(s3_uri):
    bucket, key = parse_s3_uri(s3_uri)
    try:
        get_client().head_object(Bucket=bucket, Key=key)
        return True
    except Exception:
        return False


def save_bytes_to_s3(data: bytes, s3_uri: str):
    bucket, key = parse_s3_uri(s3_uri)
    get_client().put_object(Bucket=bucket, Key=key, Body=data)
    log.info("Saved %s (%d bytes)", s3_uri, len(data))


def save_parquet_to_s3(df, s3_uri, index=False):
    bucket, key = parse_s3_uri(s3_uri)
    buf = io.BytesIO()
    df.to_parquet(buf, index=index)
    get_client().put_object(Bucket=bucket, Key=key, Body=buf.getvalue())
    log.info("Saved %s (%d rows)", s3_uri, len(df))


def read_parquet_from_s3(s3_uri, **kwargs):
    bucket, key = parse_s3_uri(s3_uri)
    obj = get_client().get_object(Bucket=bucket, Key=key)
    return pd.read_parquet(io.BytesIO(obj["Body"].read()), **kwargs)
