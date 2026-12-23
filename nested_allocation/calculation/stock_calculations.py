"""
Stock-level calculations:
- Downloads parquet from S3
- Computes log returns, TER, eigenvector weights, rotation for all stocks
- Saves one CSV per stock with OHLCV + calculated metrics
- Saves daily_reference.csv with all market-level aggregated signals
- Saves _breadth.csv with per-cap-bucket breadth for Layer 2

Output per stock file ({SYMBOL}.csv):
    date | open | high | low | close | volume | log_return | ter | momentum_20d | return_delta | vol_score | eigenvector_weight | rotation | momentum_z | vol_expansion | momentum_accel | stock_score

daily_reference.csv:
    date | eigenvalue_1 | rotation_strength | avg_ter | avg_vol_score | daily_breadth | top10_return | all_return | momentum_breadth | breadth_delta | return_delta
"""

import os
import numpy as np
import pandas as pd
from scipy.stats import norm
from dotenv import load_dotenv
from config import (
    S3_EQ_PATH, LOCAL_PARQUET,
    UNIVERSE_CSV, LOCAL_STOCK_DIR, DAILY_REFERENCE_CSV,
    ROLLING_WINDOW, REBALANCE_DAYS, MOMENTUM_WINDOW, ZSCORE_LOOKBACK,
    MOMENTUM_SLOW_WINDOW, ATR_FAST_WINDOW, ATR_SLOW_WINDOW,
    COL_DATE, COL_SYMBOL, COL_OPEN, COL_HIGH, COL_LOW, COL_CLOSE, COL_VOLUME,
)

load_dotenv(".env")


# ──────────────────────────────────────────────
# Data loading
# ──────────────────────────────────────────────

def load_universe() -> pd.DataFrame:
    """Load stock universe CSV with symbol, sector, market cap bucket."""
    df = pd.read_csv(UNIVERSE_CSV)
    return df


def load_price_data(symbols: list[str]) -> pd.DataFrame:
    """Read parquet from S3 (or local backup if it exists), then save backup."""
    print(f"Loading price data for {len(symbols)} symbols...")
    cols = [COL_DATE, COL_SYMBOL, COL_OPEN, COL_HIGH, COL_LOW, COL_CLOSE, COL_VOLUME]
    if os.path.exists(LOCAL_PARQUET):
        print(f"  Using local backup: {LOCAL_PARQUET}")
        df = pd.read_parquet(LOCAL_PARQUET, columns=cols)
    else:
        print(f"  Reading from S3: {S3_EQ_PATH}")
        df = pd.read_parquet(S3_EQ_PATH, columns=cols)
        df.to_parquet(LOCAL_PARQUET)
        print(f"  Saved local backup: {LOCAL_PARQUET}")
    df[COL_DATE] = pd.to_datetime(df[COL_DATE])
    df = df[df[COL_SYMBOL].isin(symbols)]
    df = df.dropna(subset=[COL_CLOSE])
    df = df.drop_duplicates(subset=[COL_DATE, COL_SYMBOL])
    df = df.sort_values([COL_DATE, COL_SYMBOL]).reset_index(drop=True)
    print(f"Loaded {len(df)} rows, {df[COL_SYMBOL].nunique()} symbols, "
          f"date range: {df[COL_DATE].min().date()} to {df[COL_DATE].max().date()}")
    return df


def pivot_close_prices(df: pd.DataFrame) -> pd.DataFrame:
    """Pivot to date x symbol matrix of close prices."""
    pivot = df.pivot_table(index=COL_DATE, columns=COL_SYMBOL, values=COL_CLOSE)
    pivot = pivot.sort_index()
    return pivot


def pivot_ohlc(df: pd.DataFrame):
    """Pivot to date x symbol matrices for high, low, close."""
    high = df.pivot_table(index=COL_DATE, columns=COL_SYMBOL, values=COL_HIGH).sort_index()
    low = df.pivot_table(index=COL_DATE, columns=COL_SYMBOL, values=COL_LOW).sort_index()
    close = df.pivot_table(index=COL_DATE, columns=COL_SYMBOL, values=COL_CLOSE).sort_index()
    return high, low, close


# ──────────────────────────────────────────────
# Computations
# ──────────────────────────────────────────────

def compute_log_returns(close_pivot: pd.DataFrame) -> pd.DataFrame:
    """Compute daily log returns: ln(P_t / P_{t-1})."""
    return np.log(close_pivot / close_pivot.shift(1))


