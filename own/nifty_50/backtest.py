"""
Backtest: V-signal long strategy on 15-sec Nifty data.

Entry flow:
  1. Detect V signal at candle[i]
  2. At candle[i]: pct_3MA_from_9EMA <= BT_V_PCT_3MA_9EMA_MAX  (3MA well below 9EMA)
                   pct_18MA_from_9EMA >= BT_V_PCT_18MA_9EMA_MIN (18MA above 9EMA)
  3. On subsequent candles: angle_3MA >= BT_ENTRY_ANGLE_MIN
                             BT_ENTRY_PCT_3MA_MIN <= pct_3MA_from_9EMA <= BT_ENTRY_PCT_3MA_MAX
  4. Enter LONG at next candle's open

Stop loss : 3MA value at the V candle
Exit      : angle_3MA <= BT_EXIT_ANGLE_MAX  OR  3MA crosses below 9EMA
"""

import os
import pandas as pd

import config

DATA_PATH = os.path.join(os.path.dirname(__file__), config.DEN_FILE)
LOG_PATH  = os.path.join(os.path.dirname(__file__), "trade_log.csv")


def load_data():
    df = pd.read_csv(DATA_PATH)
    ts = pd.to_datetime(df["timestamp"])
    # Strip timezone suffix, keep the IST wall-clock value as naive datetime
    if ts.dt.tz is not None:
        ts = ts.dt.tz_localize(None)
    df["timestamp"] = ts
    for col in ("signal", "cross_3MA_9EMA", "cross_3MA_18MA", "cross_9EMA_18MA"):
        if col in df.columns:
            df[col] = df[col].fillna("")
    df.sort_values("timestamp", inplace=True)
    df.reset_index(drop=True, inplace=True)
    return df


def _v_conditions_met(p3_9, p18_9, angle_18ma):
    return (
        p3_9  <= config.BT_V_PCT_3MA_9EMA_MAX and
        not pd.isna(p18_9) and p18_9 >= config.BT_V_PCT_18MA_9EMA_MIN and
        not pd.isna(angle_18ma) and angle_18ma > config.BT_V_ANGLE_18MA_MIN
    )


def run_backtest(df):
    trades        = []
    state         = "FLAT"   # FLAT | SETUP | LONG
    v_idx         = None     # row index of V candle (Case 1 only)
    sl            = None     # stop-loss price
    entry_price   = None
    entry_time    = None
    entry_bar     = None
    entry_case    = None     # "CASE1" or "CASE2"
    pending_entry = False
    pending_case  = None

    for i, row in df.iterrows():
        angle_3ma  = row.get("angle_3MA")
        angle_9ema = row.get("angle_9EMA")
        angle_18ma = row.get("angle_18MA")
        p3_9       = row.get("pct_3MA_from_9EMA")
        p18_9      = row.get("pct_18MA_from_9EMA")

        if pd.isna(angle_3ma) or pd.isna(p3_9):
            continue

        # ── Execute pending entry at this bar's open ──────────────────────────
        if pending_entry:
            entry_price   = row["open"]
            entry_time    = row["timestamp"]
            entry_bar     = i
            entry_case    = pending_case
            state         = "LONG"
            pending_entry = False
            pending_case  = None
            continue

        # ── FLAT: Case 1 (V signal) or Case 2 (all angles rising) ────────────
        if state == "FLAT":
            # Case 1 — V signal
            if row["signal"] == "V" and _v_conditions_met(p3_9, p18_9, angle_18ma):
                state = "SETUP"
                v_idx = i
                sl    = float(row["3MA"])

            # Case 2 — all three MAs rising above threshold + bullish alignment
            elif (not pd.isna(angle_9ema) and not pd.isna(angle_18ma) and
                  angle_3ma  > config.BT_C2_ANGLE_3MA_MIN and
                  angle_9ema > config.BT_C2_ANGLE_9EMA_MIN and
                  angle_18ma > config.BT_C2_ANGLE_18MA_MIN and
                  row["3MA"] > row["9EMA"] > row["18MA"] and
                  i + 1 < len(df)):
                pending_entry = True
                pending_case  = "CASE2"
                sl            = float(row["3MA"])
                v_idx         = i

        # ── SETUP (Case 1): wait for angle + proximity entry condition ────────
        elif state == "SETUP":
            if (row["signal"] == "inverted V" or
                    row["cross_3MA_9EMA"] == "3MA↓9EMA"):
                state = "FLAT"
                v_idx = None
                sl    = None
                if row["signal"] == "V" and _v_conditions_met(p3_9, p18_9, angle_18ma):
                    state = "SETUP"
                    v_idx = i
                    sl    = float(row["3MA"])
                continue

            if (angle_3ma >= config.BT_ENTRY_ANGLE_MIN and
                    config.BT_ENTRY_PCT_3MA_MIN <= p3_9 <= config.BT_ENTRY_PCT_3MA_MAX and
                    i + 1 < len(df)):
                pending_entry = True
                pending_case  = "CASE1"

        # ── LONG: check stop-loss and exit signals ────────────────────────────
        elif state == "LONG":
            exit_price  = None
            exit_reason = None

            if row["open"] <= sl:
                exit_price  = row["open"]
                exit_reason = "SL_GAP"
            elif row["low"] <= sl:
                exit_price  = sl
                exit_reason = "SL"
            elif angle_3ma <= config.BT_EXIT_ANGLE_MAX:
                exit_price  = row["close"]
                exit_reason = "ANGLE_EXIT"
            elif row.get("cross_3MA_9EMA") == "3MA↓9EMA":
                exit_price  = row["close"]
                exit_reason = "CROSS_EXIT"

            if exit_price is not None:
                pnl     = exit_price - entry_price
                pnl_pct = pnl / entry_price * 100

                fmt = lambda t: pd.Timestamp(t).strftime("%Y-%m-%d %H:%M:%S")
                trades.append({
                    "trade_id"     : len(trades) + 1,
                    "entry_case"   : entry_case,
                    "v_time"       : fmt(df.loc[v_idx, "timestamp"]),
                    "entry_time"   : fmt(entry_time),
                    "entry_price"  : round(entry_price, 2),
                    "sl"           : round(sl, 2),
                    "exit_time"    : fmt(row["timestamp"]),
                    "exit_price"   : round(exit_price, 2),
                    "pnl"          : round(pnl, 2),
                    "pnl_pct"      : round(pnl_pct, 4),
                    "exit_reason"  : exit_reason,
                    "duration_bars": i - entry_bar,
                })

                state       = "FLAT"
                v_idx       = None
                sl          = None
                entry_price = None
                entry_time  = None
                entry_bar   = None

    return pd.DataFrame(trades)


