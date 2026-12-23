import pandas as pd
from dotenv import load_dotenv

from config import UNIVERSE_CSV
from create_1h import create_1h
from hourly_feature import compute_hourly_features
from daily_feature import compute_daily_features
from daily_combine_feature import compute_daily_breadth
from hourly_combine_feature import compute_hourly_breadth
from calculate_mrs import calculate_mrs

load_dotenv()


def load_symbols() -> list[str]:
    df = pd.read_csv(UNIVERSE_CSV)
    return df["Symbol"].dropna().str.strip().tolist()


def save_missing_report(symbols: list[str], missing_5min: set[str], missing_daily: set[str]) -> None:
    rows = []
    for sym in symbols:
        rows.append({
            "Symbol": sym,
            "Missing_in_5min_S3": sym in missing_5min,
            "Missing_in_daily_S3": sym in missing_daily,
        })
    df = pd.DataFrame(rows)
    df.to_csv("missing_symbols_report.csv", index=False)
    print(f"\n[main] Missing report saved to missing_symbols_report.csv")
    print(f"       5-min missing: {len(missing_5min)} | Daily missing: {len(missing_daily)}")


def main():
    symbols = load_symbols()
    print(f"[main] Loaded {len(symbols)} symbols from {UNIVERSE_CSV}")

    print("\n[main] Step 1: Creating 1H OHLCV from 5-min data ...")
    missing_5min = create_1h(symbols)

    print("\n[main] Step 2: Computing hourly SuperTrend features ...")
    compute_hourly_features(symbols)

    print("\n[main] Step 3: Computing daily SuperTrend features ...")
    missing_daily = compute_daily_features(symbols)

    print("\n[main] Step 4: Saving missing symbols report ...")
    save_missing_report(symbols, missing_5min, missing_daily)

    print("\n[main] Step 5: Computing Daily Breadth ...")
    compute_daily_breadth()

    print("\n[main] Step 6: Computing Hourly Breadth ...")
    compute_hourly_breadth()

    print("\n[main] Step 7: Computing MRS ...")
    calculate_mrs()

    print("\n[main] Done.")


if __name__ == "__main__":
    main()
