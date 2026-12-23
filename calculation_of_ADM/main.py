import warnings

import pandas as pd
from dotenv import load_dotenv

import config
from features import calculate_features, extract_benchmark_features
from s3_utils import (
    export_to_s3_csv,
    get_s3_client,
    load_symbols_from_s3,
)

warnings.filterwarnings("ignore")


# ── Data loading ──────────────────────────────────────────────────────

def load_source_data():
    print("Loading source parquet files from S3 ...")
    df_comm = pd.read_parquet(config.S3_COMM_PATH)
    df_etf = pd.read_parquet(config.S3_ETF_PATH, engine="pyarrow")
    df_index = pd.read_parquet(config.S3_INDEX_PATH, engine="pyarrow")
    df_eq = pd.read_parquet(config.S3_EQ_PATH, engine="pyarrow")
    print("Source data loaded.")
    return df_comm, df_etf, df_index, df_eq


# ── Benchmarks ────────────────────────────────────────────────────────

def prepare_benchmarks(df_index, df_comm):
    # Nifty GS Composite (used as nifty_df arg in calculate_features)
    nifty_gs = df_index[df_index["SYMBOL"] == config.NIFTY_GS_COMPOSITE_SYMBOL].copy()
    nifty_gs = nifty_gs.rename(columns={"DATE_YYMMDD": "date", "CLOSE": "nifty_close"})
    nifty_gs["date"] = pd.to_datetime(nifty_gs["date"])
    nifty_gs = nifty_gs[["date", "nifty_close"]]

    # Nifty 200
    nifty_200 = df_index[df_index["SYMBOL"] == config.NIFTY_200_SYMBOL].copy()
    nifty_200 = nifty_200.rename(
        columns={"DATE_YYMMDD": "date", "OPEN": "open", "HIGH": "high",
                 "LOW": "low", "CLOSE": "close", "SYMBOL": "symbol"}
    )
    nifty_200["date"] = pd.to_datetime(nifty_200["date"])

    # Gold & Silver
    df_comm = df_comm.rename(columns={"date_yymmdd": "date"})
    df_gold = df_comm[df_comm["symbol"] == config.GOLD_SYMBOL].copy()
    df_silver = df_comm[df_comm["symbol"] == config.SILVER_SYMBOL].copy()
    df_gold["date"] = pd.to_datetime(df_gold["date"])
    df_silver["date"] = pd.to_datetime(df_silver["date"])

    # Calculate features for each benchmark
    print("Calculating benchmark features ...")
    gold_feat = extract_benchmark_features(
        calculate_features(df_gold, nifty_gs), "gold"
    )
    silver_feat = extract_benchmark_features(
        calculate_features(df_silver, nifty_gs), "silver"
    )
    nifty_200_feat = extract_benchmark_features(
        calculate_features(nifty_200, nifty_gs), "nifty_200"
    )

    return {
        "nifty_gs_composite": nifty_gs,
        "gold": gold_feat,
        "silver": silver_feat,
        "nifty_200": nifty_200_feat,
    }


def save_benchmark_aux_files(s3_client, benchmarks):
    print("Saving benchmark aux files to S3 ...")
    for name in ("gold", "silver", "nifty_200"):
        key = f"{config.S3_PREFIX_AUX_SAVE}{name}_with_feature.csv"
        export_to_s3_csv(s3_client, config.S3_BUCKET, benchmarks[name], key)


# ── Per-symbol processing ─────────────────────────────────────────────

def process_and_save(s3_client, raw_df, symbols, nifty_gs_df, s3_prefix, data_type):
    df = raw_df.copy()

    # Normalise columns based on data type
    if data_type == "etf":
        df = df[df["underlying"].isin(symbols)]
        df = df.rename(columns={"underlying": "symbol"})
    elif data_type == "eq":
        df.columns = df.columns.str.lower()
        df = df.rename(columns={"date_yymmdd": "date"})
        df = df[df["symbol"].isin(symbols)]

    df["date"] = pd.to_datetime(df["date"])
    df["date"] = pd.to_datetime(df["date"].dt.strftime("%Y-%m-%d"))

    unique_symbols = df["symbol"].unique()
    total = len(unique_symbols)
    print(f"\nProcessing {total} {data_type.upper()} symbols ...")

    for idx, symbol in enumerate(unique_symbols, 1):
        print(f"  [{idx}/{total}] {symbol}")
        symbol_df = df[df["symbol"] == symbol].copy()
        result = calculate_features(symbol_df, nifty_gs_df)
        key = f"{s3_prefix}{symbol}.csv"
        export_to_s3_csv(s3_client, config.S3_BUCKET, result, key)

    print(f"Done — {total} {data_type.upper()} files saved.\n")


# ── Entry point ───────────────────────────────────────────────────────

def main():
    load_dotenv()
    s3_client = get_s3_client()

    # 1. Load raw data
    df_comm, df_etf, df_index, df_eq = load_source_data()

    # 2. Load symbol lists from S3
    etf_symbols = load_symbols_from_s3(
        s3_client, config.S3_BUCKET,
        config.S3_PREFIX_CONSTITUENT, config.CONSTITUENT_SYMBOL_COL_ETF,
    )
    eq_symbols = load_symbols_from_s3(
        s3_client, config.S3_BUCKET,
        config.S3_PREFIX_CONSTITUENT, config.CONSTITUENT_SYMBOL_COL_EQ,
    )

    # 3. Prepare & save benchmark auxiliary files
    benchmarks = prepare_benchmarks(df_index, df_comm)
    save_benchmark_aux_files(s3_client, benchmarks)

    # 4. Process ETF data → save to eft/ folder
    process_and_save(
        s3_client, df_etf, etf_symbols,
        benchmarks["nifty_gs_composite"],
        config.S3_PREFIX_ETF_SAVE, data_type="etf",
    )

    # 5. Process EQ data → save to eq/ folder
    process_and_save(
        s3_client, df_eq, eq_symbols,
        benchmarks["nifty_gs_composite"],
        config.S3_PREFIX_EQ_SAVE, data_type="eq",
    )


if __name__ == "__main__":
    main()
