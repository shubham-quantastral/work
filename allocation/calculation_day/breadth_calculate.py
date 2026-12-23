import pandas as pd
from config import (
    UNIVERSE_CSV, BREADTH_CSV, CACHE_DIR_DAY,
    UNIVERSE_LARGE_CAP, UNIVERSE_MID_CAP, UNIVERSE_SMALL_CAP,
    UNIVERSE_MICRO_CAP, UNIVERSE_NIFTY_100,
    LARGE_CAP_5, LARGE_CAP_90, LARGE_CAP_SCORE,
    MID_CAP_5, MID_CAP_90, MID_CAP_SCORE,
    SMALL_CAP_5, SMALL_CAP_90, SMALL_CAP_SCORE,
    MICRO_CAP_5, MICRO_CAP_90, MICRO_CAP_SCORE,
    NIFTY_100_5, NIFTY_100_90, NIFTY_100_SCORE,
    LARGE_CAP_ALLOCATION, MID_CAP_ALLOCATION, SMALL_CAP_ALLOCATION,
    MICRO_CAP_ALLOCATION, NIFTY_100_ALLOCATION,
)
from calculate_in_days import load_ohlcv_day


# Map each cap category to its (breadth_5_col, breadth_90_col, score_col)
CAP_CONFIG = [
    (UNIVERSE_LARGE_CAP, LARGE_CAP_5, LARGE_CAP_90, LARGE_CAP_SCORE),
    (UNIVERSE_MID_CAP, MID_CAP_5, MID_CAP_90, MID_CAP_SCORE),
    (UNIVERSE_SMALL_CAP, SMALL_CAP_5, SMALL_CAP_90, SMALL_CAP_SCORE),
    (UNIVERSE_MICRO_CAP, MICRO_CAP_5, MICRO_CAP_90, MICRO_CAP_SCORE),
    (UNIVERSE_NIFTY_100, NIFTY_100_5, NIFTY_100_90, NIFTY_100_SCORE),
]


def _get_cap_symbols(universe_df, cap_col):
    """Return list of symbols that have TRUE in the given cap column."""
    mask = universe_df[cap_col].astype(str).str.upper() == "TRUE"
    return universe_df.loc[mask, "Symbol"].unique().tolist()


def _calc_breadth(ohlcv, symbols, period):
    """For a list of symbols, calculate daily breadth over `period` days.

    Breadth = % of stocks where Close today > Close `period` days ago.
    Returns a Series indexed by DATE_YYMMDD with values between 0 and 1.
    """
    # Filter to only the symbols in this cap group
    df = ohlcv[ohlcv["SYMBOL"].isin(symbols)][["DATE_YYMMDD", "SYMBOL", "CLOSE"]].copy()
    # Pivot: rows=date, cols=symbol, values=close
    pivot = df.pivot_table(index="DATE_YYMMDD", columns="SYMBOL", values="CLOSE")
    pivot = pivot.sort_index()

    # For each stock: is today's close > close `period` days ago?
    advancing = pivot > pivot.shift(period)

    # Breadth = fraction of stocks advancing (ignore NaN stocks on that day)
    breadth = advancing.sum(axis=1) / advancing.count(axis=1)
    return breadth


def run_breadth_calculations():
    universe_df = pd.read_csv(UNIVERSE_CSV)
    print(f"Loaded universe with {len(universe_df)} stocks")

    print("Loading OHLCV day data for breadth...")
    ohlcv = load_ohlcv_day()

    # Collect all breadth series into a single DataFrame
    result = pd.DataFrame()

    for cap_col, col_5, col_90, col_score in CAP_CONFIG:
        symbols = _get_cap_symbols(universe_df, cap_col)
        if not symbols:
            print(f"  {cap_col}: no stocks found, skipping")
            continue

        print(f"  {cap_col}: {len(symbols)} stocks")

        breadth_5 = _calc_breadth(ohlcv, symbols, 5)
        breadth_90 = _calc_breadth(ohlcv, symbols, 90)

        result[col_5] = breadth_5
        result[col_90] = breadth_90
        result[col_score] = 0.6 * breadth_90 + 0.4 * breadth_5

    # Calculate cap allocation (% out of 100%) based on breadth scores
    score_cols = [LARGE_CAP_SCORE, MID_CAP_SCORE, SMALL_CAP_SCORE, MICRO_CAP_SCORE, NIFTY_100_SCORE]
    alloc_cols = [LARGE_CAP_ALLOCATION, MID_CAP_ALLOCATION, SMALL_CAP_ALLOCATION, MICRO_CAP_ALLOCATION, NIFTY_100_ALLOCATION]

    total_score = result[score_cols].sum(axis=1)
    for score_col, alloc_col in zip(score_cols, alloc_cols):
        result[alloc_col] = (result[score_col] / total_score) * 100

    result.index.name = "DATE_YYMMDD"
    result = result.reset_index()
    result.to_csv(BREADTH_CSV, index=False)
    print(f"\nBreadth saved to {BREADTH_CSV} — {len(result)} rows")
