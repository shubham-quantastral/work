"""Pure per-symbol feature computation. No I/O."""
import pandas as pd

from usa_feature_calc import config


def compute_symbol_features(df: pd.DataFrame) -> pd.DataFrame:
    """`df` must have date-sorted columns: date, open, high, low, close, volume.
    Returns a new date-indexed DataFrame of derived columns, float32 where numeric.
    """
    out = pd.DataFrame(index=df.index)
    out["date"] = df["date"].values
    close = df["close"].astype("float64")
    volume = df["volume"].astype("float64")

    out["close"] = close.astype("float32")
    out["ret"] = close.pct_change().astype("float32")

    skip = config.MOM_12_1_SKIP_DAYS
    look = config.MOM_12_1_LOOKBACK_DAYS
    shifted = close.shift(skip)
    out["mom_12_1"] = (shifted / close.shift(look) - 1.0).astype("float32")

    look6 = config.MOM_6_LOOKBACK_DAYS
    out["mom_6"] = (close / close.shift(look6) - 1.0).astype("float32")

    # `close > ma` silently evaluates to False (not NaN) when `ma` is NaN,
    # so a stock still inside its warm-up window (< w days of history) would
    # otherwise read as a confirmed "below its MA" instead of undefined --
    # `.where(ma.notna())` masks those rows back to NaN so breadth
    # aggregation can correctly exclude them rather than silently counting
    # them as a negative reading.
    for w in config.MA_WINDOWS:
        ma = close.rolling(w, min_periods=w).mean()
        out[f"above_ma_{w}"] = (close > ma).where(ma.notna()).astype("float32")

    hl_win = config.NEW_HIGH_LOW_WINDOW_DAYS
    rolling_max = close.rolling(hl_win, min_periods=hl_win).max()
    rolling_min = close.rolling(hl_win, min_periods=hl_win).min()
    out["is_new_high"] = (close >= rolling_max).where(rolling_max.notna()).astype("float32")
    out["is_new_low"] = (close <= rolling_min).where(rolling_min.notna()).astype("float32")

    thresh = config.MASTER_MOVE_THRESHOLD
    ret = out["ret"].astype("float64")
    out["big_move_up"] = (ret > thresh).where(ret.notna()).astype("float32")
    out["big_move_down"] = (ret < -thresh).where(ret.notna()).astype("float32")

    turnover = close * volume
    out["turnover_ma"] = turnover.rolling(
        config.TURNOVER_MA_WINDOW, min_periods=config.TURNOVER_MA_WINDOW
    ).mean().astype("float32")

    return out