def compute_ter_per_stock(close_pivot: pd.DataFrame, window: int) -> pd.DataFrame:
    """
    TER per stock = |net move over window| / sum(|daily moves|) over window.
    TER ranges 0 to 1. Higher = smoother trend.
    """
    daily_changes = close_pivot.diff()
    net_move = close_pivot - close_pivot.shift(window)
    total_move = daily_changes.abs().rolling(window, min_periods=window).sum()
    ter = net_move.abs() / total_move
    ter = ter.replace([np.inf, -np.inf], np.nan)
    return ter


def compute_momentum(close_pivot: pd.DataFrame, window: int) -> pd.DataFrame:
    """Momentum = log return over `window` days."""
    return np.log(close_pivot / close_pivot.shift(window))


def compute_return_delta(close_pivot: pd.DataFrame, mom_window: int, delta_lag: int) -> pd.DataFrame:
    """
    Return_Delta per stock:
        Mom20d(t)     = Price(t)          / Price(t-20) - 1
        Mom20d(t-10)  = Price(t-10)       / Price(t-30) - 1
        Return_Delta  = Mom20d(t) - Mom20d(t-10)
    """
    mom_t = close_pivot / close_pivot.shift(mom_window) - 1                          # Price(t) / Price(t-20) - 1
    mom_t_lag = close_pivot.shift(delta_lag) / close_pivot.shift(mom_window + delta_lag) - 1  # Price(t-10) / Price(t-30) - 1
    return mom_t - mom_t_lag


def compute_vol_score(high_pivot: pd.DataFrame, low_pivot: pd.DataFrame, close_pivot: pd.DataFrame) -> pd.DataFrame:
    """
    Vol_Score per stock:
        TR = max(High-Low, |High-Close_prev|, |Low-Close_prev|)
        ATR_10 = rolling mean(TR, 10)
        ATR_30 = rolling mean(TR, 30)
        Vol_Spike = ATR_10 / ATR_30
        Vol_Score = min(1, Vol_Spike / 2)
    """
    close_prev = close_pivot.shift(1)
    tr = pd.DataFrame(
        np.maximum(
            high_pivot - low_pivot,
            np.maximum(
                (high_pivot - close_prev).abs(),
                (low_pivot - close_prev).abs(),
            ),
        ),
        index=high_pivot.index,
        columns=high_pivot.columns,
    )
    atr_10 = tr.rolling(10, min_periods=10).mean()
    atr_30 = tr.rolling(30, min_periods=30).mean()
    vol_spike = (atr_10 / atr_30).replace([np.inf, -np.inf], np.nan)
    vol_score = (vol_spike / 2).clip(upper=1)
    return vol_score


def compute_true_range(high_pivot: pd.DataFrame, low_pivot: pd.DataFrame, close_pivot: pd.DataFrame) -> pd.DataFrame:
    """Compute True Range: max(High-Low, |High-Close_prev|, |Low-Close_prev|)."""
    close_prev = close_pivot.shift(1)
    return pd.DataFrame(
        np.maximum(
            high_pivot - low_pivot,
            np.maximum(
                (high_pivot - close_prev).abs(),
                (low_pivot - close_prev).abs(),
            ),
        ),
        index=high_pivot.index,
        columns=high_pivot.columns,
    )


def compute_volatility_expansion(tr: pd.DataFrame, fast_window: int, slow_window: int) -> pd.DataFrame:
    """VolatilityExpansion = ATR_fast / ATR_slow."""
    atr_fast = tr.rolling(fast_window, min_periods=fast_window).mean()
    atr_slow = tr.rolling(slow_window, min_periods=slow_window).mean()
    return (atr_fast / atr_slow).replace([np.inf, -np.inf], np.nan)


def compute_momentum_acceleration(close_pivot: pd.DataFrame, fast_window: int, slow_window: int) -> pd.DataFrame:
    """MomentumAcceleration = momentum_fast - momentum_slow."""
    mom_fast = np.log(close_pivot / close_pivot.shift(fast_window))
    mom_slow = np.log(close_pivot / close_pivot.shift(slow_window))
    return mom_fast - mom_slow


def compute_momentum_z(momentum: pd.DataFrame, lookback: int) -> pd.DataFrame:
    """Rolling z-score of momentum per stock."""
    mean = momentum.rolling(lookback, min_periods=20).mean()
    std = momentum.rolling(lookback, min_periods=20).std()
    return ((momentum - mean) / std).replace([np.inf, -np.inf], np.nan)


