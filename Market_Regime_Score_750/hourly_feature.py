import os
import numpy as np
import pandas as pd
from config import OUTPUT_FOLDER_FOR_1H, SUPERTREND_PERIOD, SUPERTREND_MULTIPLIER


def compute_supertrend(df: pd.DataFrame, period: int, multiplier: float) -> pd.DataFrame:
    df = df.copy()
    hl2 = (df["high"] + df["low"]) / 2

    # ATR via Wilder's smoothing
    tr = pd.concat([
        df["high"] - df["low"],
        (df["high"] - df["close"].shift()).abs(),
        (df["low"] - df["close"].shift()).abs(),
    ], axis=1).max(axis=1)
    atr = tr.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()

    upper_band = hl2 + multiplier * atr
    lower_band = hl2 - multiplier * atr

    supertrend = pd.Series(np.nan, index=df.index)
    direction = pd.Series(np.nan, index=df.index)  # 1 = bullish, -1 = bearish

    for i in range(1, len(df)):
        prev_upper = upper_band.iloc[i - 1]
        prev_lower = lower_band.iloc[i - 1]
        prev_close = df["close"].iloc[i - 1]

        # Adjust bands to prevent widening
        upper_band.iloc[i] = min(upper_band.iloc[i], prev_upper) if prev_close <= prev_upper else upper_band.iloc[i]
        lower_band.iloc[i] = max(lower_band.iloc[i], prev_lower) if prev_close >= prev_lower else lower_band.iloc[i]

        prev_st = supertrend.iloc[i - 1]
        close = df["close"].iloc[i]

        if pd.isna(prev_st) or prev_st == prev_upper:
            if close <= upper_band.iloc[i]:
                supertrend.iloc[i] = upper_band.iloc[i]
                direction.iloc[i] = -1
            else:
                supertrend.iloc[i] = lower_band.iloc[i]
                direction.iloc[i] = 1
        else:
            if close >= lower_band.iloc[i]:
                supertrend.iloc[i] = lower_band.iloc[i]
                direction.iloc[i] = 1
            else:
                supertrend.iloc[i] = upper_band.iloc[i]
                direction.iloc[i] = -1

    df["supertrend"] = supertrend
    df["supertrend_direction"] = direction  # 1=bullish, -1=bearish
    return df


def compute_hourly_features(symbols: list[str]) -> None:
    for symbol in symbols:
        csv_path = os.path.join(OUTPUT_FOLDER_FOR_1H, f"{symbol}.csv")
        if not os.path.exists(csv_path):
            print(f"[hourly_feature] Skipping {symbol}: file not found")
            continue

        try:
            df = pd.read_csv(csv_path, index_col=0, parse_dates=True)
            df.columns = [c.lower() for c in df.columns]

            df = compute_supertrend(df, SUPERTREND_PERIOD, SUPERTREND_MULTIPLIER)
            df.to_csv(csv_path)
            print(f"[hourly_feature] SuperTrend added for {symbol}")

        except Exception as exc:
            print(f"[hourly_feature] ERROR for {symbol}: {exc}")
