import pandas as pd
from config import (MRS_LOWER, MRS_UPPER, SHORT_DELTA, LONG_DELTA, OUTPUT_CSV,
                    S4_RECOVERY_MULTIPLIER, S4_MA_GAP_THRESHOLD,
                    S67_ROLLING_DAYS, S6_LOW_THRESHOLD, S6_ENTRY_CROSS, S6_EXIT_CROSS,
                    S7_HIGH_THRESHOLD, S7_ENTRY_CROSS, S7_EXIT_CROSS)


def _build_strategy_label(row) -> str:
    if not row["delta_neutral_active"]:
        return "No Strategy"
    return (
        f"Sell {SHORT_DELTA:.2f}Δ Call + Put | "
        f"Buy {LONG_DELTA:.2f}Δ Call + Put"
    )


def _strategy_2(df: pd.DataFrame) -> pd.Series:
    above = df["mrs_5ma_20ma"] > df["mrs_5ma_50ma"]
    crossed_down = above.shift(1).fillna(False) & ~above
    crossed_up   = ~above.shift(1).fillna(False) & above

    put_signal  = crossed_down & (df["mrs_5ma_20ma"] > 68)
    call_signal = crossed_up   & (df["mrs_5ma_20ma"] < 35)

    index_map = {"bankbees_mrs": "BANKBEES", "midcap_mrs": "MIDCAP", "niftybees_mrs": "NIFTYBEES"}

    def label(row):
        if row["_put"]:
            col = row[["bankbees_mrs", "midcap_mrs", "niftybees_mrs"]].idxmin()
            return f"Buy 0.30Δ PUT on {index_map[col]}"
        if row["_call"]:
            col = row[["bankbees_mrs", "midcap_mrs", "niftybees_mrs"]].idxmax()
            return f"Buy 0.30Δ CALL on {index_map[col]}"
        return "No Signal"

    df = df.copy()
    df["_put"]  = put_signal
    df["_call"] = call_signal
    signals   = df.apply(label, axis=1)
    crossover = pd.Series("", index=df.index)
    crossover[crossed_down] = "Cross Down"
    crossover[crossed_up]   = "Cross Up"
    return signals, crossover


def _strategy_3(df: pd.DataFrame) -> tuple:
    mrs = df["mrs_5ma"]

    # Consecutive periods where mrs_5ma < 50 (streak resets to 0 when >= 50)
    below = mrs < 50
    streak = pd.Series(0, index=df.index, dtype=int)
    for i in range(len(df)):
        if pd.isna(mrs.iloc[i]):
            streak.iloc[i] = 0
        elif below.iloc[i]:
            streak.iloc[i] = (streak.iloc[i - 1] + 1) if i > 0 else 1
        else:
            streak.iloc[i] = 0

    # Expanding percentile rank: where does this streak sit vs all history so far?
    streak_pct = streak.expanding().rank(pct=True) * 100

    signal = ((streak_pct > 80) & (mrs > 45)).map({True: "Buy", False: "No Signal"})

    return streak, streak_pct.round(2), signal


def _strategy_4(df: pd.DataFrame) -> pd.Series:
    low_30 = df["mrs_5ma"].rolling(30).min()

    cond1 = low_30 < 20
    cond2 = (df["mrs_5ma"] - low_30) > (S4_RECOVERY_MULTIPLIER * low_30)
    cond3 = (df["mrs_5ma"] - df["mrs_5ma_50ma"]).abs() > S4_MA_GAP_THRESHOLD

    signal = (cond1 & cond2 & cond3).map({True: "Buy", False: "No Signal"})
    return low_30.round(2), signal


def _strategy_5(df: pd.DataFrame) -> pd.Series:
    return (df["mrs_5ma_50ma"] < 50).map({True: "Implement LEAPS", False: "No Signal"})


