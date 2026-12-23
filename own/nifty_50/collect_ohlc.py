"""
Nifty 50 15-second OHLC collector via Angel One WebSocket.
Mon–Fri, 9:15 AM – 3:30 PM IST.
Saves a dated Excel file at end of day and uploads to S3.

Usage: python collect_ohlc.py
  Waits for market open if started early, exits after 3:30 PM save.
"""

import json
import os
import struct
import threading
import time
from datetime import datetime, timedelta, time as dtime

import boto3
import pandas as pd
import pyotp
import pytz
import websocket
from dotenv import load_dotenv
from logzero import logger
from SmartApi import SmartConnect

import config

load_dotenv()

IST = pytz.timezone("Asia/Kolkata")
MARKET_OPEN = dtime(9, 15, 0)
MARKET_CLOSE = dtime(15, 30, 0)
CANDLE_SEC = 15

WS_URL = "wss://smartapisocket.angelone.in/smart-stream"
SYMBOL_TOKEN = config.INSTRUMENT["symboltoken"]
EXCHANGE_CODE = 1   # NSE cash segment
MODE_LTP = 1

# ── Global state ──────────────────────────────────────────────────────────────
candles = []
cur = {"open": None, "high": None, "low": None, "close": None}
cur_start = None
lock = threading.Lock()
ws_ref = None   # set in main so the close-monitor can stop it


# ── Helpers ───────────────────────────────────────────────────────────────────

def ist_now() -> datetime:
    return datetime.now(IST)


def is_weekday(dt: datetime) -> bool:
    return dt.weekday() < 5  # Mon=0 … Fri=4


def next_market_open(now: datetime) -> datetime:
    """Return the next 9:15 AM IST on a weekday, relative to now."""
    candidate = now.replace(hour=9, minute=15, second=0, microsecond=0)
    if now.time() >= MARKET_OPEN:
        candidate += timedelta(days=1)
    # Skip to Monday if we land on weekend
    while candidate.weekday() >= 5:
        candidate += timedelta(days=1)
    return candidate


def wait_for_market_open():
    """Block until market is open (Mon–Fri, 9:15–15:30 IST)."""
    while True:
        now = ist_now()
        if is_weekday(now) and MARKET_OPEN <= now.time() < MARKET_CLOSE:
            logger.info("Market is open. Starting collection.")
            return
        target = next_market_open(now)
        wait_secs = (target - now).total_seconds()
        logger.info(f"Market closed. Next open: {target.strftime('%Y-%m-%d %H:%M IST')} ({wait_secs:.0f}s)")
        # Sleep in chunks so a long wait is interruptible
        time.sleep(min(wait_secs, 60))


