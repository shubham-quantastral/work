import numpy as np
import pandas as pd

import config


# ── Efficiency Ratio ──────────────────────────────────────────────────

def efficiency_ratio(close, window):
    direction = close.diff(window).abs()
    volatility = close.diff().abs().rolling(window).sum()
    return direction / volatility


# ── Absolute Return ──────────────────────────────────────────────────

def absolute_return(close, window):
    return close.pct_change(periods=window)


# ── Main feature pipeline (per symbol) ──────────────────────────────

def calculate_features(df_arg):
    df = df_arg.copy()

    w1, w2 = config.FIXED_WINDOWS
    smooth = config.SIGNAL_SMOOTH_WINDOW

    df["window_1"] = w1
    df["window_2"] = w2

    # Efficiency Ratio
    for w in config.FIXED_WINDOWS:
        df[f"ER_{w}"] = efficiency_ratio(df["close"], w)

    # Absolute Return
    for w in config.FIXED_WINDOWS:
        df[f"AbsRet_{w}"] = absolute_return(df["close"], w)

    # ER * AbsRet  →  mean/median  →  average
    for w in config.FIXED_WINDOWS:
        df[f"ER_AbsRet_{w}"] = df[f"ER_{w}"] * df[f"AbsRet_{w}"]
        df[f"ER_AbsRet_{w}_mean"] = df[f"ER_AbsRet_{w}"].rolling(w).mean()
        df[f"ER_AbsRet_{w}_median"] = df[f"ER_AbsRet_{w}"].rolling(w).median()
        df[f"average_of_mean_median_{w}"] = (
            df[f"ER_AbsRet_{w}_mean"] + df[f"ER_AbsRet_{w}_median"]
        ) / 2

    # Aggregate signal
    window_avg_cols = [f"average_of_mean_median_{w}" for w in config.FIXED_WINDOWS]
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

    # Traded value (rolling 90-day volume * rolling 90-day avg close)
    df["traded_value_90d"] = df["volume"].rolling(90).sum() * df["close"].rolling(90).mean()

    # Log returns & volatility
    df["log_ret"] = np.log(df["close"] / df["close"].shift(1))
    df["volatility_30"] = df["log_ret"].rolling(w1).std()
    df["rolling_return_30d"] = (
        df["log_ret"].rolling(smooth).sum().apply(np.exp) - 1
    )

    return df
