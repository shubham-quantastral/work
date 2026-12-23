"""
Download historical OHLCV data from Angel One SmartAPI.
Credentials are read from .env; settings from config.py.
"""

import os
import time
import requests
import pandas as pd
from datetime import datetime, timedelta
from pathlib import Path

from dotenv import load_dotenv
from SmartApi import SmartConnect
import pyotp

import config

load_dotenv()


# ── Auth ───────────────────────────────────────────────────────────────────

def login() -> SmartConnect:
    api_key    = os.environ["ANGEL_API_KEY"]
    client_id  = os.environ["ANGEL_CLIENT_ID"]
    password   = os.environ["ANGEL_PASSWORD"]
    totp_secret = os.environ["ANGEL_TOTP_SECRET"]

    smart = SmartConnect(api_key=api_key)
    totp  = pyotp.TOTP(totp_secret).now()
    data  = smart.generateSession(client_id, password, totp)

    if not data.get("status"):
        raise RuntimeError(f"Login failed: {data}")

    print(f"Logged in as {client_id}")
    return smart


# ── Instrument token lookup ────────────────────────────────────────────────

INSTRUMENTS_URL = (
    "https://margincalculator.angelbroking.com"
    "/OpenAPI_File/files/OpenAPIScripMaster.json"
)

def fetch_instrument_map(exchange: str) -> dict[str, str]:
    """Return {trading_symbol -> token} for the given exchange."""
    resp = requests.get(INSTRUMENTS_URL, timeout=30)
    resp.raise_for_status()
    instruments = resp.json()
    return {
        row["symbol"]: row["token"]
        for row in instruments
        if row.get("exch_seg") == exchange and row.get("instrumenttype") in ("", "AMXIDX", None)
           or row.get("exch_seg") == exchange
    }


def resolve_tokens(symbols: list[str], exchange: str) -> dict[str, str]:
    """Map symbol names to their API tokens."""
    print("Fetching instruments master...")
    instrument_map = fetch_instrument_map(exchange)

    resolved: dict[str, str] = {}
    for sym in symbols:
        token = instrument_map.get(sym) or instrument_map.get(sym + "-EQ")
        if token is None:
            # Try case-insensitive fallback
            lower_map = {k.upper(): v for k, v in instrument_map.items()}
            token = lower_map.get(sym.upper())
        if token is None:
            raise ValueError(
                f"Could not find token for '{sym}' on {exchange}. "
                "Check the symbol name against the instruments master."
            )
        resolved[sym] = token
        print(f"  {sym} -> token {token}")

    return resolved


# ── Date chunking ──────────────────────────────────────────────────────────

def date_chunks(start: datetime, end: datetime, chunk_days: int):
    """Yield (chunk_start, chunk_end) pairs that cover [start, end]."""
    cursor = start
    while cursor < end:
        chunk_end = min(cursor + timedelta(days=chunk_days), end)
        yield cursor, chunk_end
        cursor = chunk_end + timedelta(minutes=1)


# ── Download ───────────────────────────────────────────────────────────────

MARKET_OPEN  = "09:15"
MARKET_CLOSE = "15:30"

def _get_candle_with_retry(smart: SmartConnect, params: dict, max_retries: int = 5) -> dict:
    """Call getCandleData with exponential backoff on rate-limit errors."""
    delay = 2
    for attempt in range(max_retries):
        try:
            return smart.getCandleData(params)
        except Exception as e:
            msg = str(e)
            if "rate" in msg.lower() or "access denied" in msg.lower():
                print(f"  Rate limited. Waiting {delay}s before retry {attempt + 1}/{max_retries}...")
                time.sleep(delay)
                delay *= 2
            else:
                raise
    return smart.getCandleData(params)


def download_symbol(
    smart: SmartConnect,
    symbol: str,
    token: str,
) -> pd.DataFrame:
    start = datetime.combine(config.START_DATE, datetime.strptime(MARKET_OPEN, "%H:%M").time())
    end   = datetime.combine(config.END_DATE,   datetime.strptime(MARKET_CLOSE, "%H:%M").time())

    all_candles: list[list] = []

    for chunk_start, chunk_end in date_chunks(start, end, config.CHUNK_DAYS):
        params = {
            "exchange":    config.EXCHANGE,
            "symboltoken": token,
            "interval":    config.INTERVAL,
            "fromdate":    chunk_start.strftime("%Y-%m-%d %H:%M"),
            "todate":      chunk_end.strftime("%Y-%m-%d %H:%M"),
        }
        resp = _get_candle_with_retry(smart, params)

        if not resp.get("status"):
            print(f"  Warning: no data for {symbol} {params['fromdate']} – {params['todate']}: {resp.get('message')}")
        else:
            candles = resp.get("data") or []
            all_candles.extend(candles)
            print(f"  {symbol}: {params['fromdate']} – {params['todate']}  ({len(candles)} rows)")

        time.sleep(1)

    if not all_candles:
        print(f"  No data returned for {symbol}.")
        return pd.DataFrame()

    df = pd.DataFrame(all_candles, columns=["datetime", "open", "high", "low", "close", "volume"])
    df["datetime"] = pd.to_datetime(df["datetime"])
    df = df.drop_duplicates("datetime").sort_values("datetime").reset_index(drop=True)
    return df


# ── Main ───────────────────────────────────────────────────────────────────

def main():
    out_dir = Path(config.OUTPUT_DIR)
    out_dir.mkdir(exist_ok=True)

    smart  = login()
    time.sleep(1)
    tokens = resolve_tokens(config.SYMBOLS, config.EXCHANGE)

    for symbol in config.SYMBOLS:
        print(f"\nDownloading {symbol}...")
        df = download_symbol(smart, symbol, tokens[symbol])

        if df.empty:
            print(f"  Skipping {symbol} — no data.")
            continue

        out_path = out_dir / f"{symbol}_{config.INTERVAL}.csv"
        df.to_csv(out_path, index=False)
        print(f"  Saved {len(df)} rows -> {out_path}")

    print("\nDone.")


if __name__ == "__main__":
    main()
