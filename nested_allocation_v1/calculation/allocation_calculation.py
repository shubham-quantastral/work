"""
Market-level allocation calculations:

Reads daily_reference.csv (all market-level signals, daily) and _breadth.csv (per-cap-bucket).

Layer 1 - Equity vs Cash (allocation_summary.csv, rebalance dates only):
    Crowding           = max(0, Eigen_Z - 1)^2
    RiskScore          = 0.30 * Crowding + 0.20 * Vol_Score + 0.20 * (1 - MomentumBreadth)
                       + 0.15 * max(0, -Breadth_Delta) + 0.15 * max(0, -Return_Delta)
    RiskScore          clipped to [0.4, 1.0]
    EquityScore        = from daily_reference.csv (pre-computed)
    EquityWeight       = clip((EquityScore + 4) / 8, 0, 1)
    CashWeight         = 1 - EquityWeight

Layer 2 - Market Cap Allocation (within equity):
    Breadth_i       = stocks with positive momentum in bucket / total stocks in bucket
    CapWeight_i     = Breadth_i / sum(Breadth)
    alloc_i         = EquityWeight * CapWeight_i

Outputs:
    allocation_summary.csv  → daily_reference columns + z-scores + calculated columns (rebalance dates only)
    cap_allocation.csv      → breadth, cap_weights, final allocation percentages per cap bucket
"""

import numpy as np
import pandas as pd
from config import (
    DAILY_REFERENCE_CSV, ALLOCATION_SUMMARY_CSV, CAP_ALLOCATION_CSV,
    REBALANCE_DAYS,
)


# ──────────────────────────────────────────────
# Data loading
# ──────────────────────────────────────────────

def load_data():
    """Load daily_reference.csv and _breadth.csv."""
    daily_ref = pd.read_csv(DAILY_REFERENCE_CSV, index_col=0, parse_dates=True)
    breadth = pd.read_csv("_breadth.csv", parse_dates=["date"])
    return daily_ref, breadth


# ──────────────────────────────────────────────
# Layer 1: Allocation Summary
# ──────────────────────────────────────────────

def compute_allocation_summary(
    daily_ref: pd.DataFrame,
) -> pd.DataFrame:
    """
    Uses pre-computed z-scores from daily_reference.csv to compute:
        Crowding    = max(0, Eigen_Z - 1)^2
        RiskScore   = 0.30 * Crowding + 0.20 * Vol_Score + 0.20 * (1 - MomentumBreadth)
                    + 0.15 * max(0, -Breadth_Delta) + 0.15 * max(0, -Return_Delta)
        RiskScore   clipped to [0.4, 1.0]
        EquityScore = -max(0, EigenZ - 1) + Z(Breadth) + Z(Top10_Return) + Z(All_Return)
        EquityWeight = max(0.4, 1 - 0.25 * RiskScore)
        CashWeight   = 1 - EquityWeight
    """
    # Drop rows with any NaN in required columns
    required_cols = [
        "eigen_z", "rotation_strength_z", "breadth_z", "breadth_5d_avg_z", "top10_return_z", "all_return_z",
        "avg_ter", "avg_vol_score", "momentum_breadth", "breadth_delta", "return_delta",
        "equity_score", "equity_score_5d_avg",
    ]
    valid = daily_ref[required_cols].notna().all(axis=1)

    summary = daily_ref[valid].copy()
    summary.insert(0, "date", summary.index)
    summary = summary.reset_index(drop=True)

    # Crowding & Risk Score
    crowding = np.maximum(0, summary["eigen_z"].values - 1) ** 2
    risk_score = np.clip(
        0.30 * crowding
        + 0.20 * summary["avg_vol_score"].values
        + 0.20 * (1 - summary["momentum_breadth"].values)
        + 0.15 * np.maximum(0, -summary["breadth_delta"].values)
        + 0.15 * np.maximum(0, -summary["return_delta"].values),
        0.4, 1.0,
    )

    # Equity / Cash weights (using equity_score_5d_avg from daily_reference)
    equity_weight = np.clip((summary["equity_score_5d_avg"].values + 4) / 8, 0, 1)
    cash_weight = 1 - equity_weight

    summary["crowding"] = crowding
    summary["risk_score"] = risk_score
    summary["equity_weight"] = equity_weight
    summary["cash_weight"] = cash_weight

    return summary


