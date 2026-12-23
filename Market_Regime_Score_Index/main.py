import boto3
import pandas as pd
from io import BytesIO
from dotenv import load_dotenv

from config import INDEX_TO_CALCULATE_MRS, CONSTITUENT_FILE_FOLDER, MRS_OUTPUT
from create_1h import create_1h
from hourly_feature import compute_hourly_features
from daily_feature import compute_daily_features
from daily_combine_feature import compute_daily_breadth
from hourly_combine_feature import compute_hourly_breadth
from calculate_mrs import calculate_mrs

load_dotenv()


def load_index_symbols() -> dict[str, list[str]]:
    """Fetch latest constituent file from S3. Returns {index_name: [symbols]} for INDEX_TO_CALCULATE_MRS."""
    path = CONSTITUENT_FILE_FOLDER.replace("s3://", "")
    bucket, prefix = path.split("/", 1)

    s3 = boto3.client("s3")
    paginator = s3.get_paginator("list_objects_v2")
    files = []
    for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
        for obj in page.get("Contents", []):
            key = obj["Key"]
            if not key.endswith("/"):
                files.append((obj["LastModified"], key))

    if not files:
        raise FileNotFoundError(f"No constituent files found at {CONSTITUENT_FILE_FOLDER}")

    latest_key = max(files, key=lambda x: x[0])[1]
    response = s3.get_object(Bucket=bucket, Key=latest_key)
    content = response["Body"].read()

    if latest_key.endswith(".parquet"):
        df = pd.read_parquet(BytesIO(content))
    else:
        df = pd.read_csv(BytesIO(content))

    df.columns = [c.strip() for c in df.columns]
    df = df[df["index_name"].isin(INDEX_TO_CALCULATE_MRS)]

    index_symbols: dict[str, list[str]] = {}
    for index_name, group in df.groupby("index_name"):
        index_symbols[index_name] = group["Symbol"].dropna().str.strip().unique().tolist()

    return index_symbols


def main():
    index_symbols = load_index_symbols()
    all_symbols = list({sym for syms in index_symbols.values() for sym in syms})
    print(f"[main] Loaded {len(all_symbols)} unique symbols across {list(index_symbols.keys())}")

    print("\n[main] Step 1: Creating 1H OHLCV from 5-min data ...")
    create_1h()

    print("\n[main] Step 2: Computing hourly SuperTrend features ...")
    compute_hourly_features(all_symbols)

    print("\n[main] Step 3: Computing daily SuperTrend features ...")
    compute_daily_features(all_symbols)

    for index_name, symbols in index_symbols.items():
        print(f"\n[main] Processing index: {index_name} ({len(symbols)} symbols)")

        daily_breadth_path = f"{index_name}_daily_breadth.csv"
        hourly_breadth_path = f"{index_name}_hourly_breadth.csv"
        mrs_output_path = f"{index_name}_{MRS_OUTPUT}"

        print(f"[main]   Step 4: Computing daily breadth ...")
        compute_daily_breadth(symbols=symbols, output_path=daily_breadth_path)

        print(f"[main]   Step 5: Computing hourly breadth ...")
        compute_hourly_breadth(symbols=symbols, output_path=hourly_breadth_path)

        print(f"[main]   Step 6: Computing MRS -> {mrs_output_path}")
        calculate_mrs(
            daily_breadth_path=daily_breadth_path,
            hourly_breadth_path=hourly_breadth_path,
            output_path=mrs_output_path,
        )

    print("\n[main] Done.")


if __name__ == "__main__":
    main()