def rolling_percentile(df: pd.DataFrame, window: int) -> pd.DataFrame:
    """Per-stock rolling percentile: where current value ranks in its own last `window` values (0 to 1)."""
    return df.rolling(window, min_periods=window).rank(pct=True)


def compute_stock_score(momentum_z: pd.DataFrame, vol_expansion: pd.DataFrame, mom_accel: pd.DataFrame) -> pd.DataFrame:
    """
    StockScore = 0.4 * roll_pct(Momentum_Z) + 0.4 * roll_pct(VolatilityExpansion) + 0.2 * roll_pct(MomentumAcceleration)
    where roll_pct = 20-day rolling percentile rank per stock (0 to 1).
    """
    momentum_z_pct = rolling_percentile(momentum_z, MOMENTUM_WINDOW)
    vol_expansion_pct = rolling_percentile(vol_expansion, MOMENTUM_WINDOW)
    mom_accel_pct = rolling_percentile(mom_accel, MOMENTUM_WINDOW)
    return 0.4 * momentum_z_pct + 0.4 * vol_expansion_pct + 0.2 * mom_accel_pct


def compute_momentum_z_top4_avg(momentum_z: pd.DataFrame, window: int) -> pd.DataFrame:
    """Average of the 4 highest Momentum_Z values in a rolling 20-day window per stock."""
    def top4_mean(arr):
        valid = arr[~np.isnan(arr)]
        if len(valid) < 4:
            return np.nan
        return np.sort(valid)[-4:].mean()

    return momentum_z.rolling(window, min_periods=window).apply(top4_mean, raw=True)


def compute_eigen_decomposition(log_returns: pd.DataFrame, window: int):
    """
    Rolling eigen decomposition of correlation matrix of log returns.

    For each date:
    - Take last `window` days of log returns
    - Build correlation matrix (N x N where N = number of stocks with valid data)
    - Extract largest eigenvalue (lambda_1) and its eigenvector

    Returns:
        eigenvalue_1: pd.Series (date -> lambda_1)
        eigenvector_df: pd.DataFrame (date x symbol -> eigenvector weight)
    """
    all_dates = log_returns.index
    symbols = log_returns.columns.tolist()
    n_dates = len(all_dates)

    eigenvalue_1_list = []
    eigenvalue_1_dates = []
    eigenvector_dict = {}

    for i in range(window, n_dates):
        date = all_dates[i]
        window_data = log_returns.iloc[i - window + 1 : i + 1]

        # Keep only stocks with full data in this window
        valid_cols = window_data.dropna(axis=1, how="any")
        if valid_cols.shape[1] < 10:
            eigenvalue_1_list.append(np.nan)
            eigenvalue_1_dates.append(date)
            eigenvector_dict[date] = pd.Series(np.nan, index=symbols)
            continue

        corr_matrix = valid_cols.corr().values

        if np.isnan(corr_matrix).any():
            eigenvalue_1_list.append(np.nan)
            eigenvalue_1_dates.append(date)
            eigenvector_dict[date] = pd.Series(np.nan, index=symbols)
            continue

        eigenvalues, eigenvectors = np.linalg.eigh(corr_matrix)

        # eigh returns ascending order → last is largest
        lambda_1 = eigenvalues[-1]
        vec_1 = eigenvectors[:, -1]

        eigenvalue_1_list.append(lambda_1)
        eigenvalue_1_dates.append(date)

        # Map eigenvector back to full symbol list
        full_vec = pd.Series(np.nan, index=symbols)
        full_vec[valid_cols.columns] = vec_1
        eigenvector_dict[date] = full_vec

        if (i - window + 1) % 100 == 0:
            print(f"  Eigen decomposition: {i - window + 1}/{n_dates - window} dates done")

    eigenvalue_1 = pd.Series(eigenvalue_1_list, index=eigenvalue_1_dates, name="lambda_1")
    eigenvector_df = pd.DataFrame(eigenvector_dict).T
    eigenvector_df.index.name = COL_DATE

    print(f"  Eigen decomposition complete: {len(eigenvalue_1)} dates")
    return eigenvalue_1, eigenvector_df


def compute_rotation(eigenvector_df: pd.DataFrame, lag: int) -> pd.DataFrame:
    """Rotation_i = eigenvector_i(t) - eigenvector_i(t - lag)."""
    return eigenvector_df - eigenvector_df.shift(lag)


def compute_rotation_strength(rotation_df: pd.DataFrame) -> pd.Series:
    """RotationStrength = sum of |rotation_i| across all stocks per date."""
    s = rotation_df.abs().sum(axis=1)
    s.name = "rotation_strength"
    return s


