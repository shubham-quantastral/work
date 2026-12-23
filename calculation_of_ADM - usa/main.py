import warnings

import pandas as pd
from dotenv import load_dotenv

import config
from features import calculate_features
from s3_utils import (
    export_to_s3_csv,
    get_s3_client,
    load_all_etf_files,
)

warnings.filterwarnings("ignore")


def load_etf_symbols():
    """Load unique symbols from us_etf_list.csv where leverage == '1x'."""
    df = pd.read_csv(config.ETF_LIST_PATH)
    filtered = df[df["leverage"] == config.ETF_LEVERAGE_FILTER]
    symbols = filtered["all_symbols"].dropna().unique().tolist()
    print(f"Loaded {len(symbols)} symbols with leverage={config.ETF_LEVERAGE_FILTER}")
    return symbols



def main():
    load_dotenv()
    s3_client = get_s3_client()

    # 1. Get filtered symbol list (leverage = 1x)
    etf_symbols = load_etf_symbols()

    # 2. Load all ETF files from the S3 folder
    print("Loading ETF files from S3 folder ...")
    df = load_all_etf_files(s3_client, config.S3_BUCKET, config.S3_ETF_FOLDER)

    # Normalise columns
    df.columns = df.columns.str.lower().str.strip()
   
    df["date"] = pd.to_datetime(df["date"], format="%Y%m%d").dt.strftime("%Y-%m-%d")

    df = df[df["symbol"].isin(etf_symbols)]
    unique_symbols = df["symbol"].unique()
    total = len(unique_symbols)
    print(f"\nProcessing {total} ETF symbols (windows: {config.FIXED_WINDOWS}) ...")

    for idx, symbol in enumerate(unique_symbols, 1):
        print(f"  [{idx}/{total}] {symbol}")
        symbol_df = df[df["symbol"] == symbol].copy()
        result = calculate_features(symbol_df)
        key = f"{config.S3_PREFIX_ETF_SAVE}{symbol}.csv"
        export_to_s3_csv(s3_client, config.S3_BUCKET, result, key)

    print(f"\nDone — {total} ETF files saved.")


if __name__ == "__main__":
    main()
