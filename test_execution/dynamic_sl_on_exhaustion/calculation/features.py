import numpy as np
import pandas as pd

import config


# ── Helper: financial-year rolling window ─────────────────────────────

def financial_year_start(date_input):
    d = pd.to_datetime(date_input)
    if d.month >= 4:
        return pd.Timestamp(year=d.year, month=4, day=1)
    return pd.Timestamp(year=d.year - 1, month=4, day=1)


def rolling_window(date_input):
    date_input = pd.to_datetime(date_input)
    fy_start = financial_year_start(date_input)
    return len(pd.bdate_range(start=fy_start, end=date_input))


# ── Efficiency Ratio ──────────────────────────────────────────────────

def efficiency_ratio(close, window):
    direction = close.diff(window).abs()
    volatility = close.diff().abs().rolling(window).sum()
    return direction / volatility


def dynamic_efficiency_ratio(close, window_series):
    er = []
    for i in range(len(close)):
        w = int(window_series.iloc[i])
        if i < w or w <= 1:
            er.append(np.nan)
            continue
        direction = abs(close.iloc[i] - close.iloc[i - w])
        volatility = close.iloc[i - w + 1 : i + 1].diff().abs().sum()
        er.append(direction / volatility if volatility != 0 else np.nan)
    return pd.Series(er, index=close.index)


# ── Absolute Return ──────────────────────────────────────────────────

def absolute_return(close, window):
    return close.pct_change(periods=window)


# ── Supertrend ───────────────────────────────────────────────────────

def supertrend(df, period, multiplier):
    """Calculate Supertrend indicator.

    Returns (supertrend_value, direction) as two pd.Series.
    direction: 1 = bullish (uptrend), -1 = bearish (downtrend).
    """
    close = df["close"].values
    high = df["high"].values
    low = df["low"].values
    n = len(df)

    # Not enough data for the given period
    if n < period:
        return pd.Series(np.nan, index=df.index), pd.Series(0, index=df.index)

    # True Range → ATR
    tr = np.empty(n)
    tr[0] = high[0] - low[0]
    for i in range(1, n):
        tr[i] = max(high[i] - low[i],
                     abs(high[i] - close[i - 1]),
                     abs(low[i] - close[i - 1]))

    atr = pd.Series(tr).rolling(window=period).mean().values

    hl2 = (high + low) / 2
    basic_upper = hl2 + multiplier * atr
    basic_lower = hl2 - multiplier * atr

    final_upper = np.copy(basic_upper)
    final_lower = np.copy(basic_lower)

    # Ratchet bands — start from first valid ATR index (period - 1)
    for i in range(period, n):
        # Lower band: only ratchet up
        if final_lower[i] < final_lower[i - 1] and close[i - 1] >= final_lower[i - 1]:
            final_lower[i] = final_lower[i - 1]

        # Upper band: only ratchet down
        if final_upper[i] > final_upper[i - 1] and close[i - 1] <= final_upper[i - 1]:
            final_upper[i] = final_upper[i - 1]

    # Direction & supertrend value
    st = np.full(n, np.nan)
    direction = np.zeros(n)

    # Initialise at first valid bar
    i0 = period - 1
    if close[i0] > final_upper[i0]:
        direction[i0] = 1
        st[i0] = final_lower[i0]
    else:
        direction[i0] = -1
        st[i0] = final_upper[i0]

    for i in range(period, n):
        prev_dir = direction[i - 1]

        if prev_dir == -1:  # was bearish
            if close[i] > final_upper[i]:
                direction[i] = 1
                st[i] = final_lower[i]
            else:
                direction[i] = -1
                st[i] = final_upper[i]
        else:  # was bullish
            if close[i] < final_lower[i]:
                direction[i] = -1
                st[i] = final_upper[i]
            else:
                direction[i] = 1
                st[i] = final_lower[i]

    return pd.Series(st, index=df.index), pd.Series(direction, index=df.index)


def dynamic_absolute_return(close, window_series):
    vals = []
    for i in range(len(close)):
        w = int(window_series.iloc[i])
        if i < w or w <= 0:
            vals.append(np.nan)
            continue
        vals.append((close.iloc[i] - close.iloc[i - w]) / close.iloc[i - w])
    return pd.Series(vals, index=close.index)


# ── Rolling positive return stats ────────────────────────────────────

def rolling_positive_return_stats(daily_return, window):
    """Rolling mean and median of positive-only returns over `window` days."""
    means, medians = [], []
    vals = daily_return.values
    for i in range(len(vals)):
        if i < window - 1:
            means.append(np.nan)
            medians.append(np.nan)
            continue
        chunk = vals[i - window + 1 : i + 1]
        pos = chunk[chunk > 0]
        if len(pos) == 0:
            means.append(np.nan)
            medians.append(np.nan)
        else:
            means.append(np.mean(pos))
            medians.append(np.median(pos))
    return (
        pd.Series(means, index=daily_return.index),
        pd.Series(medians, index=daily_return.index),
    )


