import os
import pandas as pd
from config import OUTPUT_FOLDER_FOR_1H, HOURLY_BREADTH, PERCENTILE_LOOKBACK

# 252 trading days * 7 hourly bars per day
_HOURLY_WINDOW = PERCENTILE_LOOKBACK * 7


def _rolling_percentile(series: pd.Series, window: int) -> pd.Series:
    """Rolling percentile rank (0–100) of the current value within the lookback window."""
    return (
        series
        .rolling(window, min_periods=1)
        .apply(lambda x: (x[:-1] < x[-1]).sum() / (len(x) - 1) * 100 if len(x) > 1 else 50.0, raw=True)
        .round(2)
    )


def _load_all_symbols(symbols: list[str] | None = None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """
    Returns two datetime x symbol pivot tables:
      - direction_pivot : supertrend_direction (1 = above, -1 = below)
      - st_pivot        : supertrend value (for HTSB calculation)
    If symbols is provided, only those symbols are loaded.
    """
    symbol_set = {s.upper() for s in symbols} if symbols else None
    dir_frames = []
    st_frames = []

    for fname in os.listdir(OUTPUT_FOLDER_FOR_1H):
        if not fname.endswith(".csv"):
            continue

        symbol = fname[:-4]
        if symbol_set is not None and symbol.upper() not in symbol_set:
            continue
        fpath = os.path.join(OUTPUT_FOLDER_FOR_1H, fname)

        try:
            df = pd.read_csv(fpath, parse_dates=["date"])

            if "supertrend_direction" not in df.columns or "supertrend" not in df.columns:
                continue

            df = df[["date", "supertrend_direction", "supertrend"]].copy()
            df["symbol"] = symbol

            valid_dir = df.dropna(subset=["supertrend_direction"])
            valid_st = df.dropna(subset=["supertrend"])

            dir_frames.append(valid_dir[["date", "symbol", "supertrend_direction"]])
            st_frames.append(valid_st[["date", "symbol", "supertrend"]])

        except Exception as exc:
            print(f"[hourly_combine_feature] Skipping {symbol}: {exc}")

    if not dir_frames:
        return pd.DataFrame(), pd.DataFrame()

    dir_df = pd.concat(dir_frames, ignore_index=True)
    st_df = pd.concat(st_frames, ignore_index=True)

    direction_pivot = dir_df.pivot_table(index="date", columns="symbol", values="supertrend_direction").sort_index()
    st_pivot = st_df.pivot_table(index="date", columns="symbol", values="supertrend").sort_index()

    return direction_pivot, st_pivot


def compute_hourly_breadth(symbols: list[str] | None = None, output_path: str = HOURLY_BREADTH) -> pd.DataFrame:
    """
    Computes per-hourly-bar breadth metrics across all symbols:

      HB   = stocks above hourly SuperTrend / total stocks
      HBM  = HB(t) - HB(t-15)              [Hourly Breadth Momentum]
      HBA  = HBM(t) - HBM(t-5)             [Hourly Breadth Acceleration]
      HTSB = stocks with supertrend(t) > supertrend(t-5) / total stocks

    Percentiles (252 trading-day rolling = 1764-bar lookback):
      HBP  = percentile rank of HB
      HBMP = percentile rank of HBM
      HBAP = percentile rank of HBA
      HTSP = percentile rank of HTSB
    """
    direction_pivot, st_pivot = _load_all_symbols(symbols)

    if direction_pivot.empty:
        print("[hourly_combine_feature] No data found in", OUTPUT_FOLDER_FOR_1H)
        return pd.DataFrame(columns=[
            "date", "hourly_breadth", "hourly_breadth_momentum", "hourly_breadth_acceleration",
            "rising_supertrend", "hourly_trend_structure_breadth",
            "HBP", "HBMP", "HBAP", "HTSP",
        ])

    # --- Hourly Breadth (HB) ---
    above = (direction_pivot == 1).sum(axis=1)
    total = direction_pivot.notna().sum(axis=1)
    hb = (above / total).round(4)

    # --- Hourly Breadth Momentum (HBM) = HB(t) - HB(t-15) ---
    hbm = (hb - hb.shift(15)).round(4)

    # --- Hourly Breadth Acceleration (HBA) = HBM(t) - HBM(t-5) ---
    hba = (hbm - hbm.shift(5)).round(4)

    # --- Hourly Trend Structure Breadth (HTSB) ---
    # Rising: supertrend(t) > supertrend(t-5); align to hb index
    rising = (st_pivot > st_pivot.shift(5))
    rising_count = rising.sum(axis=1).reindex(hb.index, fill_value=0)
    st_total = st_pivot.notna().sum(axis=1).reindex(hb.index, fill_value=0)
    htsb = (rising_count / st_total.replace(0, float("nan"))).round(4)

    # --- Percentile Scores (1764-bar rolling window) ---
    hbp  = _rolling_percentile(hb, _HOURLY_WINDOW)
    hbmp = _rolling_percentile(hbm, _HOURLY_WINDOW)
    hbap = _rolling_percentile(hba, _HOURLY_WINDOW)
    htsp = _rolling_percentile(htsb.dropna(), _HOURLY_WINDOW).reindex(hb.index)

    result = pd.DataFrame(
        {
            "date": hb.index,
            "hourly_breadth": hb.values,
            "hourly_breadth_momentum": hbm.values,
            "hourly_breadth_acceleration": hba.values,
            "rising_supertrend": rising_count.values,
            "hourly_trend_structure_breadth": htsb.values,
            "HBP": hbp.values,
            "HBMP": hbmp.values,
            "HBAP": hbap.values,
            "HTSP": htsp.values,
        },
        index=range(len(hb)),
    )

    result.to_csv(output_path, index=False)
    print(f"[hourly_combine_feature] Saved {output_path} ({len(result)} rows)")

    return result


if __name__ == "__main__":
    df = compute_hourly_breadth()
    print(df.tail(7).to_string(index=False))