def get_rebalance_dates(dates: pd.DatetimeIndex, every_n: int) -> pd.DatetimeIndex:
    """Pick every Nth trading day as a rebalance date."""
    return dates[::every_n]


# ──────────────────────────────────────────────
# Save per-stock files
# ──────────────────────────────────────────────

def save_stock_files(
    price_df: pd.DataFrame,
    log_returns: pd.DataFrame,
    ter: pd.DataFrame,
    momentum: pd.DataFrame,
    return_delta: pd.DataFrame,
    vol_score: pd.DataFrame,
    eigenvector_df: pd.DataFrame,
    rotation_df: pd.DataFrame,
    momentum_z: pd.DataFrame,
    vol_expansion: pd.DataFrame,
    mom_accel: pd.DataFrame,
    stock_score: pd.DataFrame,
    momentum_z_top4_avg: pd.DataFrame,
    symbols: list[str],
):
    """Save one CSV per stock with OHLCV + calculated metrics."""
    os.makedirs(LOCAL_STOCK_DIR, exist_ok=True)

    # Unpivot log_returns, ter, momentum, eigenvector, rotation back to long format
    # by merging with OHLCV data per symbol
    saved = 0
    for sym in symbols:
        # OHLCV for this stock
        ohlcv = price_df[price_df[COL_SYMBOL] == sym][
            [COL_DATE, COL_OPEN, COL_HIGH, COL_LOW, COL_CLOSE, COL_VOLUME]
        ].copy()
        ohlcv = ohlcv.set_index(COL_DATE).sort_index()

        if ohlcv.empty:
            continue

        # Merge calculated metrics
        stock_df = ohlcv.copy()
        stock_df.columns = ["open", "high", "low", "close", "volume"]

        if sym in log_returns.columns:
            stock_df["log_return"] = log_returns[sym]
        if sym in ter.columns:
            stock_df["ter"] = ter[sym]
        if sym in momentum.columns:
            stock_df["momentum_20d"] = momentum[sym]
        if sym in return_delta.columns:
            stock_df["return_delta"] = return_delta[sym]
        if sym in vol_score.columns:
            stock_df["vol_score"] = vol_score[sym]
        if sym in eigenvector_df.columns:
            stock_df["eigenvector_weight"] = eigenvector_df[sym]
        if sym in rotation_df.columns:
            stock_df["rotation"] = rotation_df[sym]
        if sym in momentum_z.columns:
            stock_df["momentum_z"] = momentum_z[sym]
        if sym in vol_expansion.columns:
            stock_df["vol_expansion"] = vol_expansion[sym]
        if sym in mom_accel.columns:
            stock_df["momentum_accel"] = mom_accel[sym]
        if sym in stock_score.columns:
            stock_df["stock_score"] = stock_score[sym]
        if sym in momentum_z_top4_avg.columns:
            stock_df["momentum_z_top4_avg"] = momentum_z_top4_avg[sym]

        stock_df.index.name = "date"
        stock_df.to_csv(os.path.join(LOCAL_STOCK_DIR, f"{sym}.csv"))
        saved += 1

        if saved % 100 == 0:
            print(f"  Saved {saved}/{len(symbols)} stock files")

    print(f"  Saved {saved} stock files to {LOCAL_STOCK_DIR}/")


# ──────────────────────────────────────────────
# Save daily reference & cap breadth
# ──────────────────────────────────────────────

