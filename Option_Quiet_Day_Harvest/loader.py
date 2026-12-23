"""Load NIFTY futures and options chain data from S3, with local disk cache."""

import os
import re
from datetime import date
from functools import lru_cache
from pathlib import Path

import s3fs
import pandas as pd

import config

# Disk cache — survives across runs. On EC2 use /tmp; locally uses project dir.
CACHE_DIR = Path(os.environ.get("CACHE_DIR", Path(__file__).parent / ".cache"))
CACHE_DIR.mkdir(parents=True, exist_ok=True)
(CACHE_DIR / "chains").mkdir(exist_ok=True)

_fs = None


def _get_fs() -> s3fs.S3FileSystem:
    global _fs
    if _fs is None:
        key    = os.environ.get("AWS_ACCESS_KEY_ID")
        secret = os.environ.get("AWS_SECRET_ACCESS_KEY")
        _fs = s3fs.S3FileSystem(
            key=key, secret=secret,
            client_kwargs={"region_name": os.environ.get("AWS_REGION", "ap-south-1")},
        )
    return _fs


# ── Futures ───────────────────────────────────────────────────────────────────

@lru_cache(maxsize=5)  # in-process memory cache (avoids repeated disk reads per run)
def load_futures_year(year: int) -> pd.DataFrame:
    local = CACHE_DIR / f"futures_{year}.parquet"

    if not local.exists():
        print(f"  [cache] downloading futures {year} from S3...")
        s3_path = f"{config.S3_FUTURES}/continuous_futures_{year}.parquet.gz"
        with _get_fs().open(s3_path) as f:
            df = pd.read_parquet(f, columns=["datetime", "open", "high", "low", "close"])
        df["datetime"] = pd.to_datetime(df["datetime"])
        df = df.sort_values("datetime").reset_index(drop=True)
        df.to_parquet(local, index=False)
    else:
        df = pd.read_parquet(local)

    return df


def futures_for_date(dt: date) -> pd.DataFrame:
    df = load_futures_year(dt.year)
    return df[df["datetime"].dt.date == dt].copy()


# ── Chain ─────────────────────────────────────────────────────────────────────

def load_chain(expiry: date) -> pd.DataFrame:
    fname = expiry.strftime("Chain_%Y%m%d.parquet")
    local = CACHE_DIR / "chains" / fname

    if not local.exists():
        s3_path = f"{config.S3_CHAINS}/{fname}"
        with _get_fs().open(s3_path) as f:
            df = pd.read_parquet(f, columns=[
                "DATETIME", "UNDERLYING_PRICE", "STRIKE_PRICE", "CALL_LTP", "PUT_LTP"
            ])
        df["DATETIME"] = pd.to_datetime(df["DATETIME"])
        df = df.sort_values(["DATETIME", "STRIKE_PRICE"]).reset_index(drop=True)
        df.to_parquet(local, index=False)
    else:
        df = pd.read_parquet(local)

    return df


def chain_on_expiry_day(expiry: date) -> pd.DataFrame:
    df = load_chain(expiry)
    return df[df["DATETIME"].dt.date == expiry].copy()


# ── Index ─────────────────────────────────────────────────────────────────────

def list_expiry_dates() -> list[date]:
    """Return sorted list of available expiry dates from chain file names."""
    files = _get_fs().ls(config.S3_CHAINS)
    dates = []
    for f in files:
        m = re.search(r"Chain_(\d{8})\.parquet$", f)
        if m:
            dates.append(date(int(m.group(1)[:4]),
                              int(m.group(1)[4:6]),
                              int(m.group(1)[6:8])))
    return sorted(dates)
