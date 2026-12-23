"""
Real-time 15-second OHLCV candle builder for NIFTY 50 using Angel One WebSocket V2.

Connects directly to Angel One's SmartStream WebSocket (binary protocol),
receives live ticks, aggregates them into 15-second candles, computes
indicators, and appends to CSV.
"""

import json
import os
import struct
import threading
import time
from datetime import datetime, timedelta

import numpy as np
import pandas as pd
import pyotp
import websocket
from dotenv import load_dotenv
from logzero import logger
from SmartApi import SmartConnect

import config

load_dotenv()

# ── Settings ────────────────────────────────────────────────────────────────
CANDLE_INTERVAL_SEC = 15
OUTPUT_FILE = config.OUTPUT_FILE
SYMBOL_TOKEN = config.INSTRUMENT["symboltoken"]

# Angel One WebSocket V2 endpoint
WS_URL = "wss://smartapisocket.angelone.in/smart-stream"

# Exchange type codes for WebSocket V2
EXCHANGE_TYPES = {
    "NSE": 1,    # nse_cm
    "NFO": 2,    # nse_fo
    "BSE": 3,    # bse_cm
    "BFO": 4,    # bse_fo
    "MCX": 5,    # mcx_fo
    "NCX": 7,    # ncx_fo
    "CDS": 13,   # cde_fo
}

# Subscription modes
MODE_LTP = 1
MODE_QUOTE = 2
MODE_SNAP_QUOTE = 3

EXCHANGE_CODE = EXCHANGE_TYPES.get(config.INSTRUMENT["exchange"], 1)
SUB_MODE = MODE_QUOTE  # Quote mode gives us LTP + volume

# ── Global state ────────────────────────────────────────────────────────────
current_candle = {
    "open": None,
    "high": None,
    "low": None,
    "close": None,
    "volume": 0,
    "prev_volume": 0,  # track cumulative volume to compute per-candle volume
    "tick_count": 0,
}
candle_lock = threading.Lock()
candle_start_time = None
all_candles = []


def login():
    """Authenticate and return SmartConnect obj, client_id, auth_token, feed_token, api_key."""
    api_key = os.getenv("ANGEL_API_KEY")
    client_id = os.getenv("ANGEL_CLIENT_ID")
    pin = os.getenv("ANGEL_PIN")
    totp_secret = os.getenv("ANGEL_TOTP_SECRET")

    smart_api = SmartConnect(api_key)
    totp = pyotp.TOTP(totp_secret).now()
    data = smart_api.generateSession(client_id, pin, totp)

    if not data["status"]:
        raise Exception(f"Login failed: {data}")

    auth_token = data["data"]["jwtToken"]
    feed_token = smart_api.getfeedToken()
    logger.info("Logged in. Tokens obtained.")
    return smart_api, client_id, auth_token, feed_token, api_key


