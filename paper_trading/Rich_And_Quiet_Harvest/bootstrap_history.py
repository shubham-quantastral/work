"""
One-time (or catch-up) backfill of config.LOG_DIR/config.DAILY_HISTORY_FILE.

The live strategy needs ~120 trading days of daily ATM IV (for the IV-rank
gate), ~50 for the trend MA, ~20 for RV_20, and at least one prior week for
CPR -- none of which a fresh paper-trading process can observe on its own.
This script backfills all of that from the SAME historical S3 sources the
Rich_and_Quiet backtest used, so the live gate is meaningful from day one
instead of silently standing aside for months while it accumulates live data:

  - config.S3_FUTURES : 1-min continuous NIFTY futures, resampled to daily
    OHLC (open/high/low/close) -- feeds RV, the 50-DMA trend filter, and CPR.
  - config.S3_CHAINS   : weekly options-chain snapshots (Chain_YYYYMMDD.parquet,
    columns include STRIKE_PRICE/CALL_IV/PUT_IV) -- feeds the daily ATM IV
    history used by the IV-rank gate.

Run once before starting strategy_rich_and_quiet.py for the first time:
    python bootstrap_history.py

Safe to re-run later to catch up after downtime -- if daily_history.csv
already exists, only dates after its last row are re-fetched and appended
(existing rows are left untouched).
"""

from __future__ import annotations

import io
import sys
from datetime import datetime, timedelta

import boto3
import pandas as pd

import config
import history_store
import vol_features as vf

FUTURES_COLS = ["datetime", "open", "high", "low", "close"]
CHAIN_COLS = ["DATETIME", "UNDERLYING_PRICE", "STRIKE_PRICE", "CALL_IV", "CALL_LTP", "PUT_IV", "PUT_LTP"]


def _s3():
    # Default credential chain -- picks up AWS_ACCESS_KEY_ID/SECRET_ACCESS_KEY
    # from the environment (.env, sourced by run.sh), not a named profile.
    return boto3.Session().client("s3")


def _read_parquet(key: str, columns: list | None = None) -> pd.DataFrame:
    obj = _s3().get_object(Bucket=config.S3_BUCKET, Key=key)
    return pd.read_parquet(io.BytesIO(obj["Body"].read()), columns=columns)


# -- Futures -> daily OHLC -----------------------------------------------------

def load_daily_futures(start_year: int, end_year: int) -> pd.DataFrame:
    frames = []
    for year in range(start_year, end_year + 1):
        key = f"{config.S3_FUTURES}/continuous_futures_{year}.parquet.gz"
        try:
            frames.append(_read_parquet(key, columns=FUTURES_COLS))
            print(f"  loaded {key}")
        except Exception as e:
            print(f"  [WARN] futures {year} not loaded ({key}): {e}")
    if not frames:
        raise RuntimeError("No futures data loaded from S3 -- check S3_FUTURES in config.py and AWS credentials in .env")

    raw = pd.concat(frames, ignore_index=True)
    raw["datetime"] = pd.to_datetime(raw["datetime"])
    raw = raw.set_index("datetime").sort_index()

    daily = raw[["open", "high", "low", "close"]].resample("B").agg(
        open=("open", "first"), high=("high", "max"), low=("low", "min"), close=("close", "last"),
    ).dropna()
    daily.index = pd.to_datetime(daily.index).normalize()
    return daily


# -- Options chain -> daily ATM IV --------------------------------------------

def list_chain_expiries() -> list:
    s3 = _s3()
    paginator = s3.get_paginator("list_objects_v2")
    expiries = []
    for page in paginator.paginate(Bucket=config.S3_BUCKET, Prefix=config.S3_CHAINS + "/"):
        for obj in page.get("Contents", []):
            fname = obj["Key"].split("/")[-1]
            if fname.startswith("Chain_") and fname.endswith(".parquet"):
                try:
                    expiries.append(datetime.strptime(fname[6:14], "%Y%m%d"))
                except ValueError:
                    pass
    return sorted(expiries)


def _eod_snapshot(chain_df: pd.DataFrame, query_date) -> pd.DataFrame:
    qdate = pd.Timestamp(query_date).date()
    day = chain_df[chain_df["DATETIME"].dt.date == qdate]
    if day.empty:
        return pd.DataFrame()
    target = pd.Timestamp(qdate) + pd.Timedelta(hours=15, minutes=25)
    closest_t = min(day["DATETIME"].unique(), key=lambda t: abs(t - target))
    return day[day["DATETIME"] == closest_t]


