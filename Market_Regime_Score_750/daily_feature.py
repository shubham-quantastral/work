import os
import boto3
import pandas as pd
from io import BytesIO
from dotenv import load_dotenv
from config import S3_BUCKET, S3_KEY_PARQUET_DAILY, OUTPUT_FOLDER_FOR_1D, SUPERTREND_PERIOD, SUPERTREND_MULTIPLIER
from hourly_feature import compute_supertrend

load_dotenv()


def load_daily_parquet(s3_client) -> pd.DataFrame:
    response = s3_client.get_object(Bucket=S3_BUCKET, Key=S3_KEY_PARQUET_DAILY)
    df = pd.read_parquet(BytesIO(response["Body"].read()))
    df.columns = [c.lower() for c in df.columns]
    return df


def compute_daily_features(symbols: list[str]) -> set[str]:
    """Calculate daily SuperTrend for each symbol. Returns symbols missing from the daily parquet."""
    os.makedirs(OUTPUT_FOLDER_FOR_1D, exist_ok=True)
    s3 = boto3.client("s3")

    df_all = load_daily_parquet(s3)

    # Identify the symbol column
    sym_col = next((c for c in df_all.columns if "symbol" in c or "ticker" in c or "scrip" in c), None)
    if sym_col is None:
        raise ValueError("Cannot identify symbol column in daily parquet")

    available_symbols = set(df_all[sym_col].str.upper().unique())
    missing_daily: set[str] = set()

    for symbol in symbols:
        if symbol.upper() not in available_symbols:
            missing_daily.add(symbol)
            continue

        try:
            sym_df = df_all[df_all[sym_col].str.upper() == symbol.upper()].copy()

            # Set datetime index
            date_col = next((c for c in sym_df.columns if "date" in c or "time" in c), None)
            if date_col:
                sym_df = sym_df.set_index(date_col)
                sym_df.index = pd.to_datetime(sym_df.index)
            sym_df = sym_df.sort_index()

            sym_df = compute_supertrend(sym_df, SUPERTREND_PERIOD, SUPERTREND_MULTIPLIER)

            out_path = os.path.join(OUTPUT_FOLDER_FOR_1D, f"{symbol}.csv")
            sym_df.to_csv(out_path)
            print(f"[daily_feature] Saved {out_path}")

        except Exception as exc:
            print(f"[daily_feature] ERROR for {symbol}: {exc}")
            missing_daily.add(symbol)

    return missing_daily
