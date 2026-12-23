"""The three POLARIS 70/30 signals (spec Sections 2 & 3), all as date x symbol matrices.

  vol63      = sample std of the last 63 daily simple returns (a daily number; x sqrt(252) to annualise)
  RS         = (63-day return) / (vol63 * sqrt(63))       -- volatility-adjusted momentum
  mom_rank   = cross-sectional rank of RS, descending     (#1 = strongest)
  vol_rank   = cross-sectional rank of vol63, ascending   (#1 = calmest)

Every matrix here is "as of that day's close" -- the backtest lags them by one day before acting.
The low-vol-momentum *position* (combined = mom_rank + vol_rank, among RS > 0 names not already
in the momentum sleeve) depends on the live momentum sleeve, so it is computed inside the
backtest loop, not here.
"""
import numpy as np
import pandas as pd

import config


def compute_daily_returns(close_pivot: pd.DataFrame) -> pd.DataFrame:
    """r = close / close(prev) - 1. No forward-fill: a missing print stays missing rather than
    becoming a fake 0% return that would deflate vol63."""
    return close_pivot.pct_change(fill_method=None)


def compute_vol63(daily_returns: pd.DataFrame) -> pd.DataFrame:
    window = config.VOL_LOOKBACK_DAYS
    return daily_returns.rolling(window, min_periods=window).std(ddof=1)


def compute_rs(close_pivot: pd.DataFrame, vol: pd.DataFrame) -> pd.DataFrame:
    n = config.MOMENTUM_LOOKBACK_DAYS
    ret_n = close_pivot / close_pivot.shift(n) - 1.0
    denom = (vol * np.sqrt(n)).where(vol > 0)  # zero-vol (stale/suspended) prints get no RS
    return ret_n / denom


def cross_sectional_rank(values: pd.DataFrame, ascending: bool) -> pd.DataFrame:
    """1 = best. NaN stays NaN (no signal that day)."""
    return values.rank(axis=1, ascending=ascending, method="first")


def rank_with_missing_as_worst(rank: pd.DataFrame) -> pd.DataFrame:
    """Fill a missing rank with (number ranked that day + 1) so a name that loses its signal
    (suspended, delisted, data gap) decays out through the hold-band instead of riding forever
    on a NaN that never compares > the band."""
    worst = rank.notna().sum(axis=1) + 1
    return rank.apply(lambda col: col.fillna(worst))


def rolling_avg_rank(rank_filled: pd.DataFrame) -> pd.DataFrame:
    return rank_filled.rolling(config.HOLD_BAND_AVG_DAYS, min_periods=1).mean()