def rolling_pct_positive_close(daily_return, window):
    """Percentage of days with positive return over rolling `window`."""
    positive = (daily_return > 0).astype(float)
    return positive.rolling(window).sum() / window


def rolling_pct_extreme_strength(daily_return, short_window, median_pos_long):
    """In last `short_window` days, % of positive days where return > 2x median positive return of long window."""
    vals = daily_return.values
    threshold_vals = median_pos_long.values
    result = []
    for i in range(len(vals)):
        if i < short_window - 1 or np.isnan(threshold_vals[i]):
            result.append(np.nan)
            continue
        chunk = vals[i - short_window + 1 : i + 1]
        threshold = config.EXHAUSTION_EXTREME_MULTIPLIER * threshold_vals[i]
        pos_count = np.sum(chunk > 0)
        if pos_count == 0:
            result.append(np.nan)
            continue
        extreme_count = np.sum(chunk > threshold)
        result.append(extreme_count / pos_count)
    return pd.Series(result, index=daily_return.index)


# ── Dynamic mean / median ────────────────────────────────────────────

def dynamic_mean_median(series, window_series):
    means, medians = [], []
    for i in range(len(series)):
        w = int(window_series.iloc[i])
        if w <= 0 or i < w:
            means.append(np.nan)
            medians.append(np.nan)
            continue
        chunk = series.iloc[i - w : i]
        means.append(chunk.mean())
        medians.append(chunk.median())
    return (
        pd.Series(means, index=series.index),
        pd.Series(medians, index=series.index),
    )


# ── Main feature pipeline (per symbol) ──────────────────────────────

def calculate_features(df_arg):
    df = df_arg.copy()

    # ── Rolling 30/60/90 day ER, Returns, and ER*Return averages ────
    for rw in config.RANKING_WINDOWS:
        df[f"ER_{rw}"] = efficiency_ratio(df["close"], rw)
        df[f"AbsRet_{rw}"] = absolute_return(df["close"], rw)

        df[f"ER_AbsRet_{rw}"] = df[f"ER_{rw}"] * df[f"AbsRet_{rw}"]
        df[f"ER_AbsRet_{rw}_mean"] = df[f"ER_AbsRet_{rw}"].rolling(rw).mean()
        df[f"ER_AbsRet_{rw}_median"] = df[f"ER_AbsRet_{rw}"].rolling(rw).median()
        df[f"average_of_mean_median_{rw}"] = (
            df[f"ER_AbsRet_{rw}_mean"] + df[f"ER_AbsRet_{rw}_median"]
        ) / 2

        df[f"mean_AbsRet_{rw}"] = df[f"AbsRet_{rw}"].rolling(rw).mean()
        df[f"median_AbsRet_{rw}"] = df[f"AbsRet_{rw}"].rolling(rw).median()
        df[f"average_of_mean_median_return_{rw}"] = (
            df[f"mean_AbsRet_{rw}"] + df[f"median_AbsRet_{rw}"]
        ) / 2

    # ── Rolling 30/60/90 day volatility ──────────────────────────────
    daily_returns = df["close"].pct_change()
    daily_log_returns = np.log(df["close"] / df["close"].shift(1))
    for rw in config.RANKING_WINDOWS:
        df[f"volatility_{rw}"] = daily_log_returns.rolling(rw).std()

    df["combined_volatility"] = sum(
        config.RANKING_WEIGHTS[rw] * df[f"volatility_{rw}"]
        for rw in config.RANKING_WINDOWS
    )

    # ── Final ranking: weighted average_of_mean_median ────────────────
    df["final_ranking"] = sum(
        config.RANKING_WEIGHTS[rw] * df[f"average_of_mean_median_{rw}"]
        for rw in config.RANKING_WINDOWS
    )

    # ── Supertrend (22, 4) ───────────────────────────────────────────
    df["supertrend_22_4"], df["supertrend_22_4_direction"] = supertrend(
        df, config.SUPERTREND_PERIOD, config.SUPERTREND_MULTIPLIER
    )

    # ── Supertrend (10, 3) ───────────────────────────────────────────
    df["supertrend_10_3"], df["supertrend_10_3_direction"] = supertrend(
        df, config.SUPERTREND_FAST_PERIOD, config.SUPERTREND_FAST_MULTIPLIER
    )

    # ── Daily returns ────────────────────────────────────────────────
    df["daily_return"] = df["close"].pct_change()

    # ── Moving averages ──────────────────────────────────────────────
    for p in config.MA_PERIODS:
        df[f"MA{p}"] = df["close"].rolling(p).mean()

    # ── Positive return statistics (30d and 252d) ────────────────────
    short_w = config.EXHAUSTION_LOOKBACK_SHORT
    long_w = config.EXHAUSTION_LOOKBACK_LONG

    df["mean_pos_return_30"], df["median_pos_return_30"] = (
        rolling_positive_return_stats(df["daily_return"], short_w)
    )
    df["mean_pos_return_252"], df["median_pos_return_252"] = (
        rolling_positive_return_stats(df["daily_return"], long_w)
    )

    # ── Rolling 30-day returns & their avg/median over 252 days ──────
    df["rolling_30d_return"] = df["close"] / df["close"].shift(short_w) - 1
    df["avg_rolling_30d_return_252"] = df["rolling_30d_return"].rolling(long_w).mean()
    df["median_rolling_30d_return_252"] = df["rolling_30d_return"].rolling(long_w).median()

    # ── Percentage of positive close days ────────────────────────────
    df["pct_positive_close_30"] = rolling_pct_positive_close(df["daily_return"], short_w)
    df["pct_positive_close_252"] = rolling_pct_positive_close(df["daily_return"], long_w)

    # ── Extreme strength days (30d) ──────────────────────────────────
    df["pct_extreme_strength_30"] = rolling_pct_extreme_strength(
        df["daily_return"], short_w, df["median_pos_return_252"]
    )

    # ── Exhaustion score ─────────────────────────────────────────────
    df["normalized_return"] = df["daily_return"] / df["median_pos_return_252"]
    df["exhaustion_score"] = df["normalized_return"].rolling(
        config.EXHAUSTION_ROLLING_WINDOW
    ).mean()

    # ── Distance from MA50 & its z-score ───────────────────────────────
    df["distance_MA50"] = (df["close"] - df["MA50"]) / df["MA50"]
    df["distance_MA50_zscore"] = (
        (df["distance_MA50"] - df["distance_MA50"].rolling(long_w).mean())
        / df["distance_MA50"].rolling(long_w).std()
    )

    # ── Dynamic stop-loss levels (active when exhaustion > threshold) ─
    df["sl_segment_a"] = df["MA10"]
    df["sl_segment_b"] = df["MA25"]
    df["sl_segment_c"] = df["supertrend_22_4"]


    # ── Rolling highest close ────────────────────────────────────────
    df["highest_close_31"] = df["close"].rolling(131).max()
    df["highest_close_52"] = df["close"].rolling(252).max()

     # ── Rolling low close ────────────────────────────────────────
    df["highest_close_31_low"] = df["close"].rolling(131).min()
    df["highest_close_52_low"] = df["close"].rolling(252).min()


     # ── range ────────────────────────────────────────
    df["range_31"] = df["highest_close_31"] - df["highest_close_31_low"]
    df["range_52"] = df["highest_close_52"] - df["highest_close_52_low"]

    # -- condition --------------------------------------

    df["range_con_31"] = df["highest_close_31"] - df["range_31"]/2
    df["range_con_52"] = df["highest_close_52"] - df["range_52"]/2


    return df


