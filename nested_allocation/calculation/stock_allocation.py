"""
Layer 4: Stock selection within each sector x cap bucket.

For each sector-cap bucket on each rebalance date:
    1. Load all stocks in that sector-cap combo
    2. Filter: momentum_z_top4_avg > MOMENTUM_Z_TOP4_AVG_MIN
    3. Take top TOP_STOCKS_PER_BUCKET stocks by stock_score
    4. If 1-4 stocks pass: allocate bucket's amount proportional to stock_score
    5. If 0 stocks pass: redistribute bucket's amount to other cap buckets
       of the same sector (where stocks did pass)

Reads:
    sector_cap_allocation.csv     -> final_allocation per sector x cap per rebalance date
    nifty_stock_universe.csv      -> symbol, sector, market cap bucket
    stock_files/{SYMBOL}.csv      -> stock_score, momentum_z_top4_avg per date

Output:
    stock_allocation.csv
        date, sector, market_cap, symbol, stock_score, momentum_z_top4_avg,
        bucket_allocation, stock_weight, stock_allocation
"""

import os
import pandas as pd
import numpy as np
from config import (
    LOCAL_STOCK_DIR, UNIVERSE_CSV,
    TOP_STOCKS_PER_BUCKET, MOMENTUM_Z_TOP4_AVG_MIN,
)


CAP_BUCKETS = ["Large", "Mid", "Small", "Micro"]


def load_stock_signals(symbols: list[str], dates: list) -> pd.DataFrame:
    """Load stock_score and momentum_z_top4_avg from per-stock CSVs for given dates."""
    dates_set = set(pd.to_datetime(dates))
    records = []
    loaded = 0
    for sym in symbols:
        path = os.path.join(LOCAL_STOCK_DIR, f"{sym}.csv")
        if not os.path.exists(path):
            continue
        df = pd.read_csv(path, parse_dates=["date"], usecols=["date", "stock_score", "momentum_z_top4_avg"])
        df = df[df["date"].isin(dates_set)]
        if df.empty:
            continue
        df["symbol"] = sym
        records.append(df)
        loaded += 1
        if loaded % 100 == 0:
            print(f"  Loaded signals for {loaded}/{len(symbols)} stocks")

    if not records:
        return pd.DataFrame()
    result = pd.concat(records, ignore_index=True)
    result = result.drop_duplicates(subset=["date", "symbol"])
    print(f"  Loaded signals for {loaded} stocks, {len(result)} rows")
    return result


def allocate_stocks_in_bucket(stocks_df: pd.DataFrame, bucket_amount: float) -> list[dict]:
    """
    Given stocks in one sector-cap bucket and the amount to allocate:
    - Filter by momentum_z_top4_avg > threshold
    - Take top N by stock_score
    - Allocate proportional to stock_score
    Returns list of allocation records, or empty list if no stocks qualify.
    """
    # Filter by momentum_z_top4_avg
    qualified = stocks_df[stocks_df["momentum_z_top4_avg"] > MOMENTUM_Z_TOP4_AVG_MIN].copy()
    if qualified.empty:
        return []

    # Top N by stock_score
    qualified = qualified.nlargest(TOP_STOCKS_PER_BUCKET, "stock_score")

    # Allocate proportional to stock_score
    total_score = qualified["stock_score"].sum()
    if total_score <= 0:
        return []

    records = []
    for _, row in qualified.iterrows():
        weight = row["stock_score"] / total_score
        records.append({
            "symbol": row["symbol"],
            "stock_score": row["stock_score"],
            "momentum_z_top4_avg": row["momentum_z_top4_avg"],
            "stock_weight": weight,
            "stock_allocation": bucket_amount * weight,
        })
    return records


