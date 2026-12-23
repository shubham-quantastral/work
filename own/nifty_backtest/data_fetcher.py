# data_fetcher.py — Download 2 years NIFTY 5-min data from Angel One

import os
import time
import pyotp
import pandas as pd
from datetime import datetime, timedelta
from dotenv import load_dotenv
from SmartApi import SmartConnect
import config

load_dotenv()


def get_smart_api():
    api = SmartConnect(api_key=os.getenv("ANGEL_API_KEY"))
    totp = pyotp.TOTP(os.getenv("ANGEL_TOTP_SECRET")).now()
    data = api.generateSession(
        os.getenv("ANGEL_CLIENT_ID"),
        os.getenv("ANGEL_PASSWORD"),
        totp
    )
    if not data or data.get("status") == False:
        raise Exception(f"Login failed: {data}")
    print(f"Login successful: {data['data']['name']}")
    return api


def fetch_chunk(api, from_date, to_date):
    params = {
        "exchange": os.getenv("NIFTY_EXCHANGE", "NSE"),
        "symboltoken": os.getenv("NIFTY_SYMBOL_TOKEN", "99926000"),
        "interval": config.TIMEFRAME,
        "fromdate": from_date.strftime("%Y-%m-%d 09:15"),
        "todate": to_date.strftime("%Y-%m-%d 15:30"),
    }
    try:
        resp = api.getCandleData(params)
        if resp and resp.get("status") and resp.get("data"):
            return resp["data"]
    except Exception as e:
        print(f"  Error fetching {from_date} to {to_date}: {e}")
    return []


def fetch_all_data():
    api = get_smart_api()
    end_date = datetime.now()
    start_date = end_date - timedelta(days=config.LOOKBACK_DAYS)
    print(f"Fetching {config.TIMEFRAME} data: {start_date.date()} to {end_date.date()}")

    all_candles = []
    current = start_date

    while current < end_date:
        chunk_end = min(current + timedelta(days=config.FETCH_CHUNK_DAYS), end_date)
        print(f"  Chunk: {current.date()} to {chunk_end.date()}...", end=" ")
        candles = fetch_chunk(api, current, chunk_end)
        print(f"{len(candles)} candles")
        all_candles.extend(candles)
        current = chunk_end + timedelta(days=1)
        time.sleep(0.4)  # rate limit

    df = pd.DataFrame(all_candles, columns=["timestamp", "open", "high", "low", "close", "volume"])
    df["timestamp"] = pd.to_datetime(df["timestamp"]).dt.tz_localize(None)
    df = df.drop_duplicates(subset="timestamp").sort_values("timestamp").reset_index(drop=True)

    csv_path = "nifty_1min_data.csv"
    df.to_csv(csv_path, index=False)
    print(f"\nSaved {len(df)} candles to {csv_path}")
    print(f"Date range: {df['timestamp'].iloc[0]} to {df['timestamp'].iloc[-1]}")
    return df


if __name__ == "__main__":
    fetch_all_data()
