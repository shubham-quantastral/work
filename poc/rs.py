"""Relative-strength ranking vs the benchmark (spec: "200-hour relative strength",
here RS_LOOKBACK_DAYS trading days on daily bars).

    ratio(t)  = ETF_close(t) / SPY_close(t)
    RS_L(t)   = ratio(t) / ratio(t - L) - 1
"""
import numpy as np
import pandas as pd

import config


def compute_rs_panel(close_panel: pd.DataFrame, benchmark_close: pd.Series,
                     lookback: int = None) -> pd.DataFrame:
    """close_panel: wide (date x symbol) close prices for the universe.
    benchmark_close: Series indexed by date.
    Returns a wide (date x symbol) panel of RS_lookback values.
    """
    lookback = lookback or config.RS_LOOKBACK_DAYS
    bench = benchmark_close.reindex(close_panel.index).ffill()
    ratio = close_panel.div(bench, axis=0)
    rs = ratio / ratio.shift(lookback) - 1.0
    rs = rs.replace([np.inf, -np.inf], np.nan)
    return rs