# ──────────────────────────────────────────────
# Layer 2: Market Cap Allocation
# ──────────────────────────────────────────────

def compute_cap_allocation(
    summary: pd.DataFrame,
    breadth: pd.DataFrame,
) -> pd.DataFrame:
    """
    Compute Layer 2 allocation:
        CapWeight_i = Breadth_i / sum(Breadth)
        alloc_i = EquityWeight * CapWeight_i
        alloc_cash = CashWeight
        Total = alloc_large + alloc_mid + alloc_small + alloc_cash = 1.0
    """
    merged = summary.merge(breadth, on="date", how="inner")

    # Detect cap buckets dynamically from breadth columns
    cap_buckets = [c.replace("breadth_", "") for c in breadth.columns if c.startswith("breadth_")]

    breadth_sum = sum(merged[f"breadth_{b}"].fillna(0) for b in cap_buckets)

    for b in cap_buckets:
        merged[f"cap_weight_{b}"] = merged[f"breadth_{b}"] / breadth_sum
        merged[f"alloc_{b}"] = merged["equity_weight"] * merged[f"cap_weight_{b}"]

    merged["alloc_cash"] = merged["cash_weight"]
    merged["alloc_total"] = sum(merged[f"alloc_{b}"] for b in cap_buckets) + merged["alloc_cash"]

    output_cols = ["date"]
    for b in cap_buckets:
        output_cols += [f"breadth_{b}", f"total_{b}", f"positive_{b}"]
    for b in cap_buckets:
        output_cols += [f"cap_weight_{b}"]
    for b in cap_buckets:
        output_cols += [f"alloc_{b}"]
    output_cols += ["alloc_cash", "alloc_total"]

    cap_alloc = merged[output_cols]

    return cap_alloc


# ──────────────────────────────────────────────
# Rebalance filter
# ──────────────────────────────────────────────

def filter_rebalance_dates(df: pd.DataFrame, every_n: int) -> pd.DataFrame:
    """Keep only every Nth trading day."""
    unique_dates = df["date"].drop_duplicates().sort_values().reset_index(drop=True)
    rebalance_dates = unique_dates.iloc[::every_n]
    return df[df["date"].isin(rebalance_dates)].reset_index(drop=True)


# ──────────────────────────────────────────────
# Main
# ──────────────────────────────────────────────

def main():
    print("Loading data...")
    daily_ref, breadth = load_data()
    print(f"  daily_reference: {daily_ref.shape}")
    print(f"  breadth: {len(breadth)} dates")

    # Layer 1: allocation summary
    print("Computing Layer 1: Equity vs Cash...")
    summary = compute_allocation_summary(daily_ref)
    print(f"  Summary computed: {len(summary)} dates")

    # Layer 2: cap allocation
    print("Computing Layer 2: Market Cap Allocation...")
    cap_alloc = compute_cap_allocation(summary, breadth)
    print(f"  Cap allocation computed: {len(cap_alloc)} dates")

    # Filter to rebalance dates
    summary_rebal = filter_rebalance_dates(summary, REBALANCE_DAYS)
    cap_alloc_rebal = filter_rebalance_dates(cap_alloc, REBALANCE_DAYS)

    # Save
    summary_rebal.to_csv(ALLOCATION_SUMMARY_CSV, index=False, float_format="%.6f")
    cap_alloc_rebal.to_csv(CAP_ALLOCATION_CSV, index=False, float_format="%.6f")

    print(f"\nSaved {ALLOCATION_SUMMARY_CSV}: {summary_rebal.shape}")
    print(f"Saved {CAP_ALLOCATION_CSV}: {cap_alloc_rebal.shape}")

    print(f"\n--- Last 5 rows of {ALLOCATION_SUMMARY_CSV} ---")
    print(summary_rebal.tail(5).to_string(index=False))

    print(f"\n--- Last 5 rows of {CAP_ALLOCATION_CSV} ---")
    print(cap_alloc_rebal.tail(5).to_string(index=False))


if __name__ == "__main__":
    main()
