"""
NIFTY EMA 13/33 Live Trading — Angel One + Console Alerts
==========================================================
Polls Angel One SmartAPI every 5 minutes for new candle data,
runs the EMA crossover strategy, and prints alerts with sound.

Usage:  python live_trading.py
"""

import pandas as pd
import numpy as np
import json
import os
import time
import logging
import winsound
from datetime import datetime, timedelta
from SmartApi import SmartConnect
import pyotp

from options_strategy import (
    add_indicators, generate_signals, load_config, Trade
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("live")

NIFTY_TOKEN = "99926000"
NIFTY_EXCHANGE = "NSE"
BUFFER_CANDLES = 120

# Angel One interval string -> minutes per candle
INTERVAL_MINUTES = {
    "ONE_MINUTE": 1,
    "THREE_MINUTE": 3,
    "FIVE_MINUTE": 5,
    "TEN_MINUTE": 10,
    "FIFTEEN_MINUTE": 15,
    "THIRTY_MINUTE": 30,
    "ONE_HOUR": 60,
    "ONE_DAY": 1440,
}


# ══════════════════════════════════════════════════════════════
#  ANGEL ONE CONNECTION
# ══════════════════════════════════════════════════════════════

class AngelOneClient:
    def __init__(self, cfg: dict):
        ao = cfg["angelone"]
        self.api_key     = ao["api_key"]
        self.client_code = ao["client_code"]
        self.pin         = ao["pin"]
        self.totp_secret = ao["totp_secret"]
        self.interval    = cfg.get("timeframe", {}).get("interval", "FIVE_MINUTE")
        self.smart_api   = None
        self.feed_token  = None

    def login(self):
        self.smart_api = SmartConnect(api_key=self.api_key)
        totp = pyotp.TOTP(self.totp_secret).now()
        data = self.smart_api.generateSession(self.client_code, self.pin, totp)

        if not data.get("status"):
            raise ConnectionError(f"Angel One login failed: {data.get('message', data)}")

        self.feed_token = self.smart_api.getfeedToken()
        log.info("Angel One login successful")

    def fetch_candles(self, from_dt: datetime, to_dt: datetime) -> pd.DataFrame:
        params = {
            "exchange":    NIFTY_EXCHANGE,
            "symboltoken": NIFTY_TOKEN,
            "interval":    self.interval,
            "fromdate":    from_dt.strftime("%Y-%m-%d %H:%M"),
            "todate":      to_dt.strftime("%Y-%m-%d %H:%M"),
        }
        resp = self.smart_api.getCandleData(params)

        if not resp.get("status") or not resp.get("data"):
            log.warning(f"No candle data: {resp.get('message', resp)}")
            return pd.DataFrame()

        cols = ["date", "open", "high", "low", "close", "volume"]
        df = pd.DataFrame(resp["data"], columns=cols)
        df["date"] = pd.to_datetime(df["date"])
        df.set_index("date", inplace=True)
        df = df[["open", "high", "low", "close"]].astype(float)
        return df


# ══════════════════════════════════════════════════════════════
#  CONSOLE ALERT WITH SOUND
# ══════════════════════════════════════════════════════════════

class ConsoleAlerter:
    # Color codes for Windows console
    COLORS = {
        "CALL_BUY":     "\033[92m",  # green
        "PUT_BUY":      "\033[91m",  # red
        "CALL_EXIT":    "\033[93m",  # yellow
        "PUT_EXIT":     "\033[93m",  # yellow
        "SL_HIT":       "\033[91;1m",  # bold red
        "TRAIL_SL_HIT": "\033[91;1m",  # bold red
    }
    RESET = "\033[0m"

    def __init__(self, cfg: dict):
        alert_cfg = cfg.get("alerts", {})
        self.sound_on   = alert_cfg.get("sound_enabled", True)
        self.freq       = alert_cfg.get("sound_frequency", 1000)
        self.duration   = alert_cfg.get("sound_duration_ms", 500)
        self.repeats    = alert_cfg.get("sound_repeats", 3)

    def alert(self, signal: str, message: str):
        color = self.COLORS.get(signal, "")
        sep = "=" * 50

        print(f"\n{color}{sep}")
        print(f"  *** SIGNAL: {signal} ***")
        print(sep)
        print(message)
        print(f"{sep}{self.RESET}\n")

        if self.sound_on:
            self._play_sound(signal)

    def _play_sound(self, signal: str):
        """Play beep sound — different patterns for buy vs exit."""
        if "BUY" in signal:
            # 3 rising beeps for entry
            for i in range(self.repeats):
                winsound.Beep(self.freq + (i * 200), self.duration)
                time.sleep(0.1)
        elif "SL" in signal:
            # Rapid low beeps for stoploss
            for _ in range(self.repeats + 2):
                winsound.Beep(600, 200)
                time.sleep(0.05)
        else:
            # Standard beeps for exit
            for _ in range(self.repeats):
                winsound.Beep(self.freq, self.duration)
                time.sleep(0.15)


# ══════════════════════════════════════════════════════════════
#  SIGNAL FORMATTER
# ══════════════════════════════════════════════════════════════

def format_signal(signal: str, row: pd.Series, trade: Trade = None) -> str:
    ts    = str(row.name)[:16]
    spot  = row["close"]
    ema13 = row["ema13"]
    ema33 = row["ema33"]
    adx   = row["adx"]

    if signal in ("CALL_BUY", "PUT_BUY"):
        sl_info = f"SL: {trade.sl_price:.1f} | Premium: {trade.option_premium:.1f}" if trade else ""
        return (
            f"  Type     : {signal.replace('_BUY', '')} BUY\n"
            f"  Spot     : Rs.{spot:,.2f}\n"
            f"  EMA 13   : {ema13:,.2f}\n"
            f"  EMA 33   : {ema33:,.2f}\n"
            f"  ADX      : {adx:.1f}\n"
            f"  Time     : {ts}\n"
            f"  {sl_info}"
        )
    elif signal in ("CALL_EXIT", "PUT_EXIT"):
        pnl_str = f"Rs.{trade.pnl:+.1f}" if trade else "N/A"
        reason  = trade.exit_reason if trade else signal
        return (
            f"  Reason   : {reason}\n"
            f"  Spot     : Rs.{spot:,.2f}\n"
            f"  PnL      : {pnl_str}\n"
            f"  Time     : {ts}"
        )
    elif signal in ("SL_HIT", "TRAIL_SL_HIT"):
        reason = trade.exit_reason if trade else signal
        pnl    = f"Rs.{trade.pnl:+.1f}" if trade else "N/A"
        return (
            f"  Reason   : {reason}\n"
            f"  Spot     : Rs.{spot:,.2f}\n"
            f"  PnL      : {pnl}\n"
            f"  Time     : {ts}"
        )
    return ""


# ══════════════════════════════════════════════════════════════
#  LIVE ENGINE
# ══════════════════════════════════════════════════════════════

class LiveEngine:
    def __init__(self, cfg: dict):
        self.cfg       = cfg
        self.client    = AngelOneClient(cfg)
        self.alerter   = ConsoleAlerter(cfg)
        self.buffer    = pd.DataFrame()
        self.prev_signal = ""

        # Market hours
        mh = cfg.get("market_hours", {})
        open_str  = mh.get("open", "09:15")
        close_str = mh.get("close", "15:30")
        oh, om = map(int, open_str.split(":"))
        ch, cm = map(int, close_str.split(":"))
        self.market_open  = oh * 100 + om
        self.market_close = ch * 100 + cm

        # Timeframe
        self.interval = cfg.get("timeframe", {}).get("interval", "FIVE_MINUTE")
        self.candle_minutes = INTERVAL_MINUTES.get(self.interval, 5)

        # Poll interval
        self.poll_seconds = cfg.get("poll_interval_seconds", 2)

    def load_history(self):
        now = datetime.now()
        from_dt = now - timedelta(days=5)
        to_dt   = now

        log.info(f"Fetching history from {from_dt:%Y-%m-%d} to {to_dt:%Y-%m-%d}...")
        df = self.client.fetch_candles(from_dt, to_dt)

        if df.empty:
            log.warning("No historical data received -- will retry on next cycle")
            return

        self.buffer = df.tail(BUFFER_CANDLES)
        log.info(f"History loaded: {len(self.buffer)} candles "
                 f"({self.buffer.index[0]} to {self.buffer.index[-1]})")

    def fetch_latest(self):
        now = datetime.now()
        from_dt = now - timedelta(minutes=self.candle_minutes * 3)
        to_dt   = now

        df = self.client.fetch_candles(from_dt, to_dt)
        if df.empty:
            return False

        if not self.buffer.empty:
            new_rows = df[df.index > self.buffer.index[-1]]
            if not new_rows.empty:
                self.buffer = pd.concat([self.buffer, new_rows]).tail(BUFFER_CANDLES)
                r = new_rows.iloc[-1]
                log.info(f"New candle: {new_rows.index[-1]}  "
                         f"O={r['open']:.1f} H={r['high']:.1f} "
                         f"L={r['low']:.1f} C={r['close']:.1f}")
                return True
        return False

    def check_signals(self):
        if len(self.buffer) < 40:
            log.info(f"Building history... ({len(self.buffer)}/40 candles)")
            return

        df = add_indicators(self.buffer, self.cfg)
        df, trades = generate_signals(df, self.cfg)

        last = df.iloc[-1]
        sig  = last["signal"]

        if not sig or sig == self.prev_signal:
            return

        self.prev_signal = sig
        trade = trades[-1] if trades else None

        msg = format_signal(sig, last, trade)
        if msg:
            self.alerter.alert(sig, msg)

    def run(self):
        self.client.login()
        self.load_history()

        mh = self.cfg.get("market_hours", {})
        log.info(f"Live engine started. Timeframe: {self.interval} ({self.candle_minutes}min)")
        log.info(f"Market hours: {mh.get('open', '09:15')} - {mh.get('close', '15:30')} IST")

        while True:
            now = datetime.now()
            hour_min = now.hour * 100 + now.minute

            if self.market_open <= hour_min <= self.market_close:
                try:
                    new_candle = self.fetch_latest()
                    if new_candle:
                        self.check_signals()
                except Exception as e:
                    log.error(f"Error in cycle: {e}")
                    if "Invalid Token" in str(e) or "Unauthorized" in str(e):
                        log.info("Re-authenticating...")
                        try:
                            self.client.login()
                        except Exception as login_err:
                            log.error(f"Re-login failed: {login_err}")
            else:
                if hour_min < self.market_open:
                    log.info("Market not open yet. Waiting...")
                else:
                    log.info("Market closed for today.")

            log.info(f"Next check in {self.poll_seconds}s")
            time.sleep(self.poll_seconds)


# ══════════════════════════════════════════════════════════════
#  MAIN
# ══════════════════════════════════════════════════════════════

def main():
    print("=" * 50)
    print("  NIFTY EMA 13/33 -- LIVE TRADING")
    print("  Angel One + Console Alerts (with sound)")
    print("=" * 50)

    cfg = load_config()

    ao = cfg.get("angelone", {})
    if ao.get("api_key", "").startswith("YOUR_"):
        print("\nERROR: Fill in your Angel One credentials in config.json")
        print("  Required: api_key, client_code, pin, totp_secret")
        print("  Get API key from: https://smartapi.angelone.in")
        return

    sl_cfg = cfg["stoploss"]
    trail_info = ""
    if sl_cfg["trailing_enabled"]:
        trail_info = f" | Trail: {sl_cfg['trail_pct']*100:.1f}%"

    alert_cfg = cfg.get("alerts", {})
    sound_status = "ON" if alert_cfg.get("sound_enabled", True) else "OFF"

    tf = cfg.get("timeframe", {}).get("interval", "FIVE_MINUTE")
    print(f"\n  Timeframe: {tf}")
    print(f"  SL: {sl_cfg['fixed_sl_pct']*100:.0f}% fixed{trail_info}")
    print(f"  Sound alerts: {sound_status}")
    print()

    engine = LiveEngine(cfg)
    engine.run()


if __name__ == "__main__":
    main()