def save_daily_reference(
    eigenvalue_1: pd.Series,
    rotation_strength: pd.Series,
    avg_ter: pd.Series,
    avg_vol_score: pd.Series,
    log_returns: pd.DataFrame,
    close_pivot: pd.DataFrame,
    momentum: pd.DataFrame,
    return_delta: pd.DataFrame,
    universe_df: pd.DataFrame,
):
    """Save daily_reference.csv (all market-level signals + z-scores) and _breadth.csv (per-cap-bucket)."""

    def rolling_zscore(series, lookback):
        mean = series.rolling(lookback, min_periods=20).mean()
        std = series.rolling(lookback, min_periods=20).std()
        return (series - mean) / std

    # Daily breadth = fraction of stocks with positive daily log return
    total_daily = log_returns.count(axis=1)
    positive_daily = (log_returns > 0).sum(axis=1)
    daily_breadth = (positive_daily / total_daily).replace([np.inf, -np.inf], np.nan)

    # Top 10% Return = average of top 10% highest daily log returns per date
    def top_10_pct_mean(row):
        valid = row.dropna()
        n = max(1, int(len(valid) * 0.10))
        return valid.nlargest(n).mean()

    top10_return = log_returns.apply(top_10_pct_mean, axis=1)

    # All Return = average daily log return across all stocks
    all_return = log_returns.mean(axis=1)

    # Momentum breadth = fraction of stocks with positive 20-day momentum
    total_stocks = momentum.count(axis=1)
    positive_stocks = (momentum > 0).sum(axis=1)
    momentum_breadth = (positive_stocks / total_stocks).replace([np.inf, -np.inf], np.nan)

    # Breadth delta = MomentumBreadth(today) - MomentumBreadth(10 days ago)
    breadth_delta = momentum_breadth - momentum_breadth.shift(REBALANCE_DAYS)

    # Return delta = avg of per-stock Return_Delta across all stocks
    avg_return_delta = return_delta.mean(axis=1)

    # 5-day rolling mean of daily breadth
    breadth_5d_avg = daily_breadth.rolling(5, min_periods=5).mean()

    # Z-scores (rolling, ZSCORE_LOOKBACK days)
    eigen_z = rolling_zscore(eigenvalue_1, ZSCORE_LOOKBACK)
    rotation_strength_z = rolling_zscore(rotation_strength, ZSCORE_LOOKBACK)
    breadth_z = rolling_zscore(daily_breadth, ZSCORE_LOOKBACK)
    breadth_5d_avg_z = rolling_zscore(breadth_5d_avg, ZSCORE_LOOKBACK)
    top10_return_z = rolling_zscore(top10_return, ZSCORE_LOOKBACK)
    all_return_z = rolling_zscore(all_return, ZSCORE_LOOKBACK)

    # Equity Score using CDF: -CDF(eigen_z - 1) + CDF(breadth_5d_avg_z) + CDF(top10_return_z) + CDF(all_return_z)
    # Wrap norm.cdf results back into Series to preserve index alignment
    equity_score = (
        -pd.Series(norm.cdf(eigen_z - 1), index=eigen_z.index)
        + pd.Series(norm.cdf(breadth_5d_avg_z), index=breadth_5d_avg_z.index)
        + pd.Series(norm.cdf(top10_return_z), index=top10_return_z.index)
        + pd.Series(norm.cdf(all_return_z), index=all_return_z.index)
    )

    # 5-day rolling mean of equity score
    equity_score_5d_avg = equity_score.rolling(5, min_periods=5).mean()

    # Build daily reference DataFrame
    daily_ref = pd.DataFrame({
        "eigenvalue_1": eigenvalue_1,
        "eigen_z": eigen_z,
        "rotation_strength": rotation_strength,
        "rotation_strength_z": rotation_strength_z,
        "avg_ter": avg_ter,
        "avg_vol_score": avg_vol_score,
        "daily_breadth": daily_breadth,
        "breadth_5d_avg": breadth_5d_avg,
        "breadth_5d_avg_z": breadth_5d_avg_z,
        "breadth_z": breadth_z,
        "top10_return": top10_return,
        "top10_return_z": top10_return_z,
        "all_return": all_return,
        "all_return_z": all_return_z,
        "momentum_breadth": momentum_breadth,
        "breadth_delta": breadth_delta,
        "return_delta": avg_return_delta,
        "equity_score": equity_score,
        "equity_score_5d_avg": equity_score_5d_avg,
    })
    daily_ref.index.name = "date"
    daily_ref.to_csv(DAILY_REFERENCE_CSV, float_format="%.6f")
    print(f"Saved {DAILY_REFERENCE_CSV}: {daily_ref.shape}")

    # Save per-cap-bucket breadth (needed for Layer 2 cap allocation)
    cap_map = universe_df.set_index("Symbol")["Market Cap Bucket"].to_dict()

    # Price change: Close_today - Close_20_days_ago
    price_change = close_pivot - close_pivot.shift(MOMENTUM_WINDOW)

    change_long = price_change.stack().reset_index()
    change_long.columns = [COL_DATE, COL_SYMBOL, "price_change"]
    change_long["cap_bucket"] = change_long[COL_SYMBOL].map(cap_map)
    change_long = change_long.dropna(subset=["cap_bucket", "price_change"])

    cap_buckets = sorted(change_long["cap_bucket"].unique())

    breadth_data = []
    for date, group in change_long.groupby(COL_DATE):
        row = {"date": date}
        for bucket in cap_buckets:
            bucket_stocks = group[group["cap_bucket"] == bucket]
            total = len(bucket_stocks)
            positive = (bucket_stocks["price_change"] > 0).sum()
            row[f"breadth_{bucket.lower()}"] = positive / total if total > 0 else np.nan
            row[f"total_{bucket.lower()}"] = total
            row[f"positive_{bucket.lower()}"] = positive
        breadth_data.append(row)

    breadth_df = pd.DataFrame(breadth_data)
    breadth_df.to_csv("_breadth.csv", index=False)
    print("Saved _breadth.csv")


