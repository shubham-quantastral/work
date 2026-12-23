"""Check which symbols.csv symbols have no 5-min OHLCV data in S3, and upload the
list to S3 so they can be backfilled.

Usage: python3 find_missing_symbols.py
"""
import os
import sys
import tempfile

import pandas as pd

import config
from main import upload_to_s3
from src import data_loader


def main():
    symbols_df = pd.read_csv(os.path.join(os.path.dirname(__file__), "symbols.csv"))
    print(f"Checking {len(symbols_df)} symbols against {config.S3_SOURCE_FILE_PATH} ...")

    missing_rows = []
    for _, row in symbols_df.iterrows():
        symbol = row["symbol"]
        if data_loader._list_year_keys(symbol):
            continue
        missing_rows.append(row)
        print(f"  missing: {symbol}")

    if not missing_rows:
        print("No missing symbols.")
        return

    missing_df = pd.DataFrame(missing_rows, columns=symbols_df.columns)
    print(f"{len(missing_df)} missing symbols.")

    with tempfile.TemporaryDirectory() as tmp_dir:
        path = os.path.join(tmp_dir, "missing_symbols.csv")
        missing_df.to_csv(path, index=False)
        upload_to_s3(path, config.S3_FEATURE_PATH)


if __name__ == "__main__":
    sys.exit(main())
