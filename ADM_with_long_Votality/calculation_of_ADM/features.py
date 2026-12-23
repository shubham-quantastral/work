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


# ── Main feature pipeline (per symbol) ──────────────────────────────

def calculate_features(df_arg, nifty_df):
    df = df_arg.copy()

    w1, w2 = config.FIXED_WINDOWS
    smooth = config.SIGNAL_SMOOTH_WINDOW

    df["window_1"] = w1
    df["window_2"] = w2
    df["window_3"] = df["date"].apply(rolling_window)

    # Efficiency Ratio
    for w in config.FIXED_WINDOWS:
        df[f"ER_{w}"] = efficiency_ratio(df["close"], w)
    df["ER_window_3"] = dynamic_efficiency_ratio(df["close"], df["window_3"])

    # Absolute Return
    for w in config.FIXED_WINDOWS:
        df[f"AbsRet_{w}"] = absolute_return(df["close"], w)
    df["AbsRet_window_3"] = dynamic_absolute_return(df["close"], df["window_3"])

    # ER * AbsRet  →  mean/median  →  average
    for w in config.FIXED_WINDOWS:
        df[f"ER_AbsRet_{w}"] = df[f"ER_{w}"] * df[f"AbsRet_{w}"]
        df[f"ER_AbsRet_{w}_mean"] = df[f"ER_AbsRet_{w}"].rolling(w).mean()
        df[f"ER_AbsRet_{w}_median"] = df[f"ER_AbsRet_{w}"].rolling(w).median()
        df[f"average_of_mean_median_{w}"] = (
            df[f"ER_AbsRet_{w}_mean"] + df[f"ER_AbsRet_{w}_median"]
        ) / 2

    # window_3
    df["ER_AbsRet_window_3"] = df["ER_window_3"] * df["AbsRet_window_3"]
    df["ER_AbsRet_window_3_mean"], df["ER_AbsRet_window_3_median"] = dynamic_mean_median(
        df["ER_AbsRet_window_3"], df["window_3"]
    )
    df["average_of_mean_median_window_3"] = (
        df["ER_AbsRet_window_3_mean"] + df["ER_AbsRet_window_3_median"]
    ) / 2

    # Aggregate signal
    window_avg_cols = [f"average_of_mean_median_{w}" for w in config.FIXED_WINDOWS] + [
        "average_of_mean_median_window_3"
    ]
    df["average_for_signal"] = df[window_avg_cols].mean(axis=1)

    df["average_for_signal_mean"] = df["average_for_signal"].rolling(smooth).mean()
    df["average_for_signal_median"] = df["average_for_signal"].rolling(smooth).median()
    df["final_for_signal"] = (
        df["average_for_signal_mean"] + df["average_for_signal_median"]
    ) / 2

    df["final_ranking"] = df["final_for_signal"]

    # Z-score
    df["zscore_final_ranking"] = (
        df["final_ranking"] - df["final_ranking"].rolling(smooth).mean()
    ) / df["final_ranking"].rolling(smooth).std()

    # Log returns & volatility
    df["log_ret"] = np.log(df["close"] / df["close"].shift(1))
    df["volatility_72"] = df["log_ret"].rolling(w1).std()
    df["rolling_return_30d"] = (
        df["log_ret"].rolling(smooth).sum().apply(np.exp) - 1
    )

    # 365-day rolling volatility
    df["volatility_365"] = (
        df["log_ret"].rolling(365).std() * np.sqrt(252)
    )
    
    # 35-day rolling volatility
    df["volatility_35"] = (
        df["log_ret"].rolling(35).std() * np.sqrt(252)
    )

    return df


# ── Extract benchmark columns with a prefix ─────────────────────────

def extract_benchmark_features(df, prefix: str) -> pd.DataFrame:
    rename_map = {}
    keep_cols = ["date"]
    for w in config.FIXED_WINDOWS:
        for metric in ("ER", "AbsRet"):
            old = f"{metric}_{w}"
            new = f"{prefix}_{metric}_{w}"
            rename_map[old] = new
            keep_cols.append(new)
    for metric in ("ER", "AbsRet"):
        old = f"{metric}_window_3"
        new = f"{prefix}_{metric}_window_3"
        rename_map[old] = new
        keep_cols.append(new)

    out = df.rename(columns=rename_map)
    return out[keep_cols]
