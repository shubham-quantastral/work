"""
Backtest: 3MA / 7MA crossover, long-only.

Runs the same cross twice — once raw, once gated by an angle filter on the
fast MA at the cross bar — so the two can be compared directly:
  RAW    : enter on every 3MA-crosses-above-7MA
  FILTER : enter only if angle_fast (1-bar slope of 3MA, in degrees) at the
           cross bar is >= config.CROSS37_ANGLE_MIN

Entry : next candle's open, after an accepted UP cross
Exit  : close of the candle where 3MA crosses back below 7MA
"""

import os
import json
import numpy as np
import pandas as pd

import config

DATA_PATH = os.path.join(os.path.dirname(__file__), config.CROSS37_DATA_FILE)
LOG_PATH  = os.path.join(os.path.dirname(__file__), "trade_log_3_7.csv")

FAST = config.CROSS37_MA_FAST
SLOW = config.CROSS37_MA_SLOW
FAST_COL = f"{FAST}MA"
SLOW_COL = f"{SLOW}MA"


def load_data():
    with open(DATA_PATH) as f:
        raw = json.load(f)
    df = pd.DataFrame(raw, columns=["timestamp", "open", "high", "low", "close", "volume", "oi"])
    df["timestamp"] = pd.to_datetime(df["timestamp"]).dt.tz_localize(None)
    df.sort_values("timestamp", inplace=True)
    df.reset_index(drop=True, inplace=True)
    return df


def add_indicators(df):
    df[FAST_COL] = df["close"].rolling(FAST).mean()
    df[SLOW_COL] = df["close"].rolling(SLOW).mean()

    df["angle_fast"] = np.degrees(np.arctan(df[FAST_COL] - df[FAST_COL].shift(1)))

    diff  = df[FAST_COL] - df[SLOW_COL]
    sign  = np.sign(diff)
    prev  = sign.shift(1)
    valid = sign.notna() & prev.notna()

    df["cross"] = ""
    df.loc[(sign > 0) & (prev <= 0) & valid, "cross"] = "UP"
    df.loc[(sign < 0) & (prev >= 0) & valid, "cross"] = "DOWN"
    return df


def run_backtest(df, angle_min=None):
    trades        = []
    state         = "FLAT"
    pending_entry = False
    entry_price = entry_time = entry_bar = None

    for i, row in df.iterrows():
        if pending_entry:
            entry_price   = row["open"]
            entry_time    = row["timestamp"]
            entry_bar     = i
            state         = "LONG"
            pending_entry = False
            continue

        if state == "FLAT":
            if row["cross"] == "UP" and i + 1 < len(df):
                passes = (
                    angle_min is None or
                    (not pd.isna(row["angle_fast"]) and row["angle_fast"] >= angle_min)
                )
                if passes:
                    pending_entry = True

        elif state == "LONG":
            if row["cross"] == "DOWN":
                exit_price = row["close"]
                pnl        = exit_price - entry_price
                trades.append({
                    "entry_time"   : entry_time,
                    "entry_price"  : round(entry_price, 2),
                    "exit_time"    : row["timestamp"],
                    "exit_price"   : round(exit_price, 2),
                    "pnl"          : round(pnl, 2),
                    "pnl_pct"      : round(pnl / entry_price * 100, 4),
                    "duration_bars": i - entry_bar,
                })
                state       = "FLAT"
                entry_price = entry_time = entry_bar = None

    return pd.DataFrame(trades)


def print_summary(label, trades, total_up_crosses, accepted_up_crosses):
    print("\n" + "=" * 54)
    print(f"  {label}")
    print("=" * 54)
    print(f"  UP crosses total    : {total_up_crosses}")
    print(f"  UP crosses accepted : {accepted_up_crosses}  "
          f"({100 * accepted_up_crosses / total_up_crosses:.1f}%)" if total_up_crosses else "")

    if trades.empty:
        print("  No trades taken.")
        print("=" * 54)
        return

    wins   = trades[trades["pnl"] > 0]
    losses = trades[trades["pnl"] <= 0]
    print(f"  Total trades   : {len(trades)}")
    print(f"  Winners        : {len(wins)}  ({100*len(wins)/len(trades):.1f}%)")
    print(f"  Losers         : {len(losses)}  ({100*len(losses)/len(trades):.1f}%)")
    print(f"  Total PnL      : {trades['pnl'].sum():.2f} pts")
    print(f"  Avg PnL/trade  : {trades['pnl'].mean():.2f} pts")
    print(f"  Avg winner     : {wins['pnl'].mean():.2f} pts" if not wins.empty else "  Avg winner     : —")
    print(f"  Avg loser      : {losses['pnl'].mean():.2f} pts" if not losses.empty else "  Avg loser      : —")
    print(f"  Avg duration   : {trades['duration_bars'].mean():.0f} bars")
    print("=" * 54)


def main():
    print(f"Loading data from {DATA_PATH} ...")
    df = load_data()
    df = add_indicators(df)
    print(f"Loaded {len(df)} rows | {df['timestamp'].iloc[0]} -> {df['timestamp'].iloc[-1]}")

    total_up = (df["cross"] == "UP").sum()
    accepted_up = (
        (df["cross"] == "UP") &
        df["angle_fast"].notna() &
        (df["angle_fast"] >= config.CROSS37_ANGLE_MIN)
    ).sum()

    raw_trades    = run_backtest(df, angle_min=None)
    filter_trades = run_backtest(df, angle_min=config.CROSS37_ANGLE_MIN)

    print_summary("RAW (no angle filter)", raw_trades, total_up, total_up)
    print_summary(f"FILTERED (angle_fast >= {config.CROSS37_ANGLE_MIN})",
                  filter_trades, total_up, accepted_up)

    filter_trades.to_csv(LOG_PATH, index=False)
    print(f"\nFiltered trade log saved -> {LOG_PATH}")


if __name__ == "__main__":
    main()
