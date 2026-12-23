import os
from datetime import datetime, timedelta

import numpy as np
import pandas as pd
import pyotp
from dotenv import load_dotenv
from logzero import logger
from SmartApi import SmartConnect

import config

load_dotenv()


def login():
    """Authenticate with Angel One SmartAPI and return the connection object."""
    api_key = os.getenv("ANGEL_API_KEY")
    client_id = os.getenv("ANGEL_CLIENT_ID")
    pin = os.getenv("ANGEL_PIN")
    totp_secret = os.getenv("ANGEL_TOTP_SECRET")

    smart_api = SmartConnect(api_key)
    totp = pyotp.TOTP(totp_secret).now()
    data = smart_api.generateSession(client_id, pin, totp)

    if not data["status"]:
        raise Exception(f"Login failed: {data}")

    logger.info("Logged in successfully.")
    return smart_api, client_id


INTERVAL_MAX_DAYS = {
    "ONE_MINUTE": 30,
    "THREE_MINUTE": 60,
    "FIVE_MINUTE": 100,
    "TEN_MINUTE": 100,
    "FIFTEEN_MINUTE": 200,
    "THIRTY_MINUTE": 200,
    "ONE_HOUR": 400,
    "ONE_DAY": 2000,
}


def fetch_ohlc(smart_api):
    """Fetch historical OHLC data, chunking requests if needed."""
    interval = config.INSTRUMENT["interval"]
    max_days = INTERVAL_MAX_DAYS.get(interval, 100)
    total_days = config.LOOKBACK_DAYS

    today = datetime.now().replace(hour=15, minute=30, second=0, microsecond=0)
    to_date = today
    from_date = to_date - timedelta(days=total_days)

    all_candles = []
    chunk_start = from_date

    while chunk_start < to_date:
        chunk_end = min(chunk_start + timedelta(days=max_days), to_date)
        params = {
            "exchange": config.INSTRUMENT["exchange"],
            "symboltoken": config.INSTRUMENT["symboltoken"],
            "interval": interval,
            "fromdate": chunk_start.strftime("%Y-%m-%d 09:15"),
            "todate": chunk_end.strftime("%Y-%m-%d 15:30"),
        }

        try:
            candle_data = smart_api.getCandleData(params)
        except Exception as e:
            logger.warning(f"Chunk {chunk_start.date()} - {chunk_end.date()} failed: {e}")
            chunk_start = chunk_end
            continue

        if candle_data and candle_data.get("data"):
            all_candles.extend(candle_data["data"])
            logger.info(
                f"Fetched {len(candle_data['data'])} candles "
                f"({chunk_start.date()} to {chunk_end.date()})"
            )
        else:
            logger.warning(f"No data for {chunk_start.date()} - {chunk_end.date()}")

        chunk_start = chunk_end

    if not all_candles:
        raise Exception("No candle data fetched across all chunks.")

    df = pd.DataFrame(
        all_candles,
        columns=["timestamp", "open", "high", "low", "close", "volume"],
    )
    df["timestamp"] = (
        pd.to_datetime(df["timestamp"], utc=True)
        .dt.tz_convert("Asia/Kolkata")
        .dt.strftime("%Y-%m-%d %H:%M:%S")
    )
    df.drop_duplicates(subset="timestamp", inplace=True)
    df.sort_values("timestamp", inplace=True)
    df.set_index("timestamp", inplace=True)

    logger.info(f"Total candles fetched: {len(df)}")
    return df


def load_existing_data():
    """Load existing CSV if it exists, otherwise return None."""
    out_path = os.path.join(os.path.dirname(__file__), config.OUTPUT_FILE)
    if os.path.exists(out_path):
        df = pd.read_csv(out_path, index_col="timestamp")
        logger.info(f"Loaded existing file with {len(df)} rows.")
        return df
    return None


def merge_data(existing_df, new_df):
    """Append new data to existing, dropping duplicates by timestamp."""
    ohlc_cols = ["open", "high", "low", "close", "volume"]
    combined = pd.concat([existing_df[ohlc_cols], new_df[ohlc_cols]])
    combined = combined[~combined.index.duplicated(keep="last")]
    combined.sort_index(inplace=True)
    logger.info(f"Merged data: {len(combined)} total rows.")
    return combined


def compute_indicators(df):
    """Calculate 3MA, 9EMA, 18MA with angles, V-signals, and price distances."""
    # --- Moving Averages ---
    df["3MA"] = df["close"].rolling(window=config.MA_SHORT).mean()
    df["9EMA"] = df["close"].ewm(span=config.EMA_MID, adjust=False).mean()
    df["18MA"] = df["close"].rolling(window=config.MA_LONG).mean()

    # --- Angles (degrees) ---
    n = config.ANGLE_WINDOW - 1
    df["angle_3MA"] = np.degrees(np.arctan((df["3MA"] - df["3MA"].shift(n)) / n))
    df["angle_9EMA"] = np.degrees(np.arctan((df["9EMA"] - df["9EMA"].shift(n)) / n))
    df["angle_18MA"] = np.degrees(np.arctan((df["18MA"] - df["18MA"].shift(n)) / n))

    # --- V / Inverted-V signal based on 3MA angle sign change ---
    df["signal"] = ""
    angle = df["angle_3MA"]
    prev_angle = angle.shift(1)

    # First time positive after being negative → "V"
    df.loc[(angle > 0) & (prev_angle <= 0), "signal"] = "V"
    # First time negative after being positive → "inverted V"
    df.loc[(angle < 0) & (prev_angle >= 0), "signal"] = "inverted V"

    # --- Price distance from close to each MA ---
    df["dist_to_3MA"] = df["close"] - df["3MA"]
    df["dist_to_9EMA"] = df["close"] - df["9EMA"]
    df["dist_to_18MA"] = df["close"] - df["18MA"]

    return df


def save_to_csv(df):
    """Write the dataframe to CSV."""
    out_path = os.path.join(os.path.dirname(__file__), config.OUTPUT_FILE)
    df.to_csv(out_path)
    logger.info(f"Saved {len(df)} rows to {out_path}")


def main():
    smart_api, client_id = login()
    try:
        new_df = fetch_ohlc(smart_api)

        existing_df = load_existing_data()
        if existing_df is not None:
            df = merge_data(existing_df, new_df)
        else:
            df = new_df[["open", "high", "low", "close", "volume"]].copy()
            logger.info(f"Creating new file with {len(df)} rows.")

        df = compute_indicators(df)
        save_to_csv(df)
    finally:
        smart_api.terminateSession(client_id)
        logger.info("Session terminated.")


if __name__ == "__main__":
    main()
