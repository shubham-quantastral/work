import os
import numpy as np
import pandas as pd
import pyarrow.parquet as pq
import s3fs
from dotenv import load_dotenv
from config import OHLC_5M, STOCK_UNIVERSE_CSV, OUTPUT_DIR_1H, CACHE_DIR_1H

load_dotenv()

# Pre-compute market hour boundaries
_MARKET_OPEN = pd.Timestamp("09:15").time()
_MARKET_CLOSE = pd.Timestamp("15:25").time()


def get_s3fs():
    return s3fs.S3FileSystem(
        key=os.getenv("AWS_ACCESS_KEY_ID"),
        secret=os.getenv("AWS_SECRET_ACCESS_KEY"),
        client_kwargs={"region_name": os.getenv("AWS_REGION", "ap-south-1")},
    )


def load_symbols():
    return pd.read_csv(STOCK_UNIVERSE_CSV, usecols=["Symbol"])["Symbol"].unique().tolist()


# ── Step 1: Download 5m parquets to local cache ──────────────

def download_all(symbols):
    """Download only universe symbols from S3 to CACHE_DIR_1H."""
    os.makedirs(CACHE_DIR_1H, exist_ok=True)
    fs = get_s3fs()
    s3_prefix = OHLC_5M.replace("s3://", "").rstrip("/")

    to_download = []
    for sym in symbols:
        local_path = os.path.join(CACHE_DIR_1H, f"{sym}.NSE.5min.parquet")
        if not os.path.exists(local_path):
            s3_path = f"{s3_prefix}/{sym}.NSE.5min.parquet"
            to_download.append((s3_path, local_path))

    if not to_download:
        print(f"All {len(symbols)} symbols already cached in {CACHE_DIR_1H}/")
        return

    print(f"Downloading {len(to_download)}/{len(symbols)} symbols "
          f"({len(symbols) - len(to_download)} already cached)...")

    downloaded = 0
    not_found = []

    for s3_path, local_path in to_download:
        try:
            fs.get(s3_path, local_path)
            downloaded += 1
            if downloaded % 50 == 0:
                print(f"  {downloaded}/{len(to_download)} downloaded...")
        except FileNotFoundError:
            not_found.append(os.path.basename(s3_path))

    print(f"Download done. {downloaded} downloaded, {len(not_found)} not found on S3.")
    if not_found:
        print(f"  Not found: {not_found[:10]}{'...' if len(not_found) > 10 else ''}")


# ── Step 2: Resample + Indicators (fully numpy) ──────────────

def resample_5m_to_1h(df):
    """Resample 5-minute OHLCV data to 1-hour bars."""
    dates = pd.DatetimeIndex(df["date"].values)
    if dates.tz is None:
        dates = dates.tz_localize("Asia/Kolkata")
    else:
        dates = dates.tz_convert("Asia/Kolkata")

    times = np.array([t.time() for t in dates])
    mask = (times >= _MARKET_OPEN) & (times <= _MARKET_CLOSE)
    df = df.loc[mask].copy()
    df["date"] = dates[mask]
    df = df.set_index("date")

    ohlcv_1h = df.resample("1h", offset="15min").agg({
        "open": "first",
        "high": "max",
        "low": "min",
        "close": "last",
        "volume": "sum",
    }).dropna(subset=["open"])
    ohlcv_1h = ohlcv_1h.reset_index()
    ohlcv_1h["date"] = ohlcv_1h["date"].dt.strftime("%Y-%m-%d %H:%M:%S")
    return ohlcv_1h


def _rma(values, period):
    """Wilder's RMA (Running Moving Average) — vectorized seed + loop."""
    n = len(values)
    out = np.empty(n)
    out[:period] = np.nan
    out[period - 1] = np.mean(values[:period])
    alpha = (period - 1) / period
    inv_period = 1.0 / period
    for i in range(period, n):
        out[i] = out[i - 1] * alpha + values[i] * inv_period
    return out


