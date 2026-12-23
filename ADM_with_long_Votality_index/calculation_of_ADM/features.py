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


# ── RSI (Relative Strength Index) ────────────────────────────────────

def rsi(close, period):
    delta = close.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)

    avg_gain = gain.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()

    rs = avg_gain / avg_loss
    return 100 - (100 / (1 + rs))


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

        df[f"mean_AbsRet_{rw}"] = df[f"close"].rolling(rw).mean()
        df[f"median_AbsRet_{rw}"] = df[f"close"].rolling(rw).median()
        df[f"average_of_mean_median_return_{rw}"] = (
            df[f"mean_AbsRet_{rw}"] + df[f"median_AbsRet_{rw}"]
        ) / 2

    # ── Rolling 30/60/90 day volatility ──────────────────────────────
    daily_returns = df["close"].pct_change()
    for rw in config.RANKING_WINDOWS:
        df[f"volatility_{rw}"] = daily_returns.rolling(rw).std()

    df["combined_volatility"] = sum(
        config.RANKING_WEIGHTS[rw] * df[f"volatility_{rw}"]
        for rw in config.RANKING_WINDOWS
    )

    # ── Final ranking: weighted average_of_mean_median ────────────────
    df["final_ranking"] = sum(
        config.RANKING_WEIGHTS[rw] * df[f"average_of_mean_median_{rw}"]
        for rw in config.RANKING_WINDOWS
    )

    # ── 252-day rolling of average of mean and median ────────────────
    for rw in config.RANKING_WINDOWS:
        df[f"avg_mean_median_return_{rw}_252"] = (
            df[f"average_of_mean_median_return_{rw}"].rolling(252).mean()
        )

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

    # ── RSI & smoothed RSI ────────────────────────────────────────────
    df["RSI"] = rsi(df["close"], config.RSI_PERIOD)
    df["RSI_MA"] = df["RSI"].rolling(config.RSI_MA_PERIOD).mean()

    # ── Supertrend (22, 4) ───────────────────────────────────────────
    df["supertrend"], df["supertrend_direction"] = supertrend(
        df, config.SUPERTREND_PERIOD, config.SUPERTREND_MULTIPLIER
    )

    # some extra field
    df["positive_close"] = np.where(df["close"]> df["open"], df["close"], 0)
    df["negative_close"] = np.where(df["open"]> df["close"], df["close"], 0)

    df["positive_close_mean_30"] = df["positive_close"].rolling(30).mean()
    df["negative_close_mean_30"] = df["negative_close"].rolling(30).mean()

    df["positive_close_median_30"] = df["positive_close"].rolling(30).median()
    df["negative_close_median_30"] = df["negative_close"].rolling(30).median()


    df["positive_close_mean_252"] = df["positive_close"].rolling(252).mean()
    df["negative_close_mean_252"] = df["negative_close"].rolling(252).mean()

    df["positive_close_median_252"] = df["positive_close"].rolling(252).median()
    df["negative_close_median_252"] = df["negative_close"].rolling(252).median()

    df["average_mean_median_postive_close_30"] = (df["positive_close_mean_30"] + df["positive_close_median_30"]) /2 
    df["average_mean_median_negative_close_30"] = (df["negative_close_mean_30"] + df["negative_close_median_30"]) /2 

    df["average_mean_median_postive_close_252"] = (df["positive_close_mean_252"] + df["positive_close_median_252"]) /2 
    df["average_mean_median_negative_close_252"] = (df["negative_close_mean_252"] + df["negative_close_median_252"]) /2 

    for rw in [100, 50, 20]:
        df[f"rolling_mean_return_{rw}"] = df[f"close"].rolling(rw).mean()
    return df
