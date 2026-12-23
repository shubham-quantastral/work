import os
import pandas as pd
from config import (
    OUTPUT_DIR_DAY,
    UPMOVE_RANK_CSV, PULLBACK_RANK_CSV, VOLATILITY_RANK_CSV, CORE_SCORE_CSV,
    COL_UPMOVE_RANK, COL_PULLBACK_RANK, COL_VOLATILITY_RANK, COL_CORE_SCORE,
)


def run_rank_calculations():
    # Load all stock CSVs and collect Structural_Strength, Pullback, Volatility_15
    stock_files = [f for f in os.listdir(OUTPUT_DIR_DAY) if f.endswith(".csv")]
    if not stock_files:
        print("No stock CSVs found in", OUTPUT_DIR_DAY)
        return

    print(f"Loading {len(stock_files)} stock files for ranking...")

    strength_dict = {}
    pullback_dict = {}
    volatility_dict = {}

    for fname in stock_files:
        symbol = fname.replace(".csv", "")
        df = pd.read_csv(os.path.join(OUTPUT_DIR_DAY, fname), usecols=["DATE_YYMMDD", "EXCHANGE", "Structural_Strength", "Pullback", "Volatility_15"])
        df = df[df["EXCHANGE"] == "NSE"].drop(columns=["EXCHANGE"])
        df = df.drop_duplicates(subset="DATE_YYMMDD", keep="last")
        df = df.set_index("DATE_YYMMDD")
        strength_dict[symbol] = df["Structural_Strength"]
        pullback_dict[symbol] = df["Pullback"]
        volatility_dict[symbol] = df["Volatility_15"]

    # Build DataFrames: rows=dates, cols=stocks
    strength_df = pd.DataFrame(strength_dict).sort_index()
    pullback_df = pd.DataFrame(pullback_dict).sort_index()
    volatility_df = pd.DataFrame(volatility_dict).sort_index()

    print(f"Dates: {len(strength_df)}, Stocks: {len(strength_df.columns)}")

    # Rank across stocks for each date (higher value = higher rank)
    # ascending=False → rank 1 = highest value
    upmove_rank = strength_df.rank(axis=1, ascending=False, method="min")
    pullback_rank = pullback_df.rank(axis=1, ascending=False, method="min")
    # For volatility, lower is better → rank(-Volatility) = rank ascending
    volatility_rank = volatility_df.rank(axis=1, ascending=True, method="min")

    core_score = upmove_rank * pullback_rank * volatility_rank

    # Transpose: rows=stocks, cols=dates
    upmove_rank_t = upmove_rank.T
    pullback_rank_t = pullback_rank.T
    volatility_rank_t = volatility_rank.T
    core_score_t = core_score.T

    upmove_rank_t.index.name = "stock"
    pullback_rank_t.index.name = "stock"
    volatility_rank_t.index.name = "stock"
    core_score_t.index.name = "stock"

    upmove_rank_t.to_csv(UPMOVE_RANK_CSV)
    pullback_rank_t.to_csv(PULLBACK_RANK_CSV)
    volatility_rank_t.to_csv(VOLATILITY_RANK_CSV)
    core_score_t.to_csv(CORE_SCORE_CSV)

    print(f"Saved {UPMOVE_RANK_CSV}, {PULLBACK_RANK_CSV}, {VOLATILITY_RANK_CSV}, {CORE_SCORE_CSV}")