# ── Rolling correlation & eigenvalue estimate (cross-sectional) ──────

def calculate_rolling_correlation(full_df, window=60, zscore_lookback=180):
    """Compute rolling pairwise correlation across all symbols, then derive
    average correlation, estimated largest eigenvalue, and its z-score.

    Parameters
    ----------
    full_df : DataFrame with columns ['date', 'symbol', 'close']
    window  : rolling correlation window (default 60)
    zscore_lookback : lookback for eigenvalue z-score (default 180)

    Returns
    -------
    (summary_df, pairwise_df)
        summary_df : date, n_stocks, avg_correlation, estimated_eigenvalue, eigenvalue_zscore
        pairwise_df : date, symbol_1, symbol_2, correlation
    """
    from itertools import combinations

    pivot = full_df.pivot_table(index="date", columns="symbol", values="close")
    pivot = pivot.sort_index()

    daily_returns = pivot.pct_change()

    records = []
    pair_records = []

    for i in range(window - 1, len(daily_returns)):
        chunk = daily_returns.iloc[i - window + 1: i + 1]
        chunk = chunk.dropna(axis=1, how="all")
        n = chunk.shape[1]
        dt = daily_returns.index[i]

        if n < 2:
            records.append({
                "date": dt,
                "n_stocks": n,
                "avg_correlation": np.nan,
                "estimated_eigenvalue": np.nan,
            })
            continue

        corr_matrix = chunk.corr()

        # pairwise correlations for each unique pair
        symbols = corr_matrix.columns.tolist()
        for s1, s2 in combinations(symbols, 2):
            pair_records.append({
                "date": dt,
                "symbol_1": s1,
                "symbol_2": s2,
                "correlation": corr_matrix.loc[s1, s2],
            })

        # average of off-diagonal elements
        mask = ~np.eye(n, dtype=bool)
        avg_corr = corr_matrix.values[mask].mean()
        est_eigenvalue = n * avg_corr

        records.append({
            "date": dt,
            "n_stocks": n,
            "avg_correlation": avg_corr,
            "estimated_eigenvalue": est_eigenvalue,
        })

    summary = pd.DataFrame(records)

    # z-score of eigenvalue
    summary["eigenvalue_zscore"] = (
        (summary["estimated_eigenvalue"]
         - summary["estimated_eigenvalue"].rolling(zscore_lookback).mean())
        / summary["estimated_eigenvalue"].rolling(zscore_lookback).std()
    )

    pairwise = pd.DataFrame(pair_records)

    return summary, pairwise