def main():
    # --- Load inputs ---
    sector_cap = pd.read_csv("sector_cap_allocation.csv", parse_dates=["date"])
    print(f"Sector-cap allocation: {sector_cap.shape}")

    universe = pd.read_csv(UNIVERSE_CSV)
    symbols = universe["Symbol"].tolist()
    sym_to_sector = dict(zip(universe["Symbol"], universe["Sector"]))
    sym_to_cap = dict(zip(universe["Symbol"], universe["Market Cap Bucket"]))

    rebalance_dates = sorted(sector_cap["date"].unique())
    print(f"Rebalance dates: {len(rebalance_dates)}")

    # --- Load stock signals for all rebalance dates ---
    print("Loading stock signals...")
    signals = load_stock_signals(symbols, rebalance_dates)
    if signals.empty:
        print("No stock signals found. Run stock_calculations.py first (with new columns).")
        return

    signals["sector"] = signals["symbol"].map(sym_to_sector)
    signals["market_cap"] = signals["symbol"].map(sym_to_cap)

    # --- Allocate per rebalance date ---
    all_records = []
    for date in rebalance_dates:
        day_sector_cap = sector_cap[sector_cap["date"] == date]
        day_signals = signals[signals["date"] == date]

        if day_sector_cap.empty or day_signals.empty:
            continue

        # Process each sector
        for sector in day_sector_cap["sector"].unique():
            sec_rows = day_sector_cap[day_sector_cap["sector"] == sector]
            sec_signals = day_signals[day_signals["sector"] == sector]

            # Phase 1: Try to allocate each cap bucket
            bucket_results = {}   # cap -> list of stock records
            failed_amount = 0.0   # amount from buckets with 0 qualifying stocks
            success_buckets = []  # caps that got stocks

            for _, cap_row in sec_rows.iterrows():
                cap = cap_row["market_cap"]
                amount = cap_row["final_allocation"]

                if amount <= 0:
                    continue

                bucket_stocks = sec_signals[sec_signals["market_cap"] == cap]
                stock_records = allocate_stocks_in_bucket(bucket_stocks, amount)

                if stock_records:
                    bucket_results[cap] = stock_records
                    success_buckets.append(cap)
                else:
                    failed_amount += amount

            # Phase 2: Redistribute failed amount to successful buckets
            if failed_amount > 0 and success_buckets:
                # Distribute proportional to existing bucket allocations
                existing_total = sum(
                    sec_rows[sec_rows["market_cap"] == cap]["final_allocation"].iloc[0]
                    for cap in success_buckets
                )
                for cap in success_buckets:
                    original_amount = sec_rows[sec_rows["market_cap"] == cap]["final_allocation"].iloc[0]
                    share = (original_amount / existing_total) * failed_amount if existing_total > 0 else 0
                    # Re-allocate this bucket with extra amount
                    bucket_stocks = sec_signals[sec_signals["market_cap"] == cap]
                    new_records = allocate_stocks_in_bucket(bucket_stocks, original_amount + share)
                    if new_records:
                        bucket_results[cap] = new_records

            # Collect all records for this sector
            for cap, stock_records in bucket_results.items():
                for rec in stock_records:
                    rec["date"] = date
                    rec["sector"] = sector
                    rec["market_cap"] = cap
                    all_records.append(rec)

    # --- Save output ---
    result = pd.DataFrame(all_records)
    if result.empty:
        print("No stock allocations generated. Check that stock files have stock_score and momentum_z_top4_avg columns.")
        return

    result = result[["date", "sector", "market_cap", "symbol", "stock_score",
                     "momentum_z_top4_avg", "stock_weight", "stock_allocation"]]
    result = result.sort_values(["date", "sector", "market_cap", "stock_allocation"],
                                ascending=[True, True, True, False])
    result.to_csv("stock_allocation.csv", index=False, float_format="%.6f")
    print(f"\nSaved stock_allocation.csv: {result.shape}")

    # --- Verification ---
    print("\nVerification (last 3 rebalance dates):")
    for date in rebalance_dates[-3:]:
        day = result[result["date"] == date]
        if day.empty:
            continue
        print(f"\n  {pd.to_datetime(date).date()}:")
        total = day["stock_allocation"].sum()
        for sector in day["sector"].unique():
            sec = day[day["sector"] == sector]
            sec_total = sec["stock_allocation"].sum()
            n_stocks = len(sec)
            caps = sec["market_cap"].unique().tolist()
            print(f"    {sector:30s}  alloc={sec_total:.4f}  stocks={n_stocks}  caps={caps}")
        print(f"    {'TOTAL':30s}  alloc={total:.4f}")


if __name__ == "__main__":
    main()
