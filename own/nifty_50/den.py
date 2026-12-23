"""
Read SOURCE_FILE OHLCV, compute all indicators, and save to DEN_FILE.

Features:
  - 3MA, 9EMA, 18MA
  - Angles: ANGLE_WINDOW_MA_SHORT for 3MA, ANGLE_WINDOW for 9EMA & 18MA
  - V / Inverted V signals (3MA angle sign change)
  - Price distances to each MA
  - % price change from 3MA to 9EMA and 3MA to 18MA at V/Inverted V peaks
  - Angle from V/Inverted V peak to the point where 3MA crosses 9EMA
  - Signal placed at actual turn point (shifted back by ANGLE_WINDOW_MA_SHORT-1)
"""

import os

import numpy as np
import pandas as pd
from logzero import logger

import config


def load_source():
    """Load OHLCV columns from SOURCE_FILE."""
    path = os.path.join(os.path.dirname(__file__), config.SOURCE_FILE)
    df = pd.read_csv(path, index_col="timestamp")
    df = df[["open", "high", "low", "close", "volume"]].copy()
    df.sort_index(inplace=True)
    logger.info(f"Loaded {len(df)} rows from {config.SOURCE_FILE}")
    return df


def compute_ma(df):
    """Calculate moving averages."""
    df["3MA"] = df["close"].rolling(window=config.MA_SHORT).mean()
    df["9EMA"] = df["close"].ewm(span=config.EMA_MID, adjust=False).mean()
    df["18MA"] = df["close"].rolling(window=config.MA_LONG).mean()
    return df


def compute_angles(df):
    """Calculate angles with separate windows for MA_SHORT vs EMA_MID/MA_LONG."""
    # 3MA uses ANGLE_WINDOW_MA_SHORT
    n_short = config.ANGLE_WINDOW_MA_SHORT - 1
    if n_short > 0:
        df["angle_3MA"] = np.degrees(
            np.arctan((df["3MA"] - df["3MA"].shift(n_short)) / n_short)
        )

    # 9EMA and 18MA use ANGLE_WINDOW
    n = config.ANGLE_WINDOW - 1
    if n > 0:
        df["angle_9EMA"] = np.degrees(
            np.arctan((df["9EMA"] - df["9EMA"].shift(n)) / n)
        )
        df["angle_18MA"] = np.degrees(
            np.arctan((df["18MA"] - df["18MA"].shift(n)) / n)
        )
    return df


def compute_signals(df):
    """V / Inverted V based on 3MA angle sign change, placed at actual turn point."""
    df["signal"] = ""
    angle = df["angle_3MA"]
    prev_angle = angle.shift(1)

    # Detect crossover indices
    v_mask = (angle > 0) & (prev_angle <= 0)
    iv_mask = (angle < 0) & (prev_angle >= 0)

    # Shift signal back by (ANGLE_WINDOW_MA_SHORT - 1) to place at actual turn
    shift_back = config.ANGLE_WINDOW_MA_SHORT - 1
    idx_list = df.index.tolist()

    for i in df.index[v_mask]:
        pos = idx_list.index(i)
        actual_pos = max(0, pos - shift_back)
        df.iloc[actual_pos, df.columns.get_loc("signal")] = "V"

    for i in df.index[iv_mask]:
        pos = idx_list.index(i)
        actual_pos = max(0, pos - shift_back)
        df.iloc[actual_pos, df.columns.get_loc("signal")] = "inverted V"

    return df


def compute_distances(df):
    """Price distance from close to each MA."""
    df["dist_to_3MA"] = df["close"] - df["3MA"]
    df["dist_to_9EMA"] = df["close"] - df["9EMA"]
    df["dist_to_18MA"] = df["close"] - df["18MA"]
    return df


def compute_peak_pct_change(df):
    """
    At each V or Inverted V signal, calculate percentage difference
    from 3MA to 9EMA and 3MA to 18MA.
    """
    df["pct_3MA_to_9EMA"] = np.nan
    df["pct_3MA_to_18MA"] = np.nan

    mask = df["signal"].isin(["V", "inverted V"])
    if mask.any():
        df.loc[mask, "pct_3MA_to_9EMA"] = (
            (df.loc[mask, "3MA"] - df.loc[mask, "9EMA"]) / df.loc[mask, "9EMA"] * 100
        )
        df.loc[mask, "pct_3MA_to_18MA"] = (
            (df.loc[mask, "3MA"] - df.loc[mask, "18MA"]) / df.loc[mask, "18MA"] * 100
        )
    return df


def compute_peak_to_cross_angle(df):
    """
    For each V / Inverted V peak, find the next point where 3MA crosses 9EMA,
    then calculate the angle (slope in degrees) of 3MA from peak to that crossover.

    Cross detection: 3MA and 9EMA change relative position (one goes above/below the other).
    """
    df["angle_peak_to_cross"] = np.nan
    df["cross_index"] = ""

    # Detect 3MA-9EMA crossovers: sign change of (3MA - 9EMA)
    diff = df["3MA"] - df["9EMA"]
    cross_sign = np.sign(diff)
    # Crossover where sign changes (ignoring NaN)
    cross_mask = (cross_sign != cross_sign.shift(1)) & cross_sign.notna() & cross_sign.shift(1).notna()

    signal_indices = df.index[df["signal"].isin(["V", "inverted V"])].tolist()
    cross_indices = df.index[cross_mask].tolist()

    if not signal_indices or not cross_indices:
        return df

    # For position-based arithmetic we need integer positions
    idx_list = df.index.tolist()
    pos_map = {idx: pos for pos, idx in enumerate(idx_list)}

    for sig_idx in signal_indices:
        sig_pos = pos_map[sig_idx]
        # Find next crossover AFTER this signal
        next_cross = None
        for c_idx in cross_indices:
            if pos_map[c_idx] > sig_pos:
                next_cross = c_idx
                break

        if next_cross is None:
            continue

        cross_pos = pos_map[next_cross]
        n_bars = cross_pos - sig_pos
        if n_bars <= 0:
            continue

        ma_at_peak = df.loc[sig_idx, "3MA"]
        ma_at_cross = df.loc[next_cross, "3MA"]

        if pd.isna(ma_at_peak) or pd.isna(ma_at_cross):
            continue

        slope = (ma_at_cross - ma_at_peak) / n_bars
        angle_deg = np.degrees(np.arctan(slope))

        df.loc[sig_idx, "angle_peak_to_cross"] = round(angle_deg, 4)
        df.loc[sig_idx, "cross_index"] = next_cross

    return df


def save(df):
    """Save to DEN_FILE."""
    path = os.path.join(os.path.dirname(__file__), config.DEN_FILE)
    df.to_csv(path)
    logger.info(f"Saved {len(df)} rows to {config.DEN_FILE}")


def main():
    df = load_source()
    df = compute_ma(df)
    df = compute_angles(df)
    df = compute_signals(df)
    df = compute_distances(df)
    df = compute_peak_pct_change(df)
    df = compute_peak_to_cross_angle(df)
    save(df)


if __name__ == "__main__":
    main()
