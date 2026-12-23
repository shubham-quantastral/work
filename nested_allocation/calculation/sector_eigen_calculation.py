"""
Sector-level eigen calculation — all stocks grouped by sector only.

1. Load all stock OHLC from stock_files/
2. Compute log returns per stock
3. Group by sector -> average return per sector
4. Build rolling correlation matrix of sector returns
5. Eigen decomposition -> eigenvalues, eigenvectors per sector
6. Compute sector breadth, avg momentum, rotation
7. Compute sector_score

Output:
    sector.csv

Columns:
    date, sector, eigen, lambda1, total_stocks, positive_stocks, breadth, breadth_z, breadth_cdf,
    rotation, rotation_z, rotation_cdf, avg_momentum, avg_momentum_z, avg_momentum_cdf,
    sector_score
"""

import os
import numpy as np
import pandas as pd
from scipy.stats import norm
from config import (
    UNIVERSE_CSV, LOCAL_STOCK_DIR,
    MOMENTUM_WINDOW, ZSCORE_LOOKBACK,
)

# ──────────────────────────────────────────────
# Parameters
# ──────────────────────────────────────────────
CORR_WINDOW = 60          # rolling window for sector correlation matrix
OUTPUT_DIR = "."           # save CSVs in project root
MIN_CORR_SECTORS = 3      # minimum sectors needed to compute correlation matrix
ROTATION_LAG = 20         # eigenvector rotation lag


# ──────────────────────────────────────────────
# Data loading
# ──────────────────────────────────────────────

def load_universe() -> pd.DataFrame:
    """Load stock universe with symbol, sector, market cap bucket."""
    return pd.read_csv(UNIVERSE_CSV)


def load_stock_data(symbol: str) -> pd.DataFrame:
    """
    Load OHLC data for a single stock from stock_files/.
    Deduplicates by date, keeping row with highest volume (NSE).
    """
    path = os.path.join(LOCAL_STOCK_DIR, f"{symbol}.csv")
    if not os.path.exists(path):
        return pd.DataFrame()

    df = pd.read_csv(path, parse_dates=["date"], usecols=["date", "close", "volume"])
    if df.empty:
        return df

    # Deduplicate: keep row with highest volume per date
    df = df.sort_values("volume", ascending=False).drop_duplicates(subset=["date"], keep="first")
    df = df.sort_values("date").reset_index(drop=True)
    return df[["date", "close"]]


def build_close_pivot_all(universe_df: pd.DataFrame) -> pd.DataFrame:
    """
    Build a date x symbol pivot table of close prices for ALL stocks.
    """
    symbols = universe_df["Symbol"].tolist()

    all_data = []
    loaded = 0
    for sym in symbols:
        df = load_stock_data(sym)
        if df.empty:
            continue
        df = df.rename(columns={"close": sym}).set_index("date")
        all_data.append(df)
        loaded += 1

    if not all_data:
        return pd.DataFrame()

    pivot = pd.concat(all_data, axis=1).sort_index()
    print(f"  Loaded {loaded}/{len(symbols)} stocks, "
          f"{pivot.shape[0]} dates, {pivot.shape[1]} symbols")
    return pivot


# ──────────────────────────────────────────────
# Computations
# ──────────────────────────────────────────────

def compute_log_returns(close_pivot: pd.DataFrame) -> pd.DataFrame:
    """Daily log returns: ln(P_t / P_{t-1})."""
    return np.log(close_pivot / close_pivot.shift(1))


def compute_sector_returns(log_returns: pd.DataFrame, symbol_sector_map: dict) -> pd.DataFrame:
    """
    Compute average daily log return per sector.
    Returns: date x sector DataFrame.
    """
    sector_groups = {}
    for sym in log_returns.columns:
        sector = symbol_sector_map.get(sym)
        if sector is None:
            continue
        sector_groups.setdefault(sector, []).append(sym)

    return pd.DataFrame({
        sector: log_returns[syms].mean(axis=1)
        for sector, syms in sector_groups.items()
    })


def compute_sector_breadth(close_pivot: pd.DataFrame, symbol_sector_map: dict, mom_window: int):
    """
    Per sector per day: total stocks, positive momentum stocks, breadth.
    Returns three DataFrames (date x sector): total, positive, breadth.
    """
    momentum = np.log(close_pivot / close_pivot.shift(mom_window))

    sector_groups = {}
    for sym in momentum.columns:
        sector = symbol_sector_map.get(sym)
        if sector is None:
            continue
        sector_groups.setdefault(sector, []).append(sym)

    total_dict = {}
    positive_dict = {}
    breadth_dict = {}
    for sector, syms in sector_groups.items():
        sector_mom = momentum[syms]
        total = sector_mom.count(axis=1)
        positive = (sector_mom > 0).sum(axis=1)
        total_dict[sector] = total
        positive_dict[sector] = positive
        breadth_dict[sector] = (positive / total).replace([np.inf, -np.inf], np.nan)

    return pd.DataFrame(total_dict), pd.DataFrame(positive_dict), pd.DataFrame(breadth_dict)


