import os
import pandas as pd
from dotenv import load_dotenv
from config import S3_EQ_PATH, STOCK_UNIVERSE_CSV, OUTPUT_DIR, CACHE_DIR

load_dotenv()

def load_symbols():
    df = pd.read_csv(STOCK_UNIVERSE_CSV)
    return df["Symbol"].unique().tolist()

def load_ohlcv():
    os.makedirs(CACHE_DIR, exist_ok=True)
    cache_file = os.path.join(CACHE_DIR, "ohlcv_cache.parquet")

    if os.path.exists(cache_file):
        size_mb = os.path.getsize(cache_file) / (1024 * 1024)
        print(f"Loading from cache: {cache_file} ({size_mb:.1f} MB)")
        return pd.read_parquet(cache_file)

    import s3fs
    fs = s3fs.S3FileSystem(
        key=os.getenv("AWS_ACCESS_KEY_ID"),
        secret=os.getenv("AWS_SECRET_ACCESS_KEY"),
        client_kwargs={"region_name": os.getenv("AWS_REGION", "ap-south-1")},
    )

    s3_key = S3_EQ_PATH.replace("s3://", "")
    file_size = fs.info(s3_key)["size"]
    size_mb = file_size / (1024 * 1024)
    print(f"Downloading from S3: {size_mb:.1f} MB")

    with fs.open(s3_key, "rb") as remote_f:
        downloaded = 0
        chunks = []
        while True:
            chunk = remote_f.read(8 * 1024 * 1024)  # 8 MB chunks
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

def calculate_rsi(series, period=21):
    delta = series.diff()
    gain = delta.where(delta > 0, 0.0)
    loss = (-delta).where(delta < 0, 0.0)
    avg_gain = gain.ewm(alpha=1 / period, min_periods=period).mean()
    avg_loss = loss.ewm(alpha=1 / period, min_periods=period).mean()
    rs = avg_gain / avg_loss
    return 100 - (100 / (1 + rs))

def calculate_ma(df, symbol):
    stock_df = df[df["SYMBOL"] == symbol].copy()
    if stock_df.empty:
        return None
    stock_df = stock_df.sort_values("DATE_YYMMDD")
    stock_df["50MA"] = stock_df["CLOSE"].rolling(window=50).mean()
    stock_df["200MA"] = stock_df["CLOSE"].rolling(window=200).mean()
    stock_df["RSI_21"] = calculate_rsi(stock_df["CLOSE"], period=21)
    stock_df["RSI_50MA"] = stock_df["RSI_21"].rolling(window=50).mean()
    stock_df["RSI_200MA"] = stock_df["RSI_21"].rolling(window=200).mean()
    stock_df["RSI_200MA_SLOPE"] = stock_df["RSI_200MA"].diff()
    return stock_df

def main():
    symbols = load_symbols()
    print(f"Loaded {len(symbols)} symbols from {STOCK_UNIVERSE_CSV}")

    print("Loading OHLCV data from S3...")
    ohlcv = load_ohlcv()
    print(f"OHLCV shape: {ohlcv.shape}")

    os.makedirs(OUTPUT_DIR, exist_ok=True)

    processed = 0
    skipped = []
    for symbol in symbols:
        result = calculate_ma(ohlcv, symbol)
        if result is None:
            skipped.append(symbol)
            continue
        out_path = os.path.join(OUTPUT_DIR, f"{symbol}.csv")
        result.to_csv(out_path, index=False)
        processed += 1
        print(f"Processed: {processed}")

    print(f"Processed: {processed}, Skipped: {len(skipped)}")
    if skipped:
        print(f"Skipped symbols (not found in OHLCV): {skipped}")

if __name__ == "__main__":
    main()
