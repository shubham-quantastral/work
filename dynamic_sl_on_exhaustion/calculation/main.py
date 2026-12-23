import os
import warnings

import pandas as pd
from dotenv import load_dotenv, find_dotenv

import config
from features import calculate_features, calculate_rolling_correlation
from s3_utils import (
    export_to_s3_csv,
    get_s3_client,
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


def load_backup_data(symbols: list[str]):
    print(f"Fetching {len(symbols)} symbol(s) from backup source ...")
    df_backup = pd.read_parquet(
        config.S3_SOURCE_BACK_UP_FILE_PATH,
        engine="pyarrow",
        filters=[("underlying", "in", symbols), ("exchange", "==", "BSE")],
    )
    df_backup.columns = df_backup.columns.str.lower()
    df_backup = df_backup.rename(columns={"underlying": "symbol"})
    print("Backup fetch complete.")
    return df_backup


# ── Per-symbol processing ─────────────────────────────────────────────

def process_and_save(s3_client, df_index, symbols, s3_prefix, corr_df):
    df = df_index.copy()

    # Normalise index columns (uppercase → lowercase)
    df.columns = df.columns.str.lower()
    df = df[df["symbol"].isin(symbols)]

    df["date"] = pd.to_datetime(df["date"])
    df["date"] = pd.to_datetime(df["date"].dt.strftime("%Y-%m-%d"))

    # Prepare avg_correlation lookup by date
    corr_lookup = corr_df[["date", "avg_correlation"]].copy()
    corr_lookup["date"] = pd.to_datetime(corr_lookup["date"])

    unique_symbols = df["symbol"].unique()
    total = len(unique_symbols)
    print(f"\nProcessing {total} INDEX symbols ...")

    for idx, symbol in enumerate(unique_symbols, 1):
        print(f"  [{idx}/{total}] {symbol}")
        symbol_df = df[df["symbol"] == symbol].copy()
        result = calculate_features(symbol_df)

        # Merge avg_correlation and compute final_allocation
        result = result.merge(corr_lookup, on="date", how="left")
        result["final_allocation"] = (
            result["combined_volatility"] / (result["avg_correlation"] + 0.2)
        )

        key = f"{s3_prefix}{symbol}.csv"
        export_to_s3_csv(s3_client, config.S3_BUCKET, result, key)

    print(f"Done — {total} INDEX files saved.\n")


# ── Entry point ───────────────────────────────────────────────────────

def main():
    load_dotenv(find_dotenv())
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

    # 3b. Fallback: load missing symbols from backup source
    df_index.columns = df_index.columns.str.lower()
    primary_symbols = set(df_index["symbol"].unique())
    missing = [s for s in index_symbols if s not in primary_symbols]
    if missing:
        print(f"\n{len(missing)} symbol(s) not in primary source, fetching from backup: {missing}")
        df_backup = load_backup_data(missing)
        if not df_backup.empty:
            found = df_backup["symbol"].unique().tolist()
            still_missing = [s for s in missing if s not in found]
            df_index = pd.concat([df_index, df_backup], ignore_index=True)
            print(f"Added {len(found)} symbol(s) from backup: {found}")
            if still_missing:
                print(f"Warning: symbol(s) not found in backup either: {still_missing}")
        else:
            print(f"Warning: none of the missing symbols found in backup: {missing}")

    # 4. Rolling 60-day correlation, avg correlation & eigenvalue estimate
    print("\nCalculating rolling 60-day correlation & eigenvalue estimate ...")
    df_filtered = df_index.copy()
    df_filtered.columns = df_filtered.columns.str.lower()
    df_filtered = df_filtered[df_filtered["symbol"].isin(index_symbols)]
    df_filtered["date"] = pd.to_datetime(df_filtered["date"])
    df_filtered["date"] = pd.to_datetime(df_filtered["date"].dt.strftime("%Y-%m-%d"))

    corr_df, pairwise_df = calculate_rolling_correlation(df_filtered, window=60)
    corr_key = f"{config.S3_AUX_FILE_PATH}rolling_correlation_eigenvalue.csv"
    export_to_s3_csv(s3_client, config.S3_BUCKET, corr_df, corr_key)

    pair_key = f"{config.S3_AUX_FILE_PATH}pairwise_correlation.csv"
    export_to_s3_csv(s3_client, config.S3_BUCKET, pairwise_df, pair_key)
    print("Correlation & eigenvalue files saved.")

    # 5. Process per-symbol data → save to destination folder
    process_and_save(
        s3_client, df_index, index_symbols,
        config.S3_DESTINATION_FILE_PATH,
        corr_df,
    )


if __name__ == "__main__":
    main()
