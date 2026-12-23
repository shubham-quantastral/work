import os
import pandas as pd
from config import OUTPUT_FOLDER_FOR_1D, DAILY_BREADTH, PERCENTILE_LOOKBACK


def _load_all_symbols(symbols: list[str] | None = None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """
    Returns two date x symbol pivot tables:
      - direction_pivot : supertrend_direction (1 = above, -1 = below)
      - st_pivot        : supertrend value (for TSB calculation)
    Only NSE rows are kept to avoid BSE/NSE double-counting.
    If symbols is provided, only those symbols are loaded.
    """
    symbol_set = {s.upper() for s in symbols} if symbols else None
    dir_frames = []
    st_frames = []

    for fname in os.listdir(OUTPUT_FOLDER_FOR_1D):
        if not fname.endswith(".csv"):
            continue

        symbol = fname[:-4]
        if symbol_set is not None and symbol.upper() not in symbol_set:
            continue
        fpath = os.path.join(OUTPUT_FOLDER_FOR_1D, fname)

        try:
            df = pd.read_csv(fpath, parse_dates=["date_yymmdd"])

            if "exchange" in df.columns:
                df = df[df["exchange"].str.upper() == "NSE"]

            if "supertrend_direction" not in df.columns or "supertrend" not in df.columns:
                continue

            df = df[["date_yymmdd", "supertrend_direction", "supertrend"]].copy()
            df = df.rename(columns={"date_yymmdd": "date"})
            df["symbol"] = symbol

            valid = df.dropna(subset=["supertrend_direction", "supertrend"])
            dir_frames.append(valid[["date", "symbol", "supertrend_direction"]])
            st_frames.append(valid[["date", "symbol", "supertrend"]])

        except Exception as exc:
            print(f"[daily_combine_feature] Skipping {symbol}: {exc}")

    if not dir_frames:
        empty = pd.DataFrame()
        return empty, empty

    dir_df = pd.concat(dir_frames, ignore_index=True)
    st_df = pd.concat(st_frames, ignore_index=True)

    direction_pivot = dir_df.pivot_table(index="date", columns="symbol", values="supertrend_direction")
    st_pivot = st_df.pivot_table(index="date", columns="symbol", values="supertrend")

    direction_pivot = direction_pivot.sort_index()
    st_pivot = st_pivot.sort_index()

    return direction_pivot, st_pivot


def _rolling_percentile(series: pd.Series, window: int) -> pd.Series:
    """Rolling percentile rank (0–100) of the current value within the lookback window."""
    return (
        series
        .rolling(window, min_periods=1)
        .apply(lambda x: (x[:-1] < x[-1]).sum() / (len(x) - 1) * 100 if len(x) > 1 else 50.0, raw=True)
        .round(2)
    )


def compute_daily_breadth(symbols: list[str] | None = None, output_path: str = DAILY_BREADTH) -> pd.DataFrame:
    """
    Computes per-date breadth metrics across all symbols:

      DB  = stocks above daily SuperTrend / total stocks
      BM  = DB(t) - DB(t-15)            [Breadth Momentum]
      BA  = BM(t) - BM(t-5)             [Breadth Acceleration]
      TSB = stocks with supertrend(t) > supertrend(t-5) / total stocks

    Percentiles (252-day rolling lookback):
      DBP = percentile rank of DB
      BMP = percentile rank of BM
      BAP = percentile rank of BA
      TSP = percentile rank of TSB
    """
    direction_pivot, st_pivot = _load_all_symbols(symbols)

    if direction_pivot.empty:
        print("[daily_combine_feature] No data found in", OUTPUT_FOLDER_FOR_1D)
        return pd.DataFrame(columns=[
            "date", "breadth", "breadth_momentum", "breadth_acceleration",
            "rising_supertrend", "trend_structure_breadth",
            "DBP", "BMP", "BAP", "TSP",
        ])

    # --- Daily Breadth (DB) ---
    above = (direction_pivot == 1).sum(axis=1)
    total = direction_pivot.notna().sum(axis=1)
    db = (above / total).round(4)

    # --- Breadth Momentum (BM) = DB(t) - DB(t-15) ---
    bm = (db - db.shift(15)).round(4)

    # --- Breadth Acceleration (BA) = BM(t) - BM(t-5) ---
    ba = (bm - bm.shift(5)).round(4)

    # --- Trend Structure Breadth (TSB) ---
    rising = (st_pivot > st_pivot.shift(5))
    rising_count = rising.sum(axis=1)
    st_total = st_pivot.notna().sum(axis=1)
    tsb = (rising_count / st_total).round(4)

    # --- Percentile Scores (252-day rolling) ---
    dbp = _rolling_percentile(db, PERCENTILE_LOOKBACK)
    bmp = _rolling_percentile(bm.dropna(), PERCENTILE_LOOKBACK).reindex(db.index)
    bap = _rolling_percentile(ba.dropna(), PERCENTILE_LOOKBACK).reindex(db.index)
    tsp = _rolling_percentile(tsb, PERCENTILE_LOOKBACK)

    result = pd.DataFrame({
        "date": db.index,
        "breadth": db.values,
        "breadth_momentum": bm.values,
        "breadth_acceleration": ba.values,
        "rising_supertrend": rising_count.values,
        "trend_structure_breadth": tsb.values,
        "DBP": dbp.values,
        "BMP": bmp.values,
        "BAP": bap.values,
        "TSP": tsp.values,
    }).reset_index(drop=True)

    result.to_csv(output_path, index=False)
    print(f"[daily_combine_feature] Saved {output_path} ({len(result)} rows)")

    return result


if __name__ == "__main__":
    df = compute_daily_breadth()
    print(df.tail(10).to_string(index=False))
