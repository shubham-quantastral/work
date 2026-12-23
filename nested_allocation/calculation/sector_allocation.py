"""
Sector allocation on rebalance dates.

Step 1: Pick top 4 sectors by sector_score, compute sector weights.
Step 2: Cross-allocate sector × cap weights (matrix allocation).
        If a sector-cap cell has no stocks, redistribute within sector.

Reads:
    allocation_summary.csv        -> rebalance dates + equity_weight
    daily_sector_reference.csv    -> sector_score per sector per date
    cap_allocation.csv            -> cap weights per rebalance date
    nifty_stock_universe.csv      -> which stocks exist in each sector-cap combo

Output:
    sector_allocation_summary.csv
        date, sector_1..4, weight_1..4

    sector_cap_allocation.csv
        date, sector, market_cap, sector_weight, cap_weight,
        target_allocation, has_stocks, final_allocation
"""

import pandas as pd
import numpy as np

CAP_BUCKETS = ["Large", "Mid", "Small", "Micro"]
CAP_WEIGHT_COLS = {
    "Large": "cap_weight_large",
    "Mid": "cap_weight_mid",
    "Small": "cap_weight_small",
    "Micro": "cap_weight_micro",
}


def main():
    # --- Load inputs ---
    alloc_summary = pd.read_csv("allocation_summary.csv", parse_dates=["date"])
    rebalance_dates = alloc_summary["date"].tolist()
    print(f"Rebalance dates: {len(rebalance_dates)}")

    sector_ref = pd.read_csv("daily_sector_reference.csv", parse_dates=["date"])
    print(f"Sector reference: {sector_ref.shape}")

    cap_alloc = pd.read_csv("cap_allocation.csv", parse_dates=["date"])
    cap_alloc = cap_alloc.set_index("date")
    print(f"Cap allocation: {cap_alloc.shape}")

    universe = pd.read_csv("nifty_stock_universe.csv")
    # Build set of (sector, market_cap) combos that have stocks
    stock_combos = set(
        zip(universe["Sector"], universe["Market Cap Bucket"])
    )
    print(f"Sector-cap combos with stocks: {len(stock_combos)}")

    # --- Step 1: Top 4 sectors + weights ---
    sector_summary_records = []
    # --- Step 2: Cross allocation ---
    cross_records = []

    for date in rebalance_dates:
        day_data = sector_ref[sector_ref["date"] == date]
        if day_data.empty:
            continue

        # Top 4 sectors
        top4 = day_data.nlargest(4, "sector_score")[["sector", "sector_score"]].reset_index(drop=True)
        while len(top4) < 4:
            top4 = pd.concat([top4, pd.DataFrame([{"sector": None, "sector_score": 0}])], ignore_index=True)

        scores = top4["sector_score"].tolist()
        total_score = sum(scores)
        sector_weights = [s / total_score if total_score > 0 else 0.25 for s in scores]

        sector_summary_records.append({
            "date": date,
            "sector_1": top4.loc[0, "sector"],
            "sector_2": top4.loc[1, "sector"],
            "sector_3": top4.loc[2, "sector"],
            "sector_4": top4.loc[3, "sector"],
            "weight_1": sector_weights[0],
            "weight_2": sector_weights[1],
            "weight_3": sector_weights[2],
            "weight_4": sector_weights[3],
        })

        # Get cap weights for this date
        if date not in cap_alloc.index:
            continue

        cap_weights = {}
        for cap, col in CAP_WEIGHT_COLS.items():
            if col in cap_alloc.columns:
                cap_weights[cap] = cap_alloc.loc[date, col]
            else:
                cap_weights[cap] = 0.0

        # Cross allocate for each of the 4 sectors
        for i in range(4):
            sector = top4.loc[i, "sector"]
            s_weight = sector_weights[i]
            if sector is None:
                continue

            # Step 1: Compute target allocation and check feasibility
            cells = []
            for cap in CAP_BUCKETS:
                c_weight = cap_weights.get(cap, 0.0)
                target = s_weight * c_weight
                has = (sector, cap) in stock_combos
                cells.append({
                    "date": date,
                    "sector": sector,
                    "market_cap": cap,
                    "sector_weight": s_weight,
                    "cap_weight": c_weight,
                    "target_allocation": target,
                    "has_stocks": has,
                })

            # Step 2: Redistribute missing cells within sector
            available_target = sum(c["target_allocation"] for c in cells if c["has_stocks"])
            total_target = sum(c["target_allocation"] for c in cells)

            for c in cells:
                if not c["has_stocks"]:
                    c["final_allocation"] = 0.0
                elif available_target > 0:
                    # Redistribute: this cell's share of available targets × full sector weight
                    c["final_allocation"] = (c["target_allocation"] / available_target) * total_target
                else:
                    c["final_allocation"] = 0.0

            cross_records.extend(cells)

    # --- Save sector_allocation_summary.csv ---
    sector_summary = pd.DataFrame(sector_summary_records)
    sector_summary.to_csv("sector_allocation_summary.csv", index=False, float_format="%.6f")
    print(f"\nSaved sector_allocation_summary.csv: {sector_summary.shape}")

    # --- Save sector_cap_allocation.csv ---
    cross_df = pd.DataFrame(cross_records)
    cross_df.to_csv("sector_cap_allocation.csv", index=False, float_format="%.6f")
    print(f"Saved sector_cap_allocation.csv: {cross_df.shape}")

    # --- Verify ---
    print("\nVerification (final_allocation per sector should = sector_weight):")
    for date in rebalance_dates[-3:]:
        day = cross_df[cross_df["date"] == date]
        if day.empty:
            continue
        print(f"\n  {date.date()}:")
        for sector in day["sector"].unique():
            sec_data = day[day["sector"] == sector]
            s_weight = sec_data["sector_weight"].iloc[0]
            final_sum = sec_data["final_allocation"].sum()
            missing = sec_data[~sec_data["has_stocks"]]["market_cap"].tolist()
            missing_str = f" (no stocks: {', '.join(missing)})" if missing else ""
            print(f"    {sector:40s} weight={s_weight:.4f}  final_sum={final_sum:.4f}{missing_str}")


if __name__ == "__main__":
    main()