def rolling_zscore(series: pd.Series, lookback: int) -> pd.Series:
    """Rolling Z-score."""
    mean = series.rolling(lookback, min_periods=20).mean()
    std = series.rolling(lookback, min_periods=20).std()
    return ((series - mean) / std).replace([np.inf, -np.inf], np.nan)


def compute_eigen_decomposition_sectors(sector_returns: pd.DataFrame, window: int):
    """
    Rolling eigen decomposition of sector correlation matrix.

    Returns:
        lambda1: pd.Series (date -> largest eigenvalue)
        eigenvector_df: pd.DataFrame (date x sector -> eigenvector weight for lambda1)
    """
    all_dates = sector_returns.index
    sectors = sector_returns.columns.tolist()
    n_dates = len(all_dates)

    eig_dates = []
    lambda1_list = []
    eigenvector_dict = {}

    for i in range(window, n_dates):
        date = all_dates[i]
        window_data = sector_returns.iloc[i - window + 1: i + 1]

        # Drop sectors with all NaN or too few observations
        valid_cols = window_data.dropna(axis=1, how="all")
        valid_counts = valid_cols.count()
        valid_cols = valid_cols[valid_counts[valid_counts >= window // 2].index]

        if valid_cols.shape[1] < MIN_CORR_SECTORS:
            eig_dates.append(date)
            lambda1_list.append(np.nan)
            eigenvector_dict[date] = pd.Series(np.nan, index=sectors)
            continue

        corr_matrix = valid_cols.corr().values

        if np.isnan(corr_matrix).any():
            eig_dates.append(date)
            lambda1_list.append(np.nan)
            eigenvector_dict[date] = pd.Series(np.nan, index=sectors)
            continue

        eigenvalues, eigenvectors = np.linalg.eigh(corr_matrix)

        # eigh returns ascending order -> last is largest
        vec_1 = eigenvectors[:, -1]

        eig_dates.append(date)
        lambda1_list.append(eigenvalues[-1])
        full_vec = pd.Series(np.nan, index=sectors)
        full_vec[valid_cols.columns] = vec_1
        eigenvector_dict[date] = full_vec

    lambda1 = pd.Series(lambda1_list, index=eig_dates, name="lambda1")
    eigenvector_df = pd.DataFrame(eigenvector_dict).T
    eigenvector_df.index.name = "date"

    return lambda1, eigenvector_df


# ──────────────────────────────────────────────
# Main pipeline
# ──────────────────────────────────────────────

def process_all_sectors(universe_df: pd.DataFrame) -> pd.DataFrame:
    """
    Full pipeline — all stocks grouped by sector.
    Returns a long-format DataFrame with all sector-level signals per date.
    """
    print(f"\n{'='*60}")
    print(f"Processing: All stocks grouped by sector")
    print(f"{'='*60}")

    # --- Get symbols and sector mapping ---
    symbol_sector_map = universe_df.set_index("Symbol")["Sector"].to_dict()
    all_sectors = sorted(universe_df["Sector"].unique())
    print(f"  Sectors: {len(all_sectors)}, Stocks: {len(universe_df)}")

    # --- Load close prices for ALL stocks ---
    close_pivot = build_close_pivot_all(universe_df)
    if close_pivot.empty:
        print(f"  No data, skipping.")
        return pd.DataFrame()

    # --- Log returns ---
    print(f"  Computing log returns...")
    log_returns = compute_log_returns(close_pivot)

    # --- Sector-level average returns ---
    print(f"  Computing sector average returns...")
    sector_returns = compute_sector_returns(log_returns, symbol_sector_map)
    print(f"  Sector return series: {sector_returns.shape[1]} sectors")

    # --- Eigen decomposition ---
    print(f"  Computing eigen decomposition (window={CORR_WINDOW})...")
    lambda1, eigenvector_df = compute_eigen_decomposition_sectors(sector_returns, CORR_WINDOW)
    print(f"  Eigen done: {len(eigenvector_df)} dates")

    # --- Sector breadth ---
    print(f"  Computing sector breadth...")
    total_df, positive_df, breadth_df = compute_sector_breadth(
        close_pivot, symbol_sector_map, MOMENTUM_WINDOW
    )

    # --- Breadth Z-score (rolling per sector) ---
    print(f"  Computing breadth z-score and cdf...")
    breadth_z_df = breadth_df.apply(lambda col: rolling_zscore(col, ZSCORE_LOOKBACK))
    breadth_cdf_df = breadth_z_df.apply(lambda col: pd.Series(norm.cdf(col), index=col.index))

    # --- Sector average momentum ---
    print(f"  Computing sector average momentum...")
    momentum = np.log(close_pivot / close_pivot.shift(MOMENTUM_WINDOW))
    sector_groups = {}
    for sym in momentum.columns:
        sector = symbol_sector_map.get(sym)
        if sector is not None:
            sector_groups.setdefault(sector, []).append(sym)
    avg_momentum_df = pd.DataFrame({
        sector: momentum[syms].mean(axis=1)
        for sector, syms in sector_groups.items()
    })

    # --- Avg momentum Z-score (rolling per sector) and CDF ---
    print(f"  Computing avg_momentum z-score and cdf...")
    avg_momentum_z_df = avg_momentum_df.apply(lambda col: rolling_zscore(col, ZSCORE_LOOKBACK))
    avg_momentum_cdf_df = avg_momentum_z_df.apply(lambda col: pd.Series(norm.cdf(col), index=col.index))

    # --- Rotation: eigen(t) - eigen(t-20) ---
    print(f"  Computing rotation (lag={ROTATION_LAG})...")
    rotation_df = eigenvector_df - eigenvector_df.shift(ROTATION_LAG)

    # --- Rotation Z-score (rolling per sector) and CDF ---
    print(f"  Computing rotation z-score and cdf...")
    rotation_z_df = rotation_df.apply(lambda col: rolling_zscore(col, ZSCORE_LOOKBACK))
    rotation_cdf_df = rotation_z_df.apply(lambda col: pd.Series(norm.cdf(col), index=col.index))

    # --- Build long-format output ---
    print(f"  Building output DataFrame...")

    def stack_df(df, value_name):
        s = df.reindex(columns=all_sectors).stack()
        s.name = value_name
        s.index.names = ["date", "sector"]
        return s.reset_index()

    result = stack_df(eigenvector_df, "eigen")

    # Add lambda1 (same value for all sectors on a given date)
    lambda1_df = lambda1.reset_index()
    lambda1_df.columns = ["date", "lambda1"]
    result = result.merge(lambda1_df, on="date", how="left")

    result = result.merge(stack_df(total_df, "total_stocks"), on=["date", "sector"], how="outer")
    result = result.merge(stack_df(positive_df, "positive_stocks"), on=["date", "sector"], how="outer")
    result = result.merge(stack_df(breadth_df, "breadth"), on=["date", "sector"], how="outer")
    result = result.merge(stack_df(breadth_z_df, "breadth_z"), on=["date", "sector"], how="outer")
    result = result.merge(stack_df(breadth_cdf_df, "breadth_cdf"), on=["date", "sector"], how="outer")
    result = result.merge(stack_df(rotation_df, "rotation"), on=["date", "sector"], how="outer")
    result = result.merge(stack_df(rotation_z_df, "rotation_z"), on=["date", "sector"], how="outer")
    result = result.merge(stack_df(rotation_cdf_df, "rotation_cdf"), on=["date", "sector"], how="outer")
    result = result.merge(stack_df(avg_momentum_df, "avg_momentum"), on=["date", "sector"], how="outer")
    result = result.merge(stack_df(avg_momentum_z_df, "avg_momentum_z"), on=["date", "sector"], how="outer")
    result = result.merge(stack_df(avg_momentum_cdf_df, "avg_momentum_cdf"), on=["date", "sector"], how="outer")

    # --- SectorScore = 0.4 * avg_momentum_cdf + 0.4 * breadth_cdf + 0.2 * rotation_cdf ---
    result["sector_score"] = (
        0.4 * result["avg_momentum_cdf"].fillna(0.5)
        + 0.4 * result["breadth_cdf"].fillna(0.5)
        + 0.2 * result["rotation_cdf"].fillna(0.5)
    )

    result = result.sort_values(["date", "sector"]).reset_index(drop=True)

    print(f"  Output shape: {result.shape}")
    return result


# ──────────────────────────────────────────────
# Main
# ──────────────────────────────────────────────

def main():
    universe_df = load_universe()

    result = process_all_sectors(universe_df)
    if result.empty:
        print("No data.")
        return

    filepath = os.path.join(OUTPUT_DIR, "daily_sector_reference.csv")
    result.to_csv(filepath, index=False, float_format="%.6f")
    print(f"\nSaved: {filepath} ({result.shape[0]} rows)")


if __name__ == "__main__":
    main()
