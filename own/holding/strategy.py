import pandas as pd

import config


def rebalance_dates(all_dates: pd.DatetimeIndex, start_date: str) -> list:
    """Every Nth trading day at/after start_date, per REBALANCE_EVERY_N_DAYS."""
    eligible = all_dates[all_dates >= pd.Timestamp(start_date)]
    n = config.REBALANCE_EVERY_N_DAYS
    return list(eligible[::n])


def rank_universe(prices: pd.DataFrame, mas: dict, trailing_high: pd.DataFrame,
                   gapped_high: pd.DataFrame, date: pd.Timestamp,
                   sort_ascending: bool) -> pd.DataFrame:
    """Apply filter 1 (close > all MAs), filter 2 (close <= trailing N-day
    high), filter 3 (close <= gapped N-day high * (1 + tolerance)), and
    compute the weighted score for the surviving symbols as of `date`.
    Returns a DataFrame indexed by symbol with columns close, ma_<p>...,
    pct_diff_<p>..., trailing_high, gapped_high, score - sorted by
    `sort_ascending` (True = weakest/least-extended score first, False =
    strongest-momentum score first).
    """
    close = prices.loc[date]
    row = pd.DataFrame({"close": close})

    passes = pd.Series(True, index=close.index)
    score = pd.Series(0.0, index=close.index)

    for period in config.MA_PERIODS:
        ma = mas[period].loc[date]
        row[f"ma_{period}"] = ma
        pct_diff = (close - ma) / ma * 100
        row[f"pct_diff_{period}"] = pct_diff
        passes &= close > ma
        score = score + config.SCORE_WEIGHTS[period] * pct_diff

    high_n = trailing_high.loc[date]
    row["trailing_high"] = high_n
    passes &= close <= high_n

    gapped_high_n = gapped_high.loc[date]
    row["gapped_high"] = gapped_high_n
    passes &= close <= gapped_high_n * (1 + config.HIGH_FILTER_TOLERANCE_PCT)

    row["score"] = score
    row = row.dropna()
    row = row[passes.reindex(row.index)]

    return row.sort_values("score", ascending=sort_ascending)
