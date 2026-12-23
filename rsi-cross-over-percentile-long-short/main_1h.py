import os
import pandas as pd
from config import STOCK_UNIVERSE_CSV, SOURCE_DIR_1H, OUTPUT_DIR, PRICE_LOOKUP_PARQUET, TIMEFRAME


def load_symbols():
    df = pd.read_csv(STOCK_UNIVERSE_CSV)
    return df["Symbol"].unique().tolist()


def calculate_rsi(series, period=14):
    delta = series.diff()
    gain = delta.where(delta > 0, 0.0)
    loss = (-delta).where(delta < 0, 0.0)
    avg_gain = gain.ewm(alpha=1 / period, min_periods=period).mean()
    avg_loss = loss.ewm(alpha=1 / period, min_periods=period).mean()
    rs = avg_gain / avg_loss
    return 100 - (100 / (1 + rs))


def process_stock(symbol):
    filepath = os.path.join(SOURCE_DIR_1H, f"{symbol}.csv")
    if not os.path.exists(filepath):
        return None

    df = pd.read_csv(filepath)
    df = df[["date", "open", "high", "low", "close"]].copy()
    df["date"] = pd.to_datetime(df["date"])
    df = df.sort_values("date").reset_index(drop=True)

    # Resample to configured timeframe if not 1H
    if TIMEFRAME != "1H":
        df = (
            df.set_index("date")
            .resample(TIMEFRAME.upper().replace("H", "h"))
            .agg({"open": "first", "high": "max", "low": "min", "close": "last"})
            .dropna()
            .reset_index()
        )

    # 200-period SMA of close
    df["200MA"] = df["close"].rolling(window=200).mean()

    # RSI(14) of the 200MA
    df["RSI_14_200MA"] = calculate_rsi(df["200MA"], period=14)

    # 21-period SMA of RSI_14_200MA
    df["AVG_RSI_14_200MA"] = df["RSI_14_200MA"].rolling(window=21).mean()

    # Cross signals
    prev_rsi = df["RSI_14_200MA"].shift(1)
    prev_avg = df["AVG_RSI_14_200MA"].shift(1)
    curr_rsi = df["RSI_14_200MA"]
    curr_avg = df["AVG_RSI_14_200MA"]

    # cross_down: RSI crosses below AVG and RSI > 60
    cross_down = (prev_rsi >= prev_avg) & (curr_rsi < curr_avg) & (curr_rsi > 60)
    df["cross_down"] = cross_down.map({True: "TRUE", False: ""})

    # cross_up: RSI crosses above AVG and RSI < 30
    cross_up = (prev_rsi <= prev_avg) & (curr_rsi > curr_avg) & (curr_rsi < 30)
    df["cross_up"] = cross_up.map({True: "TRUE", False: ""})

    # Pair A→B and calculate price change %
    price_change = [None] * len(df)
    a_idx = None
    for i in range(len(df)):
        if df.loc[i, "cross_down"] == "TRUE":
            a_idx = i
        elif df.loc[i, "cross_up"] == "TRUE" and a_idx is not None:
            close_a = df.loc[a_idx, "close"]
            close_b = df.loc[i, "close"]
            price_change[i] = round(((close_b - close_a) / close_a) * 100, 2)
            a_idx = None  # reset so each A pairs with one B
    df["price_change_pct"] = price_change

    return df


def main():
    symbols = load_symbols()
    print(f"Loaded {len(symbols)} symbols from {STOCK_UNIVERSE_CSV}")
    print(f"Timeframe: {TIMEFRAME} → output: {OUTPUT_DIR}/")

    os.makedirs(OUTPUT_DIR, exist_ok=True)

    processed = 0
    skipped = []
    for symbol in symbols:
        result = process_stock(symbol)
        if result is None:
            skipped.append(symbol)
            continue
        out_path = os.path.join(OUTPUT_DIR, f"{symbol}.csv")
        result.to_csv(out_path, index=False)
        processed += 1
        if processed % 50 == 0:
            print(f"Processed: {processed}")

    print(f"Done. Processed: {processed}, Skipped: {len(skipped)}")
    if skipped:
        print(f"Skipped symbols (not found in {SOURCE_DIR_1H}): {skipped}")


def build_price_lookup():
    """Build price_lookup parquet with (symbol, date, close) from all output files."""
    symbols = load_symbols()
    print(f"Building price lookup from {OUTPUT_DIR}/...")

    frames = []
    for symbol in symbols:
        path = os.path.join(OUTPUT_DIR, f"{symbol}.csv")
        if not os.path.exists(path):
            continue
        df = pd.read_csv(path, usecols=["date", "close"])
        df["symbol"] = symbol
        frames.append(df[["symbol", "date", "close"]])

    combined = pd.concat(frames, ignore_index=True)
    combined["date"] = pd.to_datetime(combined["date"])
    combined.to_parquet(PRICE_LOOKUP_PARQUET, index=False)
    print(f"Saved {len(combined)} rows to {PRICE_LOOKUP_PARQUET}")


if __name__ == "__main__":
    main()
    build_price_lookup()
