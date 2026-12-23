import os
import pandas as pd
import s3fs
from concurrent.futures import ThreadPoolExecutor, as_completed
from dotenv import load_dotenv
from config import OHLC_5M, STOCK_UNIVERSE_CSV, OUTPUT_DIR_1H

load_dotenv()


def get_s3fs():
    return s3fs.S3FileSystem(
        key=os.getenv("AWS_ACCESS_KEY_ID"),
        secret=os.getenv("AWS_SECRET_ACCESS_KEY"),
        client_kwargs={"region_name": os.getenv("AWS_REGION", "ap-south-1")},
    )


def load_symbols():
    df = pd.read_csv(STOCK_UNIVERSE_CSV)
    return df["Symbol"].unique().tolist()


def resample_5m_to_1h(df):
    """Resample 5-minute OHLCV data to 1-hour bars."""
    df = df.sort_values("date")
    # Convert to IST and filter market hours (9:15 to 15:30)
    df["date"] = df["date"].dt.tz_convert("Asia/Kolkata")
    df = df[(df["date"].dt.time >= pd.Timestamp("09:15").time()) &
            (df["date"].dt.time <= pd.Timestamp("15:25").time())]
    df = df.set_index("date")
    ohlcv_1h = df.resample("1h", offset="15min").agg({
        "open": "first",
        "high": "max",
        "low": "min",
        "close": "last",
        "volume": "sum",
    }).dropna(subset=["open"])
    # Convert to IST string without timezone suffix for clean CSV output
    ohlcv_1h = ohlcv_1h.reset_index()
    ohlcv_1h["date"] = ohlcv_1h["date"].dt.strftime("%Y-%m-%d %H:%M:%S")
    return ohlcv_1h


def calculate_rsi(series, period=21):
    delta = series.diff()
    gain = delta.where(delta > 0, 0.0)
    loss = (-delta).where(delta < 0, 0.0)
    avg_gain = gain.ewm(alpha=1 / period, min_periods=period).mean()
    avg_loss = loss.ewm(alpha=1 / period, min_periods=period).mean()
    rs = avg_gain / avg_loss
    return 100 - (100 / (1 + rs))


def calculate_atr(df, period=14):
    high = df["high"]
    low = df["low"]
    prev_close = df["close"].shift(1)
    tr = pd.concat([
        high - low,
        (high - prev_close).abs(),
        (low - prev_close).abs(),
    ], axis=1).max(axis=1)
    return tr.rolling(window=period).mean()


def calculate_indicators(df):
    """Calculate MAs, RSI, ATR, and distance on 1-hour data."""
    df = df.sort_values("date")
    df["200MA"] = df["close"].rolling(window=200).mean()
    df["50MA"] = df["close"].rolling(window=50).mean()
    df["RSI_21"] = calculate_rsi(df["200MA"], period=21)
    df["RSI_200MA"] = df["RSI_21"].rolling(window=200).mean()
    df["RSI_50MA"] = df["RSI_21"].rolling(window=50).mean()
    df["ATR_14"] = calculate_atr(df, period=14)
    df["VOL_10H"] = df["close"].pct_change().rolling(window=10).std()
    df["DIST_CLOSE_200MA"] = ((df["close"] - df["200MA"]) / df["200MA"]) * 100
    df["RSI_200MA_SLOPE"] = df["RSI_200MA"].diff()
    return df


def process_symbol(symbol, fs, s3_prefix):
    """Download 5m data, resample to 1h, calculate indicators, save CSV."""
    s3_key = f"{s3_prefix}{symbol}.NSE.5min.parquet"
    try:
        with fs.open(s3_key, "rb") as f:
            df_5m = pd.read_parquet(f)
    except FileNotFoundError:
        return symbol, None

    if df_5m.empty or "date" not in df_5m.columns:
        return symbol, None

    df_1h = resample_5m_to_1h(df_5m)
    df_1h = calculate_indicators(df_1h)

    out_path = os.path.join(OUTPUT_DIR_1H, f"{symbol}.csv")
    df_1h.to_csv(out_path, index=False)
    return symbol, len(df_1h)


def main():
    symbols = load_symbols()
    print(f"Loaded {len(symbols)} symbols from {STOCK_UNIVERSE_CSV}")

    fs = get_s3fs()
    s3_prefix = OHLC_5M.replace("s3://", "")

    os.makedirs(OUTPUT_DIR_1H, exist_ok=True)

    processed = 0
    skipped = []

    with ThreadPoolExecutor(max_workers=10) as executor:
        futures = {
            executor.submit(process_symbol, sym, fs, s3_prefix): sym
            for sym in symbols
        }
        for future in as_completed(futures):
            symbol, bar_count = future.result()
            if bar_count is None:
                skipped.append(symbol)
            else:
                processed += 1
                print(f"[{processed}/{len(symbols)}] {symbol} — {bar_count} hourly bars")

    print(f"\nDone. Processed: {processed}, Skipped: {len(skipped)}")
    if skipped:
        print(f"Skipped symbols (not found in S3): {skipped}")


if __name__ == "__main__":
    main()