def align_15sec(dt: datetime) -> datetime:
    floored = (dt.second // CANDLE_SEC) * CANDLE_SEC
    return dt.replace(second=floored, microsecond=0)


# ── Candle building ───────────────────────────────────────────────────────────

def _flush_locked(ts: datetime):
    """Append cur candle to list. Must be called with lock held."""
    if cur["open"] is None:
        return
    candles.append({
        "time": ts.strftime("%Y-%m-%d %H:%M:%S"),
        "open": cur["open"],
        "high": cur["high"],
        "low": cur["low"],
        "close": cur["close"],
    })
    logger.info(
        f"Candle {ts.strftime('%H:%M:%S')} "
        f"O={cur['open']} H={cur['high']} L={cur['low']} C={cur['close']}"
    )
    cur["open"] = cur["high"] = cur["low"] = cur["close"] = None


def on_tick(ltp: float):
    global cur_start
    now = ist_now()
    aligned = align_15sec(now)

    with lock:
        if cur_start is None or aligned > cur_start:
            if cur_start is not None:
                _flush_locked(cur_start)
            cur_start = aligned

        if cur["open"] is None:
            cur["open"] = cur["high"] = cur["low"] = ltp
        else:
            if ltp > cur["high"]:
                cur["high"] = ltp
            if ltp < cur["low"]:
                cur["low"] = ltp
        cur["close"] = ltp


def flush_final():
    """Flush whatever partial candle remains."""
    with lock:
        if cur_start is not None and cur["open"] is not None:
            _flush_locked(cur_start)


# ── WebSocket binary parser ───────────────────────────────────────────────────

def parse_ltp(data: bytes) -> float | None:
    """
    Angel One SmartStream binary layout (all modes):
      43–50  ltp  int64 LE  /100
    Returns None if the packet is too short or LTP is zero.
    """
    if len(data) < 51:
        return None
    ltp = struct.unpack("<q", data[43:51])[0] / 100.0
    return ltp if ltp > 0 else None


# ── Save & upload ─────────────────────────────────────────────────────────────

def save_and_upload():
    if not candles:
        logger.warning("No candles to save.")
        return

    date_str = ist_now().strftime("%Y-%m-%d")
    filename = f"NIFTY50_15sec_{date_str}.xlsx"
    local_path = f"/tmp/{filename}"

    df = pd.DataFrame(candles, columns=["time", "open", "high", "low", "close"])
    df.to_excel(local_path, index=False)
    logger.info(f"Saved {len(df)} candles to {local_path}")

    s3_key = f"{config.S3_PREFIX}/{filename}"
    try:
        s3 = boto3.client("s3")
        s3.upload_file(local_path, config.S3_BUCKET, s3_key)
        logger.info(f"Uploaded → s3://{config.S3_BUCKET}/{s3_key}")
    except Exception as e:
        logger.error(f"S3 upload failed: {e}")
    finally:
        if os.path.exists(local_path):
            os.remove(local_path)


# ── Market-close monitor ──────────────────────────────────────────────────────

def market_close_monitor():
    """
    Runs in a background thread.
    At 3:30 PM IST, closes the WebSocket so the main thread can wrap up.
    """
    while True:
        now = ist_now()
        if now.time() >= MARKET_CLOSE:
            logger.info("Market close reached. Stopping WebSocket.")
            if ws_ref is not None:
                ws_ref.close()
            return
        time.sleep(5)


# ── Login ─────────────────────────────────────────────────────────────────────

def login():
    api_key = os.getenv("ANGEL_API_KEY")
    client_id = os.getenv("ANGEL_CLIENT_ID")
    pin = os.getenv("ANGEL_PIN")
    totp_secret = os.getenv("ANGEL_TOTP_SECRET")

    smart_api = SmartConnect(api_key)
    totp = pyotp.TOTP(totp_secret).now()
    data = smart_api.generateSession(client_id, pin, totp)
    if not data["status"]:
        raise RuntimeError(f"Login failed: {data}")

    auth_token = data["data"]["jwtToken"]
    feed_token = smart_api.getfeedToken()
    logger.info("Logged in to Angel One.")
    return smart_api, client_id, auth_token, feed_token, api_key


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    global ws_ref

    wait_for_market_open()

    smart_api, client_id, auth_token, feed_token, api_key = login()

    # Start close monitor
    threading.Thread(target=market_close_monitor, daemon=True).start()

    def on_open(ws):
        logger.info("WebSocket connected. Subscribing to NIFTY 50…")
        ws.send(json.dumps({
            "correlationID": "nifty_ohlc",
            "action": 1,
            "params": {
                "mode": MODE_LTP,
                "tokenList": [{"exchangeType": EXCHANGE_CODE, "tokens": [SYMBOL_TOKEN]}],
            },
        }))

    def on_message(ws, message):
        if isinstance(message, bytes):
            ltp = parse_ltp(message)
            if ltp is not None:
                on_tick(ltp)
        else:
            logger.debug(f"Text: {message}")

    def on_error(ws, error):
        logger.error(f"WS error: {error}")

    def on_close(ws, code, msg):
        logger.info(f"WS closed: {code} {msg}")

    headers = {
        "Authorization": auth_token,
        "x-api-key": api_key,
        "x-client-code": client_id,
        "x-feed-token": feed_token,
    }

    ws_app = websocket.WebSocketApp(
        WS_URL,
        header=headers,
        on_open=on_open,
        on_message=on_message,
        on_error=on_error,
        on_close=on_close,
    )
    ws_ref = ws_app

    try:
        ws_app.run_forever(ping_interval=30, ping_timeout=10)
    except KeyboardInterrupt:
        logger.info("Interrupted by user.")
    finally:
        flush_final()
        save_and_upload()
        try:
            smart_api.terminateSession(client_id)
            logger.info("Angel One session terminated.")
        except Exception:
            pass


if __name__ == "__main__":
    main()
