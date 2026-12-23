import pandas as pd

import config


def add_indicators(df: pd.DataFrame) -> pd.DataFrame:
    """Add fast/slow SMAs, momentum strength and the golden-cross signal, per symbol."""
    df = df.sort_values(["underlying", "date"]).copy()
    g = df.groupby("underlying", group_keys=False)["close"]

    df["sma_fast"] = g.transform(
        lambda s: s.rolling(config.FAST_MA_PERIOD, min_periods=config.FAST_MA_PERIOD).mean()
    )
    df["sma_slow"] = g.transform(
        lambda s: s.rolling(config.SLOW_MA_PERIOD, min_periods=config.SLOW_MA_PERIOD).mean()
    )

    prev_fast = df.groupby("underlying")["sma_fast"].shift(1)
    prev_slow = df.groupby("underlying")["sma_slow"].shift(1)
    df["golden_cross"] = ((prev_fast <= prev_slow) & (df["sma_fast"] > df["sma_slow"])).fillna(False)

    df["strength"] = (df["sma_fast"] / df["sma_slow"]) - 1.0

    df["avg_volume_20"] = df.groupby("underlying", group_keys=False)["volume"].transform(
        lambda s: s.rolling(20, min_periods=1).mean()
    )

    return df
