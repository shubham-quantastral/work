import pandas as pd

import config


def compute_moving_averages(prices: pd.DataFrame) -> dict:
    """prices: wide DataFrame (date index, symbol columns) of close prices.

    Returns {period: DataFrame} of simple moving averages, same shape as `prices`.
    """
    return {period: prices.rolling(window=period, min_periods=period).mean()
            for period in config.MA_PERIODS}


def compute_trailing_high(highs: pd.DataFrame, window: int) -> pd.DataFrame:
    """highs: wide DataFrame (date index, symbol columns) of intraday high prices.

    Returns the highest `high` over the preceding `window` trading days,
    excluding the current day (shifted by 1), same shape as `highs`.
    """
    return highs.shift(1).rolling(window=window, min_periods=window).max()


def compute_gapped_trailing_high(highs: pd.DataFrame, window: int, gap_days: int) -> pd.DataFrame:
    """highs: wide DataFrame (date index, symbol columns) of intraday high prices.

    Returns the highest `high` over a `window`-day span that ends `gap_days`
    days ago - i.e. the most recent `gap_days` days are excluded entirely,
    not just today. Same shape as `highs`.
    """
    return highs.shift(gap_days).rolling(window=window, min_periods=window).max()


def compute_single_ma(prices: pd.DataFrame, period: int) -> pd.DataFrame:
    """prices: wide DataFrame (date index, symbol columns) of close prices.

    Returns the simple moving average for a single `period`, same shape as
    `prices`. Independent of config.MA_PERIODS, for indicators that need a
    specific MA regardless of what's in the scoring/filter MA list.
    """
    return prices.rolling(window=period, min_periods=period).mean()


def compute_ma_slope_pct(ma: pd.DataFrame, lookback_days: int) -> pd.DataFrame:
    """ma: wide DataFrame of a moving average (date index, symbol columns).

    Returns the % change in that MA over the preceding `lookback_days`
    trading days, same shape as `ma`.
    """
    return (ma / ma.shift(lookback_days) - 1) * 100


def compute_ma_distance_pct(prices: pd.DataFrame, ma: pd.DataFrame) -> pd.DataFrame:
    """prices, ma: wide DataFrames (date index, symbol columns), same shape.

    Returns the % distance of `prices` above/below `ma`: (prices - ma) / ma * 100.
    """
    return (prices - ma) / ma * 100
