import os
import pyotp
import pandas as pd
import numpy as np
from datetime import datetime, timedelta
from SmartApi import SmartConnect
from dotenv import load_dotenv

load_dotenv()

API_KEY = os.getenv("ANGEL_API_KEY")
CLIENT_ID = os.getenv("ANGEL_CLIENT_ID")
PASSWORD = os.getenv("ANGEL_PASSWORD")
TOTP_SECRET = os.getenv("ANGEL_TOTP_SECRET")

# Nifty 50 token and symbol
NIFTY_TOKEN = "99926000"
NIFTY_SYMBOL = "NIFTY"
EXCHANGE = "NSE"


def login():
    obj = SmartConnect(api_key=API_KEY)
    totp = pyotp.TOTP(TOTP_SECRET).now()
    data = obj.generateSession(CLIENT_ID, PASSWORD, totp)
    if data["status"]:
        print(f"Login successful. Client: {CLIENT_ID}")
    else:
        raise Exception(f"Login failed: {data}")
    return obj


def fetch_nifty_5min_data(obj, days=5):
    """Fetch Nifty 50 5-minute candle data."""
    to_date = datetime.now()
    from_date = to_date - timedelta(days=days)

    params = {
        "exchange": EXCHANGE,
        "symboltoken": NIFTY_TOKEN,
        "interval": "FIVE_MINUTE",
        "fromdate": from_date.strftime("%Y-%m-%d %H:%M"),
        "todate": to_date.strftime("%Y-%m-%d %H:%M"),
    }

    data = obj.getCandleData(params)
    if data["status"]:
        df = pd.DataFrame(
            data["data"],
            columns=["timestamp", "open", "high", "low", "close", "volume"],
        )
        df["timestamp"] = pd.to_datetime(df["timestamp"]).dt.tz_localize(None)
        df = df.sort_values("timestamp").reset_index(drop=True)
        print(f"Fetched {len(df)} candles from {df['timestamp'].iloc[0]} to {df['timestamp'].iloc[-1]}")
        return df
    else:
        raise Exception(f"Failed to fetch data: {data}")


def calc_angle(series, lookback=5):
    """Calculate angle of MA slope in degrees using arctan over lookback periods."""
    slope = (series - series.shift(lookback)) / lookback
    angle = np.degrees(np.arctan(slope))
    return angle


def calculate_momentum_acceleration(df, ma_period=21):
    """
    Calculate MAs, momentum, acceleration, and MA angles on 5-min data.
    """
    # Moving averages
    # MA5 resets each day (no previous day candles used)
    df["MA5"] = df.groupby(df["timestamp"].dt.date)["close"].transform(
        lambda x: x.rolling(window=5).mean()
    )
    df["EMA11"] = df["close"].ewm(span=11, adjust=False).mean()
    df["MA21"] = df["close"].rolling(window=ma_period).mean()

    # Momentum: distance of price from 21MA
    df["momentum"] = df["close"] - df["MA21"]

    # Acceleration: change in momentum (1st derivative of momentum)
    df["acceleration"] = df["momentum"].diff()

    # Normalized versions (percentage based)
    df["momentum_pct"] = (df["momentum"] / df["MA21"]) * 100
    df["acceleration_pct"] = df["momentum_pct"].diff()

    # Angles of MAs (slope over 5 periods, in degrees)
    # MA5 angle also resets per day since MA5 resets per day
    df["MA5_angle"] = df.groupby(df["timestamp"].dt.date)["MA5"].transform(
        lambda x: calc_angle(x)
    )
    df["EMA11_angle"] = calc_angle(df["EMA11"])
    df["MA21_angle"] = calc_angle(df["MA21"])

    return df


def print_summary(df):
    latest = df.dropna(subset=["acceleration", "MA5_angle"]).tail(10)
    print("\n--- Last 10 candles: MAs, Momentum, Acceleration & Angles (5min) ---\n")
    print(
        latest[["timestamp", "close", "MA5", "EMA11", "MA21",
                "momentum", "acceleration", "MA5_angle", "EMA11_angle", "MA21_angle"]]
        .to_string(index=False, float_format="%.2f")
    )

    last = latest.iloc[-1]
    print(f"\n--- Current State ---")
    print(f"Close:          {last['close']:.2f}")
    print(f"MA5:            {last['MA5']:.2f}  (angle: {last['MA5_angle']:.2f}°)")
    print(f"EMA11:          {last['EMA11']:.2f}  (angle: {last['EMA11_angle']:.2f}°)")
    print(f"MA21:           {last['MA21']:.2f}  (angle: {last['MA21_angle']:.2f}°)")
    print(f"Momentum:       {last['momentum']:.2f} ({last['momentum_pct']:.3f}%)")
    print(f"Acceleration:   {last['acceleration']:.2f} ({last['acceleration_pct']:.3f}%)")

    if last["momentum"] > 0 and last["acceleration"] > 0:
        print("Signal:         BULLISH (price above MA, momentum increasing)")
    elif last["momentum"] > 0 and last["acceleration"] < 0:
        print("Signal:         WEAKENING BULL (price above MA, momentum fading)")
    elif last["momentum"] < 0 and last["acceleration"] < 0:
        print("Signal:         BEARISH (price below MA, momentum decreasing)")
    elif last["momentum"] < 0 and last["acceleration"] > 0:
        print("Signal:         WEAKENING BEAR (price below MA, momentum recovering)")


def main():
    obj = login()
    df = fetch_nifty_5min_data(obj, days=50)
    df = calculate_momentum_acceleration(df, ma_period=21)
    print_summary(df)
    df.to_csv("nifty50_momentum.csv", index=False)
    print("\nData saved to nifty50_momentum.csv")


if __name__ == "__main__":
    main()
