"""
GR Log — gamma-ratio tracker for every NIFTY expiry day.
All data is read from and written directly to S3 (no local files).

Usage:
  python3 gr_log.py            # full rebuild from scratch
  python3 gr_log.py --update   # append only missing expiries (fast, for live use)
"""

import argparse
from datetime import date
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / ".env")

import loader
import config
import s3_utils

S3_FILE = "gr_log.csv"

COLS = [
    "expiry", "spot_09_45", "atm_strike",
    "opening_high", "opening_low", "opening_range",
    "atm_call_ltp", "atm_put_ltp", "atm_straddle",
    "gr", "regime", "data_note",
]


def _compute_gr_row(expiry: date) -> dict:
    row = {c: None for c in COLS}
    row["expiry"]    = expiry
    row["regime"]    = "DATA_ERROR"
    row["data_note"] = ""

    try:
        chain_day   = loader.chain_on_expiry_day(expiry)
        futures_day = loader.futures_for_date(expiry)
    except Exception as e:
        row["data_note"] = f"load_error: {e}"
        return row

    # Opening range from futures 09:15–09:44
    open_fut = futures_day[
        (futures_day["datetime"].dt.time >= pd.Timestamp(config.OPENING_START).time()) &
        (futures_day["datetime"].dt.time <= pd.Timestamp(config.OPENING_END).time())
    ]
    if open_fut.empty:
        row["data_note"] = "no_futures_opening_data"
        return row

    o_high  = float(open_fut["high"].max())
    o_low   = float(open_fut["low"].min())
    o_range = o_high - o_low
    row["opening_high"]  = round(o_high, 2)
    row["opening_low"]   = round(o_low, 2)
    row["opening_range"] = round(o_range, 2)

    # ATM straddle at 09:45
    entry_ts    = pd.Timestamp(expiry.strftime(f"%Y-%m-%d {config.ENTRY_TIME}"))
    chain_entry = chain_day[chain_day["DATETIME"] == entry_ts]
    if chain_entry.empty:
        row["data_note"] = "no_chain_at_09:45"
        return row

    spot    = float(chain_entry["UNDERLYING_PRICE"].iloc[0])
    strikes = chain_entry["STRIKE_PRICE"].values
    atm     = float(strikes[abs(strikes - spot).argmin()])

    row["spot_09_45"] = round(spot, 2)
    row["atm_strike"] = atm

    atm_rows = chain_entry[chain_entry["STRIKE_PRICE"] == atm]
    call_ltp = float(atm_rows["CALL_LTP"].iloc[0]) if not atm_rows.empty else 0.0
    put_ltp  = float(atm_rows["PUT_LTP"].iloc[0])  if not atm_rows.empty else 0.0
    straddle = call_ltp + put_ltp

    row["atm_call_ltp"] = round(call_ltp, 2)
    row["atm_put_ltp"]  = round(put_ltp, 2)
    row["atm_straddle"] = round(straddle, 2)

    if straddle == 0:
        row["data_note"] = "zero_straddle"
        return row

    gr = o_range / straddle
    row["gr"] = round(gr, 4)
    row["regime"] = "LONG_GAMMA" if gr > config.GR_THRESHOLD else "SHORT_GAMMA"
    return row


def _load_existing() -> pd.DataFrame:
    if s3_utils.exists(S3_FILE):
        df = s3_utils.read_csv(S3_FILE, parse_dates=["expiry"])
        df["expiry"] = pd.to_datetime(df["expiry"]).dt.date
        return df
    return pd.DataFrame(columns=COLS)


def build_full() -> pd.DataFrame:
    expiries = loader.list_expiry_dates()
    print(f"Building GR log for {len(expiries)} expiries ({expiries[0]} → {expiries[-1]})\n")

    rows = []
    for i, exp in enumerate(expiries, 1):
        row = _compute_gr_row(exp)
        rows.append(row)
        gr_str = f"{row['gr']:.4f}" if row["gr"] is not None else "n/a "
        print(f"  [{i:3d}/{len(expiries)}] {exp}  gr={gr_str:>8}  {row['regime']}")

    df = pd.DataFrame(rows, columns=COLS)
    print(f"\nSaving GR log to S3...")
    s3_utils.write_csv(df, S3_FILE)
    return df


def update() -> pd.DataFrame:
    """Append only expiries not yet in the log (for live use on each expiry morning)."""
    existing = _load_existing()
    done     = set(existing["expiry"].tolist())
    all_exp  = loader.list_expiry_dates()
    missing  = [e for e in all_exp if e not in done]

    if not missing:
        print("GR log is already up to date — nothing to add.")
        return existing

    print(f"Appending {len(missing)} new expiries to GR log...\n")
    rows = []
    for exp in missing:
        row = _compute_gr_row(exp)
        rows.append(row)
        gr_str = f"{row['gr']:.4f}" if row["gr"] is not None else "n/a "
        print(f"  {exp}  gr={gr_str:>8}  {row['regime']}")

    new_df   = pd.DataFrame(rows, columns=COLS)
    combined = pd.concat([existing, new_df], ignore_index=True)
    combined = combined.sort_values("expiry").reset_index(drop=True)
    print(f"\nSaving updated GR log to S3...")
    s3_utils.write_csv(combined, S3_FILE)
    return combined


def print_summary(df: pd.DataFrame) -> None:
    valid = df[df["gr"].notna()]
    sg    = valid[valid["regime"] == "SHORT_GAMMA"]
    lg    = valid[valid["regime"] == "LONG_GAMMA"]

    print("\n" + "=" * 55)
    print("  GR LOG SUMMARY")
    print("=" * 55)
    print(f"  Total expiries recorded : {len(df)}")
    print(f"  Valid GR computed       : {len(valid)}")
    print(f"  SHORT_GAMMA (tradeable) : {len(sg)}  ({len(sg)/len(valid)*100:.1f}%)")
    print(f"  LONG_GAMMA  (skipped)   : {len(lg)}  ({len(lg)/len(valid)*100:.1f}%)")
    print(f"  Data errors             : {len(df) - len(valid)}")
    if len(valid):
        print(f"\n  GR stats — all valid:")
        print(f"    Mean   {valid['gr'].mean():.4f}   Median {valid['gr'].median():.4f}")
        print(f"    Min    {valid['gr'].min():.4f}   Max    {valid['gr'].max():.4f}")
    if len(sg):
        print(f"\n  GR stats — SHORT_GAMMA only:")
        print(f"    Mean   {sg['gr'].mean():.4f}   Max    {sg['gr'].max():.4f}")
    if len(lg):
        print(f"\n  GR stats — LONG_GAMMA only:")
        print(f"    Mean   {lg['gr'].mean():.4f}   Min    {lg['gr'].min():.4f}")
    print("=" * 55)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--update", action="store_true",
                        help="Append only new expiries (default: full rebuild)")
    args = parser.parse_args()

    df = update() if args.update else build_full()
    print_summary(df)