def _strategy_6_7(df: pd.DataFrame) -> tuple:
    ma = df["avg_mrs_50ma"]
    prev_ma = ma.shift(1)
    rolling_window = f"{S67_ROLLING_DAYS}D"

    # Time-based 33-day rolling high/low (needs datetime index)
    ma_indexed = ma.copy()
    ma_indexed.index = df["date"]
    rolling_low  = ma_indexed.rolling(rolling_window).min().values
    rolling_high = ma_indexed.rolling(rolling_window).max().values

    # Strategy 6: crosses above entry level
    s6_cross_enter = (prev_ma < S6_ENTRY_CROSS) & (ma >= S6_ENTRY_CROSS)
    s6_cross_exit  = (prev_ma >= S6_EXIT_CROSS)  & (ma <  S6_EXIT_CROSS)
    s6_entry = s6_cross_enter & (pd.Series(rolling_low, index=df.index) > S6_LOW_THRESHOLD)

    # Strategy 7: crosses below entry level
    s7_cross_enter = (prev_ma > S7_ENTRY_CROSS) & (ma <= S7_ENTRY_CROSS)
    s7_cross_exit  = (prev_ma <= S7_EXIT_CROSS)  & (ma >  S7_EXIT_CROSS)
    s7_entry = s7_cross_enter & (pd.Series(rolling_high, index=df.index) < S7_HIGH_THRESHOLD)

    s6 = pd.Series("", index=df.index)
    s7 = pd.Series("", index=df.index)
    in_s6 = in_s7 = False

    for i in range(len(df)):
        if not in_s6:
            if s6_entry.iloc[i]:
                s6.iloc[i] = "Enter LEAPS"
                in_s6 = True
        else:
            if s6_cross_exit.iloc[i]:
                s6.iloc[i] = "Exit"
                in_s6 = False
            else:
                s6.iloc[i] = "Active"

        if not in_s7:
            if s7_entry.iloc[i]:
                s7.iloc[i] = "Enter LEAPS 2"
                in_s7 = True
        else:
            if s7_cross_exit.iloc[i]:
                s7.iloc[i] = "Exit"
                in_s7 = False
            else:
                s7.iloc[i] = "Active"

    return pd.Series(rolling_low, index=df.index).round(2), \
           pd.Series(rolling_high, index=df.index).round(2), \
           s6, s7


def calculate_strategy(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()

    df["mrs_5ma"]       = df["avg_mrs"].rolling(5).mean()
    df["mrs_5ma_20ma"]  = df["mrs_5ma"].rolling(20).mean()
    df["mrs_5ma_50ma"]  = df["mrs_5ma"].rolling(50).mean()

    df["delta_neutral_active"] = (df["avg_mrs"] >= MRS_LOWER) & (df["avg_mrs"] <= MRS_UPPER)
    df["strategy"]   = df.apply(_build_strategy_label, axis=1)
    df["strategy_2"], df["ma_crossover"] = _strategy_2(df)

    df["below_50_streak"], df["below_50_streak_pct"], df["strategy_3"] = _strategy_3(df)

    df["avg_mrs_50ma"] = df["avg_mrs"].rolling(50).mean()

    df["mrs_5ma_low_30"], df["strategy_4"] = _strategy_4(df)
    df["strategy_5"] = _strategy_5(df)

    df["rolling_33d_low"], df["rolling_33d_high"], df["strategy_6"], df["strategy_7"] = _strategy_6_7(df)

    output_cols = [
        "date", "bankbees_mrs", "midcap_mrs", "niftybees_mrs",
        "avg_mrs", "mrs_5ma", "mrs_5ma_20ma", "mrs_5ma_50ma",
        "delta_neutral_active", "strategy", "strategy_2", "ma_crossover",
        "below_50_streak", "below_50_streak_pct", "strategy_3",
        "mrs_5ma_low_30", "strategy_4",
        "strategy_5",
        "avg_mrs_50ma", "rolling_33d_low", "rolling_33d_high",
        "strategy_6", "strategy_7",
    ]
    result = df[output_cols]
    result.to_csv(OUTPUT_CSV, index=False)
    print(f"Saved → {OUTPUT_CSV}  ({len(result)} rows)")
    return result
