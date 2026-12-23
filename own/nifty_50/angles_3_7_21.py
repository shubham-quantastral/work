"""
Compute 3MA / 7MA / 21MA (simple moving averages) and their slope angle
(degrees) over a 2-candle lookback, saved to CSV (date + angles only).
"""

import os
import json
import numpy as np
import pandas as pd

import config

DATA_PATH = os.path.join(os.path.dirname(__file__), config.CROSS37_DATA_FILE)
OUT_PATH  = os.path.join(os.path.dirname(__file__), "nifty_50_2_angles.csv")

MA_PERIODS     = [3, 7, 21]
ANGLE_LOOKBACK = 2   # candles


def load_data():
    with open(DATA_PATH) as f:
        raw = json.load(f)
    df = pd.DataFrame(raw, columns=["timestamp", "open", "high", "low", "close", "volume", "oi"])
    df["timestamp"] = pd.to_datetime(df["timestamp"]).dt.tz_localize(None)
    df.sort_values("timestamp", inplace=True)
    df.reset_index(drop=True, inplace=True)
    return df


def add_angles(df):
    n = ANGLE_LOOKBACK
    for p in MA_PERIODS:
        ma = df["close"].rolling(p).mean()
        df[f"angle_{p}MA"] = np.degrees(np.arctan((ma - ma.shift(n)) / n))
    return df


def main():
    print(f"Loading data from {DATA_PATH} ...")
    df = load_data()
    df = add_angles(df)

    cols = ["timestamp"] + [f"angle_{p}MA" for p in MA_PERIODS]

    df[cols].to_csv(OUT_PATH, index=False)
    print(f"Loaded {len(df)} rows | {df['timestamp'].iloc[0]} -> {df['timestamp'].iloc[-1]}")
    print(f"Saved -> {OUT_PATH}")


if __name__ == "__main__":
    main()