def print_summary(trades):
    if trades.empty:
        print("No trades taken.")
        return

    wins   = trades[trades["pnl"] > 0]
    losses = trades[trades["pnl"] <= 0]

    print("\n" + "=" * 54)
    print(f"  BACKTEST SUMMARY")
    print("=" * 54)
    print(f"  Total trades   : {len(trades)}")
    print(f"  Winners        : {len(wins)}  ({100*len(wins)/len(trades):.1f}%)")
    print(f"  Losers         : {len(losses)}  ({100*len(losses)/len(trades):.1f}%)")
    print(f"  Total PnL      : {trades['pnl'].sum():.2f} pts")
    print(f"  Avg PnL/trade  : {trades['pnl'].mean():.2f} pts")
    print(f"  Avg winner     : {wins['pnl'].mean():.2f} pts" if not wins.empty else "  Avg winner     : —")
    print(f"  Avg loser      : {losses['pnl'].mean():.2f} pts" if not losses.empty else "  Avg loser      : —")
    print(f"  Best trade     : {trades['pnl'].max():.2f} pts")
    print(f"  Worst trade    : {trades['pnl'].min():.2f} pts")
    print(f"  Avg duration   : {trades['duration_bars'].mean():.0f} bars")
    print("-" * 54)
    print(f"  Exit breakdown:")
    for reason, count in trades["exit_reason"].value_counts().items():
        print(f"    {reason:<16}: {count}")
    print(f"  Case breakdown:")
    for case, count in trades["entry_case"].value_counts().items():
        case_pnl = trades[trades["entry_case"] == case]["pnl"].sum()
        print(f"    {case:<16}: {count} trades  |  {case_pnl:+.2f} pts")
    print("=" * 54)


def print_trades(trades):
    if trades.empty:
        return
    print(f"\n{'ID':>3}  {'Case':<6}  {'Entry Time':<21} {'Entry':>8}  {'Exit Time':<21} {'Exit':>8}  "
          f"{'PnL':>7}  {'PnL%':>8}  {'SL':>8}  {'Reason'}")
    print("-" * 125)
    for _, t in trades.iterrows():
        pnl_str = f"{t['pnl']:+.2f}"
        print(f"{int(t['trade_id']):>3}  {str(t['entry_case']):<6}  {str(t['entry_time']):<21} {t['entry_price']:>8.2f}  "
              f"{str(t['exit_time']):<21} {t['exit_price']:>8.2f}  "
              f"{pnl_str:>7}  {t['pnl_pct']:>+.4f}%  {t['sl']:>8.2f}  {t['exit_reason']}")


def main():
    print(f"Loading data from {DATA_PATH} ...")
    df = load_data()
    print(f"Loaded {len(df)} rows | Date range: {df['timestamp'].iloc[0]} → {df['timestamp'].iloc[-1]}")

    trades = run_backtest(df)

    print_trades(trades)
    print_summary(trades)

    trades.to_csv(LOG_PATH, index=False)
    print(f"\nTrade log saved → {LOG_PATH}")


if __name__ == "__main__":
    main()
