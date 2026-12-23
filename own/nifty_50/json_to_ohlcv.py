import json
import numpy as np
import pandas as pd

# ── Parameters (from config.py) ───────────────────────────────────────────────
MA_SHORT = 3
EMA_MID = 9
MA_LONG = 18
ANGLE_WINDOW = 3
ANGLE_WINDOW_MA_SHORT = 2

# ── Load raw JSON ─────────────────────────────────────────────────────────────
with open("nifty_50.json") as f:
    raw = json.load(f)

df = pd.DataFrame(raw, columns=["timestamp", "open", "high", "low", "close", "volume", "oi"])
df = df[["timestamp", "open", "high", "low", "close", "volume"]].copy()
df.sort_values("timestamp", inplace=True)
df.reset_index(drop=True, inplace=True)

# ── Moving averages ───────────────────────────────────────────────────────────
df["3MA"] = df["close"].rolling(window=MA_SHORT).mean()
df["9EMA"] = df["close"].ewm(span=EMA_MID, adjust=False).mean()
df["18MA"] = df["close"].rolling(window=MA_LONG).mean()

# ── Angles ────────────────────────────────────────────────────────────────────
n_short = ANGLE_WINDOW_MA_SHORT - 1
if n_short > 0:
    df["angle_3MA"] = np.degrees(
        np.arctan((df["3MA"] - df["3MA"].shift(n_short)) / n_short)
    )

n = ANGLE_WINDOW - 1
if n > 0:
    df["angle_9EMA"] = np.degrees(
        np.arctan((df["9EMA"] - df["9EMA"].shift(n)) / n)
    )
    df["angle_18MA"] = np.degrees(
        np.arctan((df["18MA"] - df["18MA"].shift(n)) / n)
    )

# ── V / Inverted V signals ────────────────────────────────────────────────────
df["signal"] = ""
angle = df["angle_3MA"]
prev_angle = angle.shift(1)

v_mask = (angle > 0) & (prev_angle <= 0)
iv_mask = (angle < 0) & (prev_angle >= 0)

shift_back = ANGLE_WINDOW_MA_SHORT - 1
for i in df.index[v_mask]:
    actual = max(0, i - shift_back)
    df.at[actual, "signal"] = "V"
for i in df.index[iv_mask]:
    actual = max(0, i - shift_back)
    df.at[actual, "signal"] = "inverted V"

# ── % change from 3MA to 9EMA / 18MA at signal candles ───────────────────────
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

# ── % distance of 3MA and 18MA from 9EMA (every row, +ve = above, -ve = below) ─
df["pct_3MA_from_9EMA"] = (df["3MA"] - df["9EMA"]) / df["9EMA"] * 100
df["pct_18MA_from_9EMA"] = (df["18MA"] - df["9EMA"]) / df["9EMA"] * 100

# ── % price distance from 18MA (+ve = close above, -ve = close below) ────────
df["pct_price_from_18MA"] = (df["close"] - df["18MA"]) / df["18MA"] * 100

# ── Normalised distances from 9EMA ────────────────────────────────────────────
# d1 = |9EMA - 3MA|,  d2 = |9EMA - 18MA|
# norm_3MA  = d1 / (d1 + d2)   → share of 3MA distance in total spread
# norm_18MA = d2 / (d1 + d2)   → share of 18MA distance in total spread
# diff      = norm_3MA - norm_18MA
_d1 = (df["9EMA"] - df["3MA"]).abs()
_d2 = (df["9EMA"] - df["18MA"]).abs()
_total = _d1 + _d2
df["norm_dist_3MA"]  = (_d1 / _total).where(_total != 0)
df["norm_dist_18MA"] = (_d2 / _total).where(_total != 0)
df["norm_dist_diff"] = df["norm_dist_3MA"] - df["norm_dist_18MA"]

# ── Angle from peak to next 3MA/9EMA crossover ───────────────────────────────
df["angle_peak_to_cross"] = np.nan
df["cross_index"] = ""

diff = df["3MA"] - df["9EMA"]
cross_sign = np.sign(diff)
cross_mask = (
    (cross_sign != cross_sign.shift(1))
    & cross_sign.notna()
    & cross_sign.shift(1).notna()
)

signal_indices = df.index[df["signal"].isin(["V", "inverted V"])].tolist()
cross_indices = df.index[cross_mask].tolist()

for sig_pos in signal_indices:
    next_cross = next((c for c in cross_indices if c > sig_pos), None)
    if next_cross is None:
        continue

    n_bars = next_cross - sig_pos
    ma_at_peak = df.at[sig_pos, "3MA"]
    ma_at_cross = df.at[next_cross, "3MA"]

    if pd.isna(ma_at_peak) or pd.isna(ma_at_cross) or n_bars <= 0:
        continue

    slope = (ma_at_cross - ma_at_peak) / n_bars
    df.at[sig_pos, "angle_peak_to_cross"] = round(np.degrees(np.arctan(slope)), 4)
    df.at[sig_pos, "cross_index"] = df.at[next_cross, "timestamp"]

# ── MA Crossovers ─────────────────────────────────────────────────────────────
def ma_cross_col(a, b, name_a, name_b):
    diff = a - b
    sign = np.sign(diff)
    prev = sign.shift(1)
    valid = sign.notna() & prev.notna()
    col = pd.Series("", index=df.index)
    col[(sign > 0) & (prev <= 0) & valid] = f"{name_a}↑{name_b}"
    col[(sign < 0) & (prev >= 0) & valid] = f"{name_a}↓{name_b}"
    return col

df["cross_3MA_9EMA"]  = ma_cross_col(df["3MA"], df["9EMA"],  "3MA", "9EMA")
df["cross_3MA_18MA"]  = ma_cross_col(df["3MA"], df["18MA"],  "3MA", "18MA")
df["cross_9EMA_18MA"] = ma_cross_col(df["9EMA"], df["18MA"], "9EMA", "18MA")

# ── Save ──────────────────────────────────────────────────────────────────────
df.to_csv("nifty_50_ohlcv.csv", index=False)
print(f"Written {len(df)} rows to nifty_50_ohlcv.csv")
