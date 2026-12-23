import os
import warnings

import pandas as pd
from dotenv import load_dotenv

import config
from features import calculate_features
from s3_utils import (
    export_to_s3_csv,
    get_latest_s3_file,
    get_s3_client,
    read_csv_from_s3,
)

warnings.filterwarnings("ignore")


# ── Symbol loading ────────────────────────────────────────────────────

def load_index_list_local() -> list[str]:
    """Read index symbols from the local index_list.csv file."""
    csv_path = os.path.join(os.path.dirname(__file__), config.SYMBOL_REFERANCE_FILE)
    df = pd.read_csv(csv_path)
    symbols = df["symbol"].dropna().str.strip()
    symbols = symbols[symbols != ""].unique().tolist()
    print(f"Loaded {len(symbols)} index symbols from {config.SYMBOL_REFERANCE_FILE}")
    return symbols


# ── Data loading ──────────────────────────────────────────────────────

def load_source_data():
    print("Loading source parquet files from S3 ...")
    df_index = pd.read_parquet(config.S3_SOURCE_FILE_PATH, engine="pyarrow")
    print("Source data loaded.")
    return df_index


# ── Per-symbol processing ─────────────────────────────────────────────

def process_and_save(s3_client, df_index, symbols, s3_prefix):
    df = df_index.copy()

    # Normalise columns (uppercase -> lowercase)
    df.columns = df.columns.str.lower()
    df = df[df["symbol"].isin(symbols)]

    df["date"] = pd.to_datetime(df["date"])
    df["date"] = pd.to_datetime(df["date"].dt.strftime("%Y-%m-%d"))

    unique_symbols = df["symbol"].unique()
    total = len(unique_symbols)
    print(f"\nProcessing {total} symbols ...")

    for idx, symbol in enumerate(unique_symbols, 1):
        print(f"  [{idx}/{total}] {symbol}")
        symbol_df = df[df["symbol"] == symbol].copy()
        result = calculate_features(symbol_df)
        key = f"{s3_prefix}{symbol}.csv"
        export_to_s3_csv(s3_client, config.S3_BUCKET, result, key)

    print(f"Done -- {total} files saved.\n")


# ── EQ: load constituent mapping & equity data ──────────────────────

def load_constituent_mapping(s3_client):
    """Download the latest constituent file and return the DataFrame."""
    key = get_latest_s3_file(s3_client, config.S3_BUCKET, config.S3_PREFIX_CONSTITUENT)
    if key is None:
        raise FileNotFoundError(
            f"No constituent file found under s3://{config.S3_BUCKET}/{config.S3_PREFIX_CONSTITUENT}"
        )
    df = read_csv_from_s3(s3_client, config.S3_BUCKET, key)
    print(f"Loaded constituent mapping from s3://{config.S3_BUCKET}/{key}  ({len(df)} rows)")
    return df


def load_eq_data():
    """Load equity OHLCV data from S3."""
    print("Loading EQ source parquet from S3 ...")
    df = pd.read_parquet(config.S3_EQ_PATH, engine="pyarrow")
    print(f"EQ source data loaded -- {len(df)} rows.")
    print(f"EQ columns: {list(df.columns)}")
    return df


def process_eq(s3_client):
    """Download EQ data + constituent map, filter, calculate features, upload."""
    # 1. Load constituent mapping
    df_constituent = load_constituent_mapping(s3_client)

    # 2. Get ETF symbols we are tracking
    etf_symbols = load_index_list_local()

    # 3. Filter constituents belonging to our ETFs
    eq_in_etf = df_constituent[
        df_constituent[config.CONSTITUENT_SYMBOL_COL_ETF].isin(etf_symbols)
    ]
    eq_symbols = eq_in_etf[config.CONSTITUENT_SYMBOL_COL_EQ].dropna().str.strip()
    eq_symbols = eq_symbols[eq_symbols != ""].unique().tolist()
    print(f"Found {len(eq_symbols)} unique EQ symbols across {len(etf_symbols)} ETFs")

    # 4. Load equity OHLCV and normalise columns
    df_eq = load_eq_data()
    df_eq = df_eq.rename(columns={"DATE_YYMMDD": "date", "SYMBOL": "symbol"})

    # 5. Process & save
    process_and_save(s3_client, df_eq, eq_symbols, config.S3_DESTINATION_FILE_PATH_EQ)


# ── Entry point ───────────────────────────────────────────────────────

def main():
    load_dotenv()
    s3_client = get_s3_client()

    # 1. Load raw data
    df_index = load_source_data()

    # 2. Load index symbols from local index_list.csv
    index_symbols = load_index_list_local()

    # 3. Rename columns based on FILE_TYPE
    if config.FILE_TYPE == "ETF":
        df_index = df_index.rename(columns={"underlying": "symbol"})
    elif config.FILE_TYPE == "INDEX":
        df_index.columns = df_index.columns.str.lower()
        df_index = df_index.rename(columns={"date_yymmdd": "date"})

    # 4. Process ETF/INDEX data -> save to destination folder
    process_and_save(
        s3_client, df_index, index_symbols,
        config.S3_DESTINATION_FILE_PATH,
    )

    # 5. Process EQ data (constituents of ETFs) -> save to eq folder
    process_eq(s3_client)


if __name__ == "__main__":
    main()