# ──────────────────────────────────────────────
# Main
# ──────────────────────────────────────────────

def main():
    # Load universe
    universe_df = load_universe()
    symbols = universe_df["Symbol"].tolist()
    print(f"Universe: {len(symbols)} symbols")

    # Load price data
    price_df = load_price_data(symbols)

    # Pivot close prices
    close_pivot = pivot_close_prices(price_df)
    print(f"Close pivot: {close_pivot.shape[0]} dates x {close_pivot.shape[1]} symbols")

    # Log returns
    print("Computing log returns...")
    log_returns = compute_log_returns(close_pivot)

    # TER per stock
    print("Computing TER per stock...")
    ter = compute_ter_per_stock(close_pivot, ROLLING_WINDOW)

    # Momentum (for breadth calculation)
    print("Computing momentum...")
    momentum = compute_momentum(close_pivot, MOMENTUM_WINDOW)

    # Return Delta per stock
    print("Computing return delta...")
    return_delta = compute_return_delta(close_pivot, MOMENTUM_WINDOW, REBALANCE_DAYS)

    # Vol Score per stock
    print("Computing vol score...")
    high_pivot, low_pivot, close_pivot_ohlc = pivot_ohlc(price_df)
    vol_score = compute_vol_score(high_pivot, low_pivot, close_pivot_ohlc)

    # True Range + Volatility Expansion (ATR20 / ATR50)
    print("Computing volatility expansion...")
    tr = compute_true_range(high_pivot, low_pivot, close_pivot_ohlc)
    vol_expansion = compute_volatility_expansion(tr, ATR_FAST_WINDOW, ATR_SLOW_WINDOW)

    # Momentum Acceleration (momentum_20d - momentum_40d)
    print("Computing momentum acceleration...")
    mom_accel = compute_momentum_acceleration(close_pivot, MOMENTUM_WINDOW, MOMENTUM_SLOW_WINDOW)

    # Momentum Z-score (rolling 120-day z-score of momentum_20d per stock)
    print("Computing momentum z-score...")
    momentum_z = compute_momentum_z(momentum, ZSCORE_LOOKBACK)

    # Stock Score = 0.4 * Momentum_Z + 0.4 * VolatilityExpansion + 0.2 * MomentumAcceleration
    print("Computing stock score...")
    stock_score = compute_stock_score(momentum_z, vol_expansion, mom_accel)

    # Momentum Z Top-4 Average (avg of 4 highest momentum_z in last 20 days)
    print("Computing momentum_z top4 avg...")
    momentum_z_top4_avg = compute_momentum_z_top4_avg(momentum_z, MOMENTUM_WINDOW)

    # Eigen decomposition
    print("Computing eigen decomposition (this may take a while)...")
    eigenvalue_1, eigenvector_df = compute_eigen_decomposition(log_returns, ROLLING_WINDOW)

    # Rotation
    print("Computing rotation...")
    rotation_df = compute_rotation(eigenvector_df, REBALANCE_DAYS)

    # Rotation strength
    rotation_strength = compute_rotation_strength(rotation_df)

    # Average TER across all stocks
    avg_ter = ter.mean(axis=1)

    # Average Vol Score across all stocks
    avg_vol_score = vol_score.mean(axis=1)
    avg_vol_score.name = "avg_vol_score"

    # Save per-stock files
    print("Saving per-stock files...")
    save_stock_files(
        price_df, log_returns, ter, momentum, return_delta, vol_score,
        eigenvector_df, rotation_df, momentum_z, vol_expansion, mom_accel,
        stock_score, momentum_z_top4_avg, symbols,
    )

    # Save daily reference and cap breadth
    print("Saving daily reference...")
    save_daily_reference(eigenvalue_1, rotation_strength, avg_ter, avg_vol_score, log_returns, close_pivot, momentum, return_delta, universe_df)

    print("Stock calculations complete.")


if __name__ == "__main__":
    main()