def build_atm_iv_history(expiries: list, lookback_start: pd.Timestamp, existing: pd.Series) -> dict:
    """Returns {pd.Timestamp date: atm_iv} for dates >= lookback_start not already in `existing`."""
    iv_map: dict = {}
    relevant = [e for e in expiries if pd.Timestamp(e) >= lookback_start]
    total = len(relevant)

    for i, exp in enumerate(relevant, 1):
        fname = f"Chain_{exp.strftime('%Y%m%d')}.parquet"
        print(f"  IV history [{i}/{total}] {fname}", end="\r")
        try:
            key = f"{config.S3_CHAINS}/{fname}"
            chain = _read_parquet(key, columns=CHAIN_COLS)
        except Exception as e:
            print(f"\n  [WARN] chain load failed: {fname}: {e}")
            continue
        chain["DATETIME"] = pd.to_datetime(chain["DATETIME"])

        for dt in chain["DATETIME"].dt.date.unique():
            ts = pd.Timestamp(dt)
            if ts in iv_map or ts in existing.index:
                continue
            dte = (exp.date() - dt).days
            if not (config.DTE_MIN <= dte <= config.DTE_MAX + 3):
                continue  # only use near-term (2-8 DTE) chains for the daily IV point
            snap = _eod_snapshot(chain, ts)
            if snap.empty:
                continue
            spot = float(snap["UNDERLYING_PRICE"].iloc[0])
            iv = vf.atm_iv_from_chain_snapshot(snap, spot)
            if iv is not None:
                iv_map[ts] = iv
        del chain

    print()
    return iv_map


# -- Orchestration --------------------------------------------------------------

def main():
    if history_store.history_exists():
        existing = history_store.load_daily_history()
        start = existing.index.max() + pd.Timedelta(days=1)
        print(f"[bootstrap] existing daily_history.csv found -- catching up from {start.date()}")
    else:
        existing = pd.DataFrame(columns=["open", "high", "low", "close", "atm_iv"])
        existing.index.name = "date"
        start = pd.Timestamp.today().normalize() - timedelta(days=config.BOOTSTRAP_LOOKBACK_DAYS)
        print(f"[bootstrap] no existing history -- backfilling {config.BOOTSTRAP_LOOKBACK_DAYS} calendar days from {start.date()}")

    if len(sys.argv) > 1:
        start = pd.Timestamp(sys.argv[1])
        print(f"[bootstrap] overriding start date from CLI arg: {start.date()}")

    today = pd.Timestamp.today().normalize()
    if start >= today:
        print("[bootstrap] history already up to date, nothing to do.")
        return

    print(f"\n[1/3] Loading daily futures OHLC from S3 ({config.S3_FUTURES})")
    daily = load_daily_futures(start.year, today.year)
    daily = daily.loc[daily.index >= start]
    print(f"  {len(daily)} daily bars ({daily.index[0].date() if len(daily) else '-'} -> {daily.index[-1].date() if len(daily) else '-'})")

    print(f"\n[2/3] Listing options chain files from S3 ({config.S3_CHAINS})")
    expiries = list_chain_expiries()
    print(f"  {len(expiries)} chain files found on S3")

    print("\n[3/3] Building daily ATM IV history from chain snapshots")
    iv_map = build_atm_iv_history(expiries, start, existing["atm_iv"] if "atm_iv" in existing else pd.Series(dtype=float))
    iv_series = pd.Series(iv_map).sort_index()
    print(f"  {len(iv_series)} new ATM IV points")

    new_rows = daily.copy()
    new_rows["atm_iv"] = iv_series.reindex(new_rows.index)
    combined = pd.concat([existing, new_rows]).sort_index()
    combined = combined[~combined.index.duplicated(keep="last")]

    history_store.save_daily_history(combined)
    missing_iv = int(combined["atm_iv"].isna().sum())
    print(
        f"\n[bootstrap] wrote {len(combined)} total daily bars to "
        f"{config.LOG_DIR}/{config.DAILY_HISTORY_FILE} ({missing_iv} bars missing atm_iv -- "
        "OK for dates the near-term chain didn't cover; RV/CPR are unaffected, "
        "only IV-rank's lookback tail shrinks slightly)"
    )


if __name__ == "__main__":
    main()