def calculate_indicators_np(high, low, close, n):
    """Calculate Supertrend(10,2.5), ST_Distance, ATR_14 using numpy arrays.
    Returns (supertrend, st_distance, atr_14) arrays.
    """
    # ── True Range (vectorized) ──
    prev_c = np.empty(n)
    prev_c[0] = close[0]
    prev_c[1:] = close[:-1]
    tr = np.maximum(high - low,
                    np.maximum(np.abs(high - prev_c), np.abs(low - prev_c)))

    # ── ATR for Supertrend (period=10, RMA) ──
    atr_st = _rma(tr, 10)

    # ── Supertrend bands (vectorized) ──
    hl2 = (high + low) * 0.5
    upper_band = hl2 + 2.5 * atr_st
    lower_band = hl2 - 2.5 * atr_st

    # ── Supertrend core loop ──
    supertrend = np.empty(n)
    supertrend[:10] = np.nan
    start = 9  # period - 1
    supertrend[start] = lower_band[start]
    direction = 1
    prev_lb = lower_band[start]
    prev_ub = upper_band[start]
    prev_close = close[start]

    for i in range(start + 1, n):
        lb = lower_band[i]
        ub = upper_band[i]

        if lb <= prev_lb and prev_close >= prev_lb:
            lb = prev_lb
            lower_band[i] = lb
        if ub >= prev_ub and prev_close <= prev_ub:
            ub = prev_ub
            upper_band[i] = ub

        if direction == 1:
            if close[i] < lb:
                direction = -1
        else:
            if close[i] > ub:
                direction = 1

        supertrend[i] = lb if direction == 1 else ub
        prev_lb = lb
        prev_ub = ub
        prev_close = close[i]

    # ── ST_Distance (vectorized) ──
    st_distance = (close - supertrend) / close

    # ── ATR_14 (simple rolling mean of TR) ──
    atr_14 = np.empty(n)
    atr_14[:13] = np.nan
    # Cumsum trick for rolling mean
    cs = np.cumsum(tr)
    atr_14[13] = cs[13] / 14.0
    for i in range(14, n):
        atr_14[i] = atr_14[i - 1] + (tr[i] - tr[i - 14]) / 14.0

    return supertrend, st_distance, atr_14


def process_symbol_from_cache(symbol):
    """Read 5m data from local cache, resample to 1h, calculate indicators, save CSV."""
    cache_path = os.path.join(CACHE_DIR_1H, f"{symbol}.NSE.5min.parquet")
    if not os.path.exists(cache_path):
        return symbol, None

    try:
        df_5m = pd.read_parquet(cache_path, columns=["date", "open", "high", "low", "close", "volume"])
    except Exception:
        print(f"  {symbol}: corrupted cache, deleting {cache_path}")
        os.remove(cache_path)
        return symbol, None
    if df_5m.empty or "date" not in df_5m.columns:
        return symbol, None

    df_1h = resample_5m_to_1h(df_5m)
    n = len(df_1h)
    if n == 0:
        return symbol, None

    high = df_1h["high"].values.astype(np.float64)
    low = df_1h["low"].values.astype(np.float64)
    close = df_1h["close"].values.astype(np.float64)

    supertrend, st_distance, atr_14 = calculate_indicators_np(high, low, close, n)

    df_1h["Supertrend_1H"] = supertrend
    df_1h["ST_Distance"] = st_distance
    df_1h["ATR_14"] = atr_14

    out_path = os.path.join(OUTPUT_DIR_1H, f"{symbol}.csv")
    df_1h.to_csv(out_path, index=False)
    return symbol, n


def run_1h_calculations():
    symbols = load_symbols()
    print(f"Loaded {len(symbols)} symbols from {STOCK_UNIVERSE_CSV}")

    # Step 1: Download only universe symbols to cache (skips already cached)
    download_all(symbols)

    # Step 2: Calculate from cache
    os.makedirs(OUTPUT_DIR_1H, exist_ok=True)

    processed = 0
    skipped = []

    for sym in symbols:
        symbol, bar_count = process_symbol_from_cache(sym)
        if bar_count is None:
            skipped.append(symbol)
        else:
            processed += 1
            if processed % 50 == 0:
                print(f"[{processed}/{len(symbols)}] processed...")

    print(f"\nDone. Processed: {processed}, Skipped: {len(skipped)}")
    if skipped:
        print(f"Skipped symbols (no cache found): {skipped}")


if __name__ == "__main__":
    run_1h_calculations()
