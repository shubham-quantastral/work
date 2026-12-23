import numpy as np
import pandas as pd

import config


def _pct_above_sma(close_pivot: pd.DataFrame, liquidity_mask: pd.DataFrame, window: int) -> pd.Series:
    sma = close_pivot.rolling(window, min_periods=window).mean()
    valid = close_pivot.notna() & sma.notna() & liquidity_mask
    above = ((close_pivot > sma) & valid).sum(axis=1)
    return above.div(valid.sum(axis=1).replace(0, np.nan)) * 100


def _raw_features(close_pivot: pd.DataFrame, liquidity_mask: pd.DataFrame) -> pd.DataFrame:
    """70/30 spec Section 8: the five daily breadth features, computed on close over the
    point-in-time top-750 liquid universe. Moving averages / 52w highs use each stock's full
    price history; only the head-count is restricted to that day's liquid members."""
    daily_return = close_pivot.pct_change(fill_method=None)

    up_thrust = ((daily_return > config.MBE_BURST_RETURN_PCT) & liquidity_mask).sum(axis=1)
    down_thrust = ((daily_return < -config.MBE_BURST_RETURN_PCT) & liquidity_mask).sum(axis=1)
    thrust_ratio = up_thrust.div(down_thrust.replace(0, 1)) * 100

    lookback = config.MBE_HIGH_LOW_LOOKBACK_DAYS
    rolling_high = close_pivot.rolling(lookback, min_periods=lookback).max()
    rolling_low = close_pivot.rolling(lookback, min_periods=lookback).min()
    new_highs = ((close_pivot >= rolling_high) & liquidity_mask).sum(axis=1)
    new_lows = ((close_pivot <= rolling_low) & liquidity_mask).sum(axis=1)

    return pd.DataFrame({
        "pct_above_20dma": _pct_above_sma(close_pivot, liquidity_mask, 20),
        "pct_above_50dma": _pct_above_sma(close_pivot, liquidity_mask, 50),
        "pct_above_200dma": _pct_above_sma(close_pivot, liquidity_mask, 200),
        "thrust_ratio": thrust_ratio,
        "net_highs_lows": new_highs - new_lows,
    })


def _zscore(series: pd.Series) -> pd.Series:
    window = config.MBE_ZSCORE_LOOKBACK_DAYS
    mean = series.rolling(window).mean()
    std = series.rolling(window).std()
    return ((series - mean) / std).clip(-config.MBE_ZSCORE_CLIP, config.MBE_ZSCORE_CLIP)


def _composite_score(raw: pd.DataFrame) -> pd.Series:
    """Five features -> each to its own trailing-year z-score -> average -> 10-day EMA."""
    z_features = pd.DataFrame({
        "pct_above_20dma": _zscore(raw["pct_above_20dma"]),
        "pct_above_50dma": _zscore(raw["pct_above_50dma"]),
        "pct_above_200dma": _zscore(raw["pct_above_200dma"]),
        "log_thrust": _zscore(np.log(raw["thrust_ratio"].clip(lower=1e-6))),
        "net_highs_lows": _zscore(raw["net_highs_lows"]),
    })
    raw_score = z_features.mean(axis=1)
    return raw_score.ewm(span=config.MBE_SMOOTH_SPAN, adjust=False).mean()


def _hysteresis_exposure(score: pd.Series) -> pd.Series:
    """Daily exposure dial decided off YESTERDAY's score: drop to MBE_DERISK_EXPOSURE when
    score <= -0.5, re-deploy to 1.0x only once score > -0.2; held in between (dead-band).
    Absent a signal (warmup), fully invested."""
    lagged = score.shift(1).to_numpy()
    exposure = np.empty(len(lagged))
    state = "full"
    for i, value in enumerate(lagged):
        if np.isnan(value):
            exposure[i] = 1.0
            continue
        if state == "full" and value <= config.MBE_RISK_OFF_THRESHOLD:
            state = "half"
        elif state == "half" and value > config.MBE_REENTRY_THRESHOLD:
            state = "full"
        exposure[i] = 1.0 if state == "full" else config.MBE_DERISK_EXPOSURE
    return pd.Series(exposure, index=score.index, name="exposure")


def compute_mbe(close_pivot: pd.DataFrame, liquidity_mask: pd.DataFrame) -> pd.DataFrame:
    """MBE breadth score, SAS display scale and the resulting daily target exposure (already
    lagged one day). With MBE_ENABLED = False the exposure is pinned at 1.0 (ungated variant)."""
    raw = _raw_features(close_pivot, liquidity_mask)
    mbe_score = _composite_score(raw)
    sas = (50 + mbe_score * 20).clip(0, 100)
    exposure = _hysteresis_exposure(mbe_score) if config.MBE_ENABLED else pd.Series(1.0, index=mbe_score.index)

    return pd.concat([raw, pd.DataFrame({"mbe_score": mbe_score, "sas": sas, "exposure": exposure})], axis=1)
