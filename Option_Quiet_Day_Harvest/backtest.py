"""Backtest runner for Strategy A — saves trade log directly to S3."""

from pathlib import Path
from datetime import date

import pandas as pd
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / ".env")

import loader
import s3_utils
from strategy_a import run_strategy_a

S3_FILE = "strategy_a_trades.csv"


def run_backtest(start: date | None = None, end: date | None = None) -> pd.DataFrame:
    expiries = loader.list_expiry_dates()
    if start:
        expiries = [e for e in expiries if e >= start]
    if end:
        expiries = [e for e in expiries if e <= end]

    print(f"Running Strategy A on {len(expiries)} expiry dates "
          f"({expiries[0]} → {expiries[-1]})\n")

    records = []
    for i, expiry in enumerate(expiries, 1):
        try:
            chain_day   = loader.chain_on_expiry_day(expiry)
            futures_day = loader.futures_for_date(expiry)
            result      = run_strategy_a(expiry, chain_day, futures_day)
        except Exception as e:
            print(f"  [{i:3d}/{len(expiries)}] {expiry} ERROR: {e}")
            continue

        if result.traded:
            tag = (f"gr={result.gr:.3f}  credit={result.credit_pts:.1f}pts  "
                   f"pnl={result.pnl_pts:+.1f}pts  Rs{result.pnl_rs:+,.0f}")
        else:
            tag = f"gr={result.gr:.3f}  SKIP({result.reason_skip})"

        print(f"  [{i:3d}/{len(expiries)}] {expiry}  {tag}")
        records.append(vars(result))

    return pd.DataFrame(records)


if __name__ == "__main__":
    df = run_backtest()
    print(f"\nSaving trade log to S3...")
    s3_utils.write_csv(df, S3_FILE)
    print(f"Trades: {df['traded'].sum()} / {len(df)} expiries")