def align_to_15sec(dt):
    """Round down a datetime to the nearest 15-second boundary."""
    sec = dt.second
    aligned_sec = (sec // CANDLE_INTERVAL_SEC) * CANDLE_INTERVAL_SEC
    return dt.replace(second=aligned_sec, microsecond=0)


def _flush_candle_locked():
    """Flush current candle (must be called with candle_lock held)."""
    global current_candle, candle_start_time

    if current_candle["open"] is None:
        return

    candle = {
        "timestamp": candle_start_time.strftime("%Y-%m-%d %H:%M:%S"),
        "open": current_candle["open"],
        "high": current_candle["high"],
        "low": current_candle["low"],
        "close": current_candle["close"],
        "volume": current_candle["volume"],
    }
    all_candles.append(candle)
    logger.info(
        f"Candle: {candle['timestamp']} | "
        f"O={candle['open']} H={candle['high']} L={candle['low']} C={candle['close']} "
        f"V={candle['volume']} ({current_candle['tick_count']} ticks)"
    )

    # Reset
    current_candle["open"] = None
    current_candle["high"] = None
    current_candle["low"] = None
    current_candle["close"] = None
    current_candle["volume"] = 0
    current_candle["tick_count"] = 0


def flush_candle():
    """Save current candle to list and reset."""
    with candle_lock:
        _flush_candle_locked()


def update_candle(ltp, volume=0):
    """Update current candle with a new tick."""
    global candle_start_time

    now = datetime.now()
    aligned = align_to_15sec(now)

    with candle_lock:
        if candle_start_time is None or aligned > candle_start_time:
            if candle_start_time is not None:
                _flush_candle_locked()
            candle_start_time = aligned

        if current_candle["open"] is None:
            current_candle["open"] = ltp
            current_candle["high"] = ltp
            current_candle["low"] = ltp
        else:
            current_candle["high"] = max(current_candle["high"], ltp)
            current_candle["low"] = min(current_candle["low"], ltp)

        current_candle["close"] = ltp
        current_candle["volume"] = volume  # cumulative exchange volume for this candle
        current_candle["tick_count"] += 1


def candle_timer_loop():
    """Periodically flush candles every 15 seconds on the boundary."""
    while True:
        now = datetime.now()
        next_boundary = align_to_15sec(now) + timedelta(seconds=CANDLE_INTERVAL_SEC)
        sleep_secs = (next_boundary - now).total_seconds()
        if sleep_secs > 0:
            time.sleep(sleep_secs + 0.1)
        flush_candle()
        save_candles_to_csv()


def parse_binary_tick(data):
    """
    Parse Angel One WebSocket V2 binary tick data.

    Quote mode (mode=2) binary layout:
      Offset  Size  Field
      0       1     subscription_mode (uint8)
      1       1     exchange_type (uint8)
      2       25    token (string, null-padded)
      27      8     sequence_number (int64 LE)
      35      8     exchange_timestamp (int64 LE, ms since epoch)
      43      8     ltp (int64 LE, /100)
      51      8     last_traded_qty (int64 LE)
      59      8     avg_traded_price (int64 LE, /100)
      67      8     volume (int64 LE)
      75      8     total_buy_qty (double LE)
      83      8     total_sell_qty (double LE)
      91      8     open (int64 LE, /100)
      99      8     high (int64 LE, /100)
      107     8     low (int64 LE, /100)
      115     8     close (int64 LE, /100)
    """
    if len(data) < 43:
        return None

    mode = struct.unpack("<B", data[0:1])[0]
    token = data[2:27].decode("utf-8").rstrip("\x00").strip()
    ltp = struct.unpack("<q", data[43:51])[0] / 100.0

    result = {"mode": mode, "token": token, "ltp": ltp}

    if mode >= MODE_QUOTE and len(data) >= 123:
        result["last_traded_qty"] = struct.unpack("<q", data[51:59])[0]
        result["avg_price"] = struct.unpack("<q", data[59:67])[0] / 100.0
        result["volume"] = struct.unpack("<q", data[67:75])[0]
        result["total_buy_qty"] = struct.unpack("<d", data[75:83])[0]
        result["total_sell_qty"] = struct.unpack("<d", data[83:91])[0]
        result["open"] = struct.unpack("<q", data[91:99])[0] / 100.0
        result["high"] = struct.unpack("<q", data[99:107])[0] / 100.0
        result["low"] = struct.unpack("<q", data[107:115])[0] / 100.0
        result["close"] = struct.unpack("<q", data[115:123])[0] / 100.0

    return result


def compute_indicators(df):
    """Compute indicators on the dataframe."""
    if len(df) < config.MA_LONG:
        return df

    df["3MA"] = df["close"].rolling(window=config.MA_SHORT).mean()
    df["9EMA"] = df["close"].ewm(span=config.EMA_MID, adjust=False).mean()
    df["18MA"] = df["close"].rolling(window=config.MA_LONG).mean()

    n = config.ANGLE_WINDOW - 1
    df["angle_3MA"] = np.degrees(np.arctan((df["3MA"] - df["3MA"].shift(n)) / n))
    df["angle_9EMA"] = np.degrees(np.arctan((df["9EMA"] - df["9EMA"].shift(n)) / n))
    df["angle_18MA"] = np.degrees(np.arctan((df["18MA"] - df["18MA"].shift(n)) / n))

    df["signal"] = ""
    angle = df["angle_3MA"]
    prev_angle = angle.shift(1)
    df.loc[(angle > 0) & (prev_angle <= 0), "signal"] = "V"
    df.loc[(angle < 0) & (prev_angle >= 0), "signal"] = "inverted V"

    df["dist_to_3MA"] = df["close"] - df["3MA"]
    df["dist_to_9EMA"] = df["close"] - df["9EMA"]
    df["dist_to_18MA"] = df["close"] - df["18MA"]

    return df


def save_candles_to_csv():
    """Save accumulated candles to CSV, merging with existing data."""
    if not all_candles:
        return

    out_path = os.path.join(os.path.dirname(__file__), OUTPUT_FILE)

    new_df = pd.DataFrame(all_candles)
    new_df.set_index("timestamp", inplace=True)

    if os.path.exists(out_path):
        existing_df = pd.read_csv(out_path, index_col="timestamp")
        ohlc_cols = ["open", "high", "low", "close", "volume"]
        combined = pd.concat([existing_df[ohlc_cols], new_df[ohlc_cols]])
        combined = combined[~combined.index.duplicated(keep="last")]
        combined.sort_index(inplace=True)
    else:
        combined = new_df[["open", "high", "low", "close", "volume"]].copy()

    combined = compute_indicators(combined)
    combined.to_csv(out_path)
    logger.info(f"Saved {len(combined)} rows to {out_path}")


def main():
    smart_api, client_id, auth_token, feed_token, api_key = login()

    # Start candle flush timer in background
    timer_thread = threading.Thread(target=candle_timer_loop, daemon=True)
    timer_thread.start()

    # ── WebSocket callbacks ──────────────────────────────────────────────────

    def on_open(ws):
        logger.info("WebSocket connected. Subscribing to NIFTY...")
        # Subscribe request: action 1 = subscribe
        subscribe_msg = {
            "correlationID": "nifty_15sec",
            "action": 1,  # subscribe
            "params": {
                "mode": SUB_MODE,
                "tokenList": [
                    {"exchangeType": EXCHANGE_CODE, "tokens": [SYMBOL_TOKEN]}
                ],
            },
        }
        ws.send(json.dumps(subscribe_msg))
        logger.info(f"Subscribed: exchange={EXCHANGE_CODE}, token={SYMBOL_TOKEN}, mode={SUB_MODE}")

    def on_message(ws, message):
        if isinstance(message, bytes):
            tick = parse_binary_tick(message)
            if tick and tick["ltp"] > 0:
                vol = tick.get("volume", 0)
                update_candle(tick["ltp"], vol)
        else:
            # Text message (e.g. subscription confirmation)
            logger.info(f"Text message: {message}")

    def on_error(ws, error):
        logger.error(f"WebSocket error: {error}")

    def on_close(ws, close_status_code, close_msg):
        logger.warning(f"WebSocket closed: {close_status_code} {close_msg}")
        flush_candle()
        save_candles_to_csv()

    # ── Connect ──────────────────────────────────────────────────────────────

    headers = {
        "Authorization": auth_token,
        "x-api-key": api_key,
        "x-client-code": client_id,
        "x-feed-token": feed_token,
    }

    ws = websocket.WebSocketApp(
        WS_URL,
        header=headers,
        on_open=on_open,
        on_message=on_message,
        on_error=on_error,
        on_close=on_close,
    )

    logger.info("Connecting WebSocket...")
    try:
        ws.run_forever(ping_interval=30, ping_timeout=10)
    except KeyboardInterrupt:
        logger.info("Interrupted. Saving final data...")
        flush_candle()
        save_candles_to_csv()
    finally:
        try:
            smart_api.terminateSession(client_id)
            logger.info("Session terminated.")
        except Exception:
            pass


if __name__ == "__main__":
    main()
