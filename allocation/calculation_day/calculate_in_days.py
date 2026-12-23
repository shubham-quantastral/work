import os
import pandas as pd
from config import OHLC_DAY, UNIVERSE_CSV, OUTPUT_DIR_DAY, CACHE_DIR_DAY


def load_symbols():
    df = pd.read_csv(UNIVERSE_CSV)
    return df["Symbol"].unique().tolist()


def load_ohlcv_day():
    os.makedirs(CACHE_DIR_DAY, exist_ok=True)
    cache_file = os.path.join(CACHE_DIR_DAY, "ohlcv_cache.parquet")

    if os.path.exists(cache_file):
        size_mb = os.path.getsize(cache_file) / (1024 * 1024)
        print(f"Loading from cache: {cache_file} ({size_mb:.1f} MB)")
        return pd.read_parquet(cache_file)

    import s3fs
    from config import S3_BUCKET

    fs = s3fs.S3FileSystem(
        key=os.getenv("AWS_ACCESS_KEY_ID"),
        secret=os.getenv("AWS_SECRET_ACCESS_KEY"),
        client_kwargs={"region_name": os.getenv("AWS_REGION", "ap-south-1")},
    )

    s3_key = f"{S3_BUCKET}/{OHLC_DAY}"
    file_size = fs.info(s3_key)["size"]
    size_mb = file_size / (1024 * 1024)
    print(f"Downloading OHLC_DAY from S3: {size_mb:.1f} MB")

    with fs.open(s3_key, "rb") as remote_f:
        downloaded = 0
        chunks = []
        while True:
            chunk = remote_f.read(8 * 1024 * 1024)
            if not chunk:
                break
            downloaded += len(chunk)
            pct = (downloaded / file_size) * 100
            print(f"\r  Downloaded: {downloaded / (1024*1024):.1f} / {size_mb:.1f} MB ({pct:.0f}%)", end="", flush=True)
            chunks.append(chunk)
        print()

    raw_bytes = b"".join(chunks)
    with open(cache_file, "wb") as f:
        f.write(raw_bytes)
    print(f"Cached to: {cache_file}")

    import io
    df = pd.read_parquet(io.BytesIO(raw_bytes))
    return df


def calculate_day_indicators(ohlcv, symbol):
    """Calculate daily indicators for a single stock.

    Structural Strength = (High_90 - Low_252) / Low_252
    Pullback = (High_90 - Low_90) / High_90 * ER90
    Volatility_15 = ATR_15 / Close
    """
    stock_df = ohlcv[ohlcv["SYMBOL"] == symbol].copy()
    if stock_df.empty:
        return None

    stock_df = stock_df.sort_values("DATE_YYMMDD").reset_index(drop=True)

    # Rolling highs and lows
    stock_df["High_90"] = stock_df["HIGH"].rolling(window=90).max()
    stock_df["Low_90"] = stock_df["LOW"].rolling(window=90).min()
    stock_df["Low_252"] = stock_df["LOW"].rolling(window=252).min()

    # Structural Strength
    stock_df["Structural_Strength"] = (stock_df["High_90"] - stock_df["Low_252"]) / stock_df["Low_252"]

    # Efficiency Ratio (ER) over 90 days for Pullback calc
    price_change_90 = (stock_df["CLOSE"] - stock_df["CLOSE"].shift(90)).abs()
    daily_change = stock_df["CLOSE"].diff().abs()
    sum_daily_change_90 = daily_change.rolling(window=90).sum()
    stock_df["ER_90"] = price_change_90 / sum_daily_change_90

    # Pullback
    stock_df["Pullback"] = ((stock_df["High_90"] - stock_df["CLOSE"]) / stock_df["High_90"]) * stock_df["ER_90"]

    # ATR 15
    high_low = stock_df["HIGH"] - stock_df["LOW"]
    high_prev_close = (stock_df["HIGH"] - stock_df["CLOSE"].shift(1)).abs()
    low_prev_close = (stock_df["LOW"] - stock_df["CLOSE"].shift(1)).abs()
    true_range = pd.concat([high_low, high_prev_close, low_prev_close], axis=1).max(axis=1)
    stock_df["ATR_15"] = true_range.rolling(window=15).mean()

    # Volatility_15
    stock_df["Volatility_15"] = stock_df["ATR_15"] / stock_df["CLOSE"]

    return stock_df


def run_day_calculations():
    symbols = load_symbols()
    print(f"Loaded {len(symbols)} symbols from {UNIVERSE_CSV}")

    print("Loading OHLCV day data...")
    ohlcv = load_ohlcv_day()
    print(f"OHLCV shape: {ohlcv.shape}")

    os.makedirs(OUTPUT_DIR_DAY, exist_ok=True)

    processed = 0
    skipped = []
    for symbol in symbols:
        result = calculate_day_indicators(ohlcv, symbol)
        if result is None:
            skipped.append(symbol)
            continue
        out_path = os.path.join(OUTPUT_DIR_DAY, f"{symbol}.csv")
        result.to_csv(out_path, index=False)
        processed += 1
        print(f"Processed: {processed} - {symbol}")

    print(f"\nDone. Processed: {processed}, Skipped: {len(skipped)}")
    if skipped:
        print(f"Skipped symbols (not found in OHLCV): {skipped}")
