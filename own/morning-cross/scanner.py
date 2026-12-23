"""
Morning Cross Scanner — EMA/SMA Crossover on 5-min
====================================================
Scans all stocks from list.csv for EMA(13) crossing SMA(33)
on 5-minute timeframe. Alerts with sound on crossover.

Usage:  python scanner.py
"""

import pandas as pd
import numpy as np
import json
import os
import csv
import time
import logging
try:
    import winsound
except ImportError:
    winsound = None
import requests
from datetime import datetime, timedelta
from SmartApi import SmartConnect
import pyotp
from dotenv import load_dotenv

# ── Load .env ────────────────────────────────────────────────
load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("scanner")

INTERVAL_MAP = {
    "ONE_MINUTE": 1,
    "TWO_MINUTE": 2,
    "THREE_MINUTE": 3,
    "FIVE_MINUTE": 5,
    "TEN_MINUTE": 10,
    "FIFTEEN_MINUTE": 15,
    "THIRTY_MINUTE": 30,
    "ONE_HOUR": 60,
    "ONE_DAY": 1440,
}

INSTRUMENT_LIST_URL = "https://margincalculator.angelbroking.com/OpenAPI_File/files/OpenAPIScripMaster.json"
TOKEN_CACHE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "token_cache.json")
TOKEN_CACHE_MAX_AGE_HOURS = 24


# ══════════════════════════════════════════════════════════════
#  CONFIG & DATA LOADING
# ══════════════════════════════════════════════════════════════

def load_config() -> dict:
    config_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")
    with open(config_path, "r") as f:
        return json.load(f)


def load_symbols() -> list[str]:
    csv_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "list.csv")
    symbols = []
    with open(csv_path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            sym = row.get("Symbol", "").strip()
            if sym:
                symbols.append(sym)
    log.info(f"Loaded {len(symbols)} symbols from list.csv")
    return symbols


# ══════════════════════════════════════════════════════════════
#  ANGEL ONE CLIENT
# ══════════════════════════════════════════════════════════════

class AngelOneClient:
    def __init__(self, interval: str = "FIVE_MINUTE"):
        self.api_key = os.getenv("ANGELONE_API_KEY", "")
        self.client_code = os.getenv("ANGELONE_CLIENT_CODE", "")
        self.pin = os.getenv("ANGELONE_PIN", "")
        self.totp_secret = os.getenv("ANGELONE_TOTP_SECRET", "")
        self.interval = interval
        self.smart_api = None
        self.token_map: dict[str, str] = {}  # symbol -> token

    def login(self):
        self.smart_api = SmartConnect(api_key=self.api_key)
        totp = pyotp.TOTP(self.totp_secret).now()
        data = self.smart_api.generateSession(self.client_code, self.pin, totp)

        if not data.get("status"):
            raise ConnectionError(f"Angel One login failed: {data.get('message', data)}")

        log.info("Angel One login successful")

    def build_token_map(self, symbols: list[str]):
        """Build symbol -> token map. Uses local cache if fresh, else downloads."""
        symbol_set = set(symbols)

        # Try loading from cache first
        if self._load_token_cache(symbol_set):
            return

        # Cache miss or stale — download fresh
        log.info("Downloading instrument master from Angel One...")
        try:
            resp = requests.get(INSTRUMENT_LIST_URL, timeout=60)
            resp.raise_for_status()
            instruments = resp.json()
        except Exception as e:
            log.error(f"Failed to download instrument list: {e}")
            return

        for inst in instruments:
            sym = inst.get("symbol", "")
            exch = inst.get("exch_seg", "")
            inst_type = inst.get("instrumenttype", "")
            if exch == "NSE" and sym in symbol_set and inst_type == "":
                self.token_map[sym] = inst.get("token", "")
            elif exch == "NSE" and inst_type == "EQ" and sym in symbol_set:
                self.token_map[sym] = inst.get("token", "")

        # Also try matching with -EQ suffix (e.g., "RELIANCE-EQ")
        for inst in instruments:
            sym_raw = inst.get("symbol", "")
            exch = inst.get("exch_seg", "")
            if exch == "NSE" and sym_raw.endswith("-EQ"):
                clean_sym = sym_raw.replace("-EQ", "")
                if clean_sym in symbol_set and clean_sym not in self.token_map:
                    self.token_map[clean_sym] = inst.get("token", "")

        # Save cache
        self._save_token_cache()

        mapped = len(self.token_map)
        missing = symbol_set - set(self.token_map.keys())
        log.info(f"Token map built: {mapped}/{len(symbols)} symbols resolved")
        if missing:
            log.warning(f"Unresolved symbols ({len(missing)}): {', '.join(sorted(missing)[:10])}...")

    def _load_token_cache(self, symbol_set: set[str]) -> bool:
        """Load token map from local cache file if it exists and is fresh."""
        if not os.path.exists(TOKEN_CACHE_FILE):
            return False

        file_age_hours = (time.time() - os.path.getmtime(TOKEN_CACHE_FILE)) / 3600
        if file_age_hours > TOKEN_CACHE_MAX_AGE_HOURS:
            log.info(f"Token cache is {file_age_hours:.1f}h old — refreshing...")
            return False

        try:
            with open(TOKEN_CACHE_FILE, "r") as f:
                cached = json.load(f)
            # Only load tokens for symbols we need
            for sym, token in cached.items():
                if sym in symbol_set:
                    self.token_map[sym] = token
            log.info(f"Token cache loaded: {len(self.token_map)} symbols "
                     f"(cache age: {file_age_hours:.1f}h)")
            return True
        except Exception as e:
            log.warning(f"Failed to read token cache: {e}")
            return False

    def _save_token_cache(self):
        """Save token map to local cache file."""
        try:
            with open(TOKEN_CACHE_FILE, "w") as f:
                json.dump(self.token_map, f)
            log.info(f"Token cache saved: {len(self.token_map)} symbols -> {TOKEN_CACHE_FILE}")
        except Exception as e:
            log.warning(f"Failed to save token cache: {e}")

    def fetch_candles(self, symbol: str, from_dt: datetime, to_dt: datetime) -> pd.DataFrame:
        token = self.token_map.get(symbol)
        if not token:
            return pd.DataFrame()

        params = {
            "exchange": "NSE",
            "symboltoken": str(token),
            "interval": self.interval,
            "fromdate": f"{from_dt.strftime("%Y-%m-%d")} 09:15",
            # "todate": f"{to_dt.strftime("%Y-%m-%d")} 15:25",
            "todate": (to_dt - timedelta(minutes=1)).strftime("%Y-%m-%d %H:%M")
        }
        print(params)
        for attempt in range(3):
            try:
                resp = self.smart_api.getCandleData(params)
            except Exception as e:
                if "TooManyRequests" in str(e):
                    wait = 5 * (attempt + 1)
                    log.warning(f"{symbol}: rate limited, retrying in {wait}s...")
                    time.sleep(wait)
                    continue
                log.debug(f"API error for {symbol}: {e}")
                return pd.DataFrame()
            finally:
                time.sleep(1)  # 1s gap between API calls

            if resp is None:
                return pd.DataFrame()

            if resp.get("message") == "TooManyRequests":
                wait = 5 * (attempt + 1)
                log.warning(f"{symbol}: rate limited, retrying in {wait}s...")
                time.sleep(wait)
                continue

            if not resp.get("status") or resp.get("data") is None:
                return pd.DataFrame()

            cols = ["date", "open", "high", "low", "close", "volume"]
            df = pd.DataFrame(resp["data"], columns=cols)
            df["date"] = pd.to_datetime(df["date"])
            df.set_index("date", inplace=True)
            df = df[["open", "high", "low", "close"]].astype(float)
            return df

        return pd.DataFrame()


# ══════════════════════════════════════════════════════════════
#  INDICATORS & CROSSOVER LOGIC
# ══════════════════════════════════════════════════════════════

def compute_indicators(df: pd.DataFrame, ema_period: int, ma_period: int) -> pd.DataFrame:
    """Add EMA, SMA, and MA(2) columns to the dataframe."""
    df = df.copy()
    df["ema"] = df["close"].ewm(span=ema_period, adjust=False).mean()
    df["sma"] = df["close"].rolling(window=ma_period).mean()
    df["ma2"] = df["close"].rolling(window=2).mean()
    return df


def _pre_cross_er(df: pd.DataFrame, cross_idx: int, lookback: int) -> float:
    """Efficiency Ratio of candles BEFORE the crossover point."""
    start = max(0, cross_idx - lookback)
    if cross_idx - start < 2:
        return 0.0
    closes = df["close"].iloc[start:cross_idx].values
    if len(closes) < 2:
        return 0.0
    direction = abs(closes[-1] - closes[0])
    volatility = sum(abs(closes[i] - closes[i - 1]) for i in range(1, len(closes)))
    if volatility == 0:
        return 0.0
    return direction / volatility


def _pre_cross_spread(df: pd.DataFrame, cross_idx: int, lookback: int) -> float:
    """Avg EMA-SMA spread (as % of price) over candles BEFORE the crossover."""
    start = max(0, cross_idx - lookback)
    if cross_idx - start < 1:
        return 0.0
    chunk = df.iloc[start:cross_idx]
    spreads = ((chunk["ema"] - chunk["sma"]).abs() / chunk["close"]) * 100
    return spreads.mean()


def detect_crossover(df: pd.DataFrame,
                     min_pre_er: float = 0.0,
                     er_lookback: int = 5,
                     min_spread_pct: float = 0.0,
                     ) -> tuple[str, object, int, float, float] | tuple[None, None, None, None, None]:
    """
    Scan backwards to find the LAST crossover that passes quality filters.

    Filters:
        1. Pre-cross ER  — price must be trending INTO the crossover (not choppy)
        2. Pre-cross spread — EMA & SMA must have a gap before crossing (not hugging)

    Returns:
        (direction, cross_time, candles_ago, pre_er, pre_spread)
        Or (None, None, None, None, None) if nothing valid found.
    """
    if len(df) < 2:
        return None, None, None, None, None

    total = len(df)
    for i in range(total - 1, 0, -1):
        curr = df.iloc[i]
        prev = df.iloc[i - 1]

        if pd.isna(curr["ema"]) or pd.isna(curr["sma"]) or pd.isna(prev["ema"]) or pd.isna(prev["sma"]):
            continue

        direction = None
        # Bullish: EMA was below SMA, now above
        if prev["ema"] <= prev["sma"] and curr["ema"] > curr["sma"]:
            direction = "BULLISH"
        # Bearish: EMA was above SMA, now below
        elif prev["ema"] >= prev["sma"] and curr["ema"] < curr["sma"]:
            direction = "BEARISH"

        if not direction:
            continue

        # Quality check: was price trending before this cross?
        pre_er = _pre_cross_er(df, i, er_lookback)
        pre_spread = _pre_cross_spread(df, i, er_lookback)

        if pre_er < min_pre_er:
            continue  # choppy approach — skip, look for older valid cross
        if pre_spread < min_spread_pct:
            continue  # EMA/SMA were hugging — skip

        candles_ago = total - 1 - i
        return direction, df.index[i], candles_ago, round(pre_er, 4), round(pre_spread, 4)

    return None, None, None, None, None


def efficiency_ratio(df: pd.DataFrame, n: int = 3) -> float:
    """
    Kaufman Efficiency Ratio over the last n candles.

    ER = abs(close[-1] - close[-n]) / sum(abs(close[i] - close[i-1]))

    Range: 0.0 (choppy) to 1.0 (perfectly directional)
    """
    if len(df) < n + 1:
        return 0.0

    closes = df["close"].iloc[-(n + 1):].values

    direction = abs(closes[-1] - closes[0])
    volatility = sum(abs(closes[i] - closes[i - 1]) for i in range(1, len(closes)))

    if volatility == 0:
        return 0.0

    return round(direction / volatility, 4)


def detect_sequential_cross(df: pd.DataFrame, max_candles_ago: int = 5,
                            ) -> tuple[str, object, object, int, float] | tuple[None, None, None, None, None]:
    """
    Detect MA(2) sequentially crossing EMA(11) then SMA(21).

    Bullish: MA(2) crosses above EMA first, then above SMA. ER(5) > 0.9.
    Bearish: MA(2) crosses below EMA first, then below SMA. ER(5) > 0.9.

    Returns:
        (direction, ema_cross_time, sma_cross_time, candles_ago, er)
        Or (None, None, None, None, None) if nothing found.
    """
    if len(df) < 6:
        return None, None, None, None, None

    # ER filter on last 5 candles
    er = efficiency_ratio(df, n=5)
    if er < 0.9:
        return None, None, None, None, None

    total = len(df)

    # Scan backwards for most recent MA(2) x SMA(21) crossover
    for i in range(total - 1, 0, -1):
        curr = df.iloc[i]
        prev = df.iloc[i - 1]

        if pd.isna(curr["ma2"]) or pd.isna(curr["sma"]) or pd.isna(prev["ma2"]) or pd.isna(prev["sma"]):
            continue

        candles_ago = total - 1 - i
        if candles_ago > max_candles_ago:
            break  # too old, stop searching

        sma_direction = None
        # Bullish SMA cross: MA(2) was below SMA, now above
        if prev["ma2"] <= prev["sma"] and curr["ma2"] > curr["sma"]:
            sma_direction = "BULLISH"
        # Bearish SMA cross: MA(2) was above SMA, now below
        elif prev["ma2"] >= prev["sma"] and curr["ma2"] < curr["sma"]:
            sma_direction = "BEARISH"

        if not sma_direction:
            continue

        sma_cross_time = df.index[i]

        # Now look EARLIER for the matching MA(2) x EMA(11) cross (same direction)
        for j in range(i - 1, 0, -1):
            c = df.iloc[j]
            p = df.iloc[j - 1]

            if pd.isna(c["ma2"]) or pd.isna(c["ema"]) or pd.isna(p["ma2"]) or pd.isna(p["ema"]):
                continue

            ema_direction = None
            if p["ma2"] <= p["ema"] and c["ma2"] > c["ema"]:
                ema_direction = "BULLISH"
            elif p["ma2"] >= p["ema"] and c["ma2"] < c["ema"]:
                ema_direction = "BEARISH"

            if ema_direction == sma_direction:
                ema_cross_time = df.index[j]
                return sma_direction, ema_cross_time, sma_cross_time, candles_ago, er

            # If we find an opposite EMA cross before a matching one, this SMA cross is invalid
            if ema_direction and ema_direction != sma_direction:
                break

        # No matching EMA cross found for this SMA cross, keep searching older SMA crosses

    return None, None, None, None, None


# ══════════════════════════════════════════════════════════════
#  CONSOLE ALERTER
# ══════════════════════════════════════════════════════════════

class ConsoleAlerter:
    GREEN = "\033[92m"
    RED = "\033[91m"
    YELLOW = "\033[93m"
    BOLD = "\033[1m"
    RESET = "\033[0m"

    def __init__(self, cfg: dict):
        alert_cfg = cfg.get("alerts", {})
        self.sound_on = alert_cfg.get("sound_enabled", True)
        self.freq = alert_cfg.get("sound_frequency", 1000)
        self.duration = alert_cfg.get("sound_duration_ms", 500)
        self.repeats = alert_cfg.get("sound_repeats", 3)
        self.ema_p = cfg.get("ema_period", 13)
        self.sma_p = cfg.get("ma_period", 33)

    def alert(self, symbol: str, direction: str, close: float,
              ema_val: float, sma_val: float, er: float,
              cross_time: object = None, candles_ago: int = 0,
              pre_er: float = 0.0, pre_spread: float = 0.0):
        if direction == "BULLISH":
            color = self.GREEN
            arrow = "↑"
            label = "BULLISH CROSS (EMA above SMA)"
        else:
            color = self.RED
            arrow = "↓"
            label = "BEARISH CROSS (EMA below SMA)"

        now_str = datetime.now().strftime("%H:%M:%S")
        cross_str = str(cross_time)[:16] if cross_time is not None else "N/A"
        ago_str = f"{candles_ago} candles ago" if candles_ago > 0 else "LATEST candle"
        er_label = "(Strong)" if er > 0.6 else "(Weak)" if er < 0.3 else "(Moderate)"
        sep = "=" * 55

        print(f"\n{color}{self.BOLD}{sep}")
        print(f"  {arrow} {symbol} — {label}")
        print(f"{sep}{self.RESET}")
        print(f"  {color}Symbol      : {symbol}{self.RESET}")
        print(f"  {self.YELLOW}Now         : {now_str}{self.RESET}")
        print(f"  {color}Cross Time  : {cross_str}  ({ago_str}){self.RESET}")
        print(f"  {color}Close       : Rs.{close:,.2f}{self.RESET}")
        print(f"  {color}EMA({self.ema_p})    : {ema_val:,.2f}{self.RESET}")
        print(f"  {color}SMA({self.sma_p})    : {sma_val:,.2f}{self.RESET}")
        print(f"  {color}Eff.Ratio   : {er:.4f}  {er_label}{self.RESET}")
        print(f"  {color}Pre-X ER    : {pre_er:.4f}  (trend before cross){self.RESET}")
        print(f"  {color}Pre-X Spread: {pre_spread:.4f}%  (EMA-SMA gap before cross){self.RESET}")
        print(f"{color}{sep}{self.RESET}\n")

        if self.sound_on:
            self._play_sound(direction)

    def alert_sequential(self, symbol: str, direction: str, close: float,
                          ma2_val: float, ema_val: float, sma_val: float,
                          er: float, ema_cross_time: object = None,
                          sma_cross_time: object = None, candles_ago: int = 0):
        if direction == "BULLISH":
            color = self.GREEN
            arrow = "↑↑"
            label = "BULLISH SEQ CROSS (MA2 > EMA > SMA)"
        else:
            color = self.RED
            arrow = "↓↓"
            label = "BEARISH SEQ CROSS (MA2 < EMA < SMA)"

        now_str = datetime.now().strftime("%H:%M:%S")
        ema_str = str(ema_cross_time)[:16] if ema_cross_time else "N/A"
        sma_str = str(sma_cross_time)[:16] if sma_cross_time else "N/A"
        ago_str = f"{candles_ago} candles ago" if candles_ago > 0 else "LATEST candle"
        sep = "=" * 55

        print(f"\n{color}{self.BOLD}{sep}")
        print(f"  {arrow} {symbol} — {label}")
        print(f"{sep}{self.RESET}")
        print(f"  {color}Symbol       : {symbol}{self.RESET}")
        print(f"  {self.YELLOW}Now          : {now_str}{self.RESET}")
        print(f"  {color}EMA Cross    : {ema_str}  (MA2 x EMA){self.RESET}")
        print(f"  {color}SMA Cross    : {sma_str}  ({ago_str}){self.RESET}")
        print(f"  {color}Close        : Rs.{close:,.2f}{self.RESET}")
        print(f"  {color}MA(2)        : {ma2_val:,.2f}{self.RESET}")
        print(f"  {color}EMA({self.ema_p})     : {ema_val:,.2f}{self.RESET}")
        print(f"  {color}SMA({self.sma_p})     : {sma_val:,.2f}{self.RESET}")
        print(f"  {color}ER(5)        : {er:.4f}{self.RESET}")
        print(f"{color}{sep}{self.RESET}\n")

        if self.sound_on:
            self._play_sound(direction)

    def _play_sound(self, direction: str):
        if winsound is None:
            return
        if direction == "BULLISH":
            for i in range(self.repeats):
                winsound.Beep(self.freq + (i * 200), self.duration)
                time.sleep(0.1)
        else:
            for i in range(self.repeats):
                winsound.Beep(self.freq - (i * 100), self.duration)
                time.sleep(0.1)


# ══════════════════════════════════════════════════════════════
#  SCANNER ENGINE
# ══════════════════════════════════════════════════════════════

class ScannerEngine:
    def __init__(self, cfg: dict, symbols: list[str]):
        self.cfg = cfg
        self.symbols = symbols
        self.ema_period = cfg.get("ema_period", 13)
        self.ma_period = cfg.get("ma_period", 33)
        self.interval = cfg.get("timeframe", "FIVE_MINUTE")
        self.check_interval = cfg.get("check_interval_minutes", 3)
        self.buffer_candles = cfg.get("buffer_candles", 60)
        self.candle_minutes = INTERVAL_MAP.get(self.interval, 5)

        mh = cfg.get("market_hours", {})
        oh, om = map(int, mh.get("open", "09:15").split(":"))
        ch, cm = map(int, mh.get("close", "15:30").split(":"))
        self.market_open = oh * 100 + om
        self.market_close = ch * 100 + cm

        # Crossover quality filters
        cf = cfg.get("crossover_filter", {})
        self.min_pre_er = cf.get("min_pre_cross_er", 0.0)
        self.er_lookback = cf.get("er_lookback_candles", 5)
        self.min_spread_pct = cf.get("min_spread_pct", 0.0)
        self.max_candles_ago = cf.get("max_candles_ago", 999)

        self.client = AngelOneClient(interval=self.interval)
        self.alerter = ConsoleAlerter(cfg)

    def run(self):
        # Login
        self.client.login()
        self.client.build_token_map(self.symbols)

        resolvable = [s for s in self.symbols if s in self.client.token_map]
        log.info(f"Scanning {len(resolvable)} stocks | "
                 f"EMA({self.ema_period}) x SMA({self.ma_period}) | "
                 f"Timeframe: {self.interval} | "
                 f"Check every {self.check_interval} min")

        while True:
            now = datetime.now()
            hour_min = now.hour * 100 + now.minute

            if self.market_open <= hour_min <= self.market_close:
                self._scan_all(resolvable)
            elif hour_min < self.market_open:
                log.info(f"Market not open yet. Waiting for {self.cfg.get('market_hours', {}).get('open', '09:15')}...")
            else:
                log.info("Market closed for today.")
                break

            log.info(f"Next scan in {self.check_interval} minutes...")
            time.sleep(self.check_interval * 60)

    def _scan_all(self, symbols: list[str]):
        now = datetime.now()
        from_dt = now - timedelta(days=15)
        to_dt = now

        signals = []
        seq_signals = []
        chart_symbols = {}  # symbol -> df (for chart export)
        scanned = 0

        # Clean old chart JSON files
        charts_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "signals", "charts")
        if os.path.exists(charts_dir):
            for f in os.listdir(charts_dir):
                if f.endswith(".json"):
                    os.remove(os.path.join(charts_dir, f))

        total = len(symbols)
        for idx, symbol in enumerate(symbols, 1):
            try:
                log.info(f"[{idx}/{total}] Scanning {symbol}...")
                df = self.client.fetch_candles(symbol, from_dt, to_dt)
                if df.empty or len(df) < self.ma_period + 2:
                    log.info(f"  {symbol}: no data / not enough candles")
                    continue

                scanned += 1

                df = compute_indicators(df, self.ema_period, self.ma_period)

                # --- Scan 1: EMA x SMA crossover ---
                direction, cross_time, candles_ago, pre_er, pre_spread = detect_crossover(
                    df,
                    min_pre_er=self.min_pre_er,
                    er_lookback=self.er_lookback,
                    min_spread_pct=self.min_spread_pct,
                )

                if direction and candles_ago <= self.max_candles_ago:
                    er = efficiency_ratio(df, n=3)
                    last = df.iloc[-1]

                    self.alerter.alert(
                        symbol=symbol,
                        direction=direction,
                        close=last["close"],
                        ema_val=last["ema"],
                        sma_val=last["sma"],
                        er=er,
                        cross_time=cross_time,
                        candles_ago=candles_ago,
                        pre_er=pre_er,
                        pre_spread=pre_spread,
                    )

                    signals.append({
                        "scan_time": now.strftime("%Y-%m-%d %H:%M:%S"),
                        "symbol": symbol,
                        "direction": direction,
                        "close": last["close"],
                        "ema": round(last["ema"], 2),
                        "sma": round(last["sma"], 2),
                        "cross_time": str(cross_time)[:19] if cross_time else "",
                        "candles_ago": candles_ago,
                        "efficiency_ratio": er,
                        "pre_cross_er": pre_er,
                        "pre_cross_spread_pct": pre_spread,
                    })
                    chart_symbols[symbol] = df
                elif direction:
                    log.info(f"  {symbol}: crossover too old ({candles_ago} candles ago, max {self.max_candles_ago})")
                else:
                    log.info(f"  {symbol}: no valid crossover")

                # --- Scan 2: Sequential MA(2) x EMA x SMA ---
                seq_dir, ema_xt, sma_xt, seq_ago, seq_er = detect_sequential_cross(
                    df, max_candles_ago=self.max_candles_ago,
                )

                if seq_dir:
                    last = df.iloc[-1]

                    self.alerter.alert_sequential(
                        symbol=symbol,
                        direction=seq_dir,
                        close=last["close"],
                        ma2_val=last["ma2"],
                        ema_val=last["ema"],
                        sma_val=last["sma"],
                        er=seq_er,
                        ema_cross_time=ema_xt,
                        sma_cross_time=sma_xt,
                        candles_ago=seq_ago,
                    )

                    seq_signals.append({
                        "scan_time": now.strftime("%Y-%m-%d %H:%M:%S"),
                        "symbol": symbol,
                        "direction": seq_dir,
                        "close": last["close"],
                        "ma2": round(last["ma2"], 2),
                        "ema": round(last["ema"], 2),
                        "sma": round(last["sma"], 2),
                        "ema_cross_time": str(ema_xt)[:19] if ema_xt else "",
                        "sma_cross_time": str(sma_xt)[:19] if sma_xt else "",
                        "candles_ago": seq_ago,
                        "efficiency_ratio_5": seq_er,
                    })
                    chart_symbols[symbol] = df
                else:
                    log.info(f"  {symbol}: no sequential cross")

            except Exception as e:
                log.debug(f"Error scanning {symbol}: {e}")

        if signals:
            self._save_signals_csv(signals, now)
        if seq_signals:
            self._save_sequential_csv(seq_signals, now)

        for sym, sym_df in chart_symbols.items():
            self._save_chart_data(sym, sym_df)
        if chart_symbols:
            log.info(f"Saved chart data for {len(chart_symbols)} stocks")

        log.info(f"Scan complete: {scanned} stocks scanned, "
                 f"{len(signals)} crossovers, {len(seq_signals)} sequential crosses")

    def _save_signals_csv(self, signals: list[dict], scan_time: datetime):
        """Overwrite signals CSV with latest scan results."""
        csv_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "signals")
        os.makedirs(csv_dir, exist_ok=True)

        filename = "signals.csv"
        csv_path = os.path.join(csv_dir, filename)

        df = pd.DataFrame(signals)
        df.to_csv(csv_path, mode="w", index=False)
        log.info(f"Saved {len(signals)} signals -> {filename}")

    def _save_sequential_csv(self, signals: list[dict], scan_time: datetime):
        """Overwrite sequential CSV with latest scan results."""
        csv_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "signals")
        os.makedirs(csv_dir, exist_ok=True)

        filename = "sequential.csv"
        csv_path = os.path.join(csv_dir, filename)

        df = pd.DataFrame(signals)
        df.to_csv(csv_path, mode="w", index=False)
        log.info(f"Saved {len(signals)} sequential signals -> {filename}")

    def _save_chart_data(self, symbol: str, df: pd.DataFrame):
        """Save candle + indicator data as JSON for dashboard charts."""
        charts_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "signals", "charts")
        os.makedirs(charts_dir, exist_ok=True)

        records = []
        for idx in range(len(df)):
            row = df.iloc[idx]
            ts = int(df.index[idx].timestamp())
            rec = {
                "time": ts,
                "open": round(row["open"], 2),
                "high": round(row["high"], 2),
                "low": round(row["low"], 2),
                "close": round(row["close"], 2),
            }
            if not pd.isna(row.get("ma2", float("nan"))):
                rec["ma2"] = round(row["ma2"], 2)
            if not pd.isna(row.get("ema", float("nan"))):
                rec["ema"] = round(row["ema"], 2)
            if not pd.isna(row.get("sma", float("nan"))):
                rec["sma"] = round(row["sma"], 2)
            records.append(rec)

        json_path = os.path.join(charts_dir, f"{symbol}.json")
        with open(json_path, "w") as f:
            json.dump(records, f)


# ══════════════════════════════════════════════════════════════
#  MAIN
# ══════════════════════════════════════════════════════════════

def main():
    print("=" * 55)
    print("  MORNING CROSS SCANNER")
    print("  EMA / SMA Crossover on 5-min Candles")
    print("=" * 55)

    cfg = load_config()
    symbols = load_symbols()

    # Validate credentials
    if not os.getenv("ANGELONE_API_KEY") or os.getenv("ANGELONE_API_KEY", "").startswith("YOUR_"):
        print("\nERROR: Fill in your Angel One credentials in .env")
        print("  Required: ANGELONE_API_KEY, ANGELONE_CLIENT_CODE, ANGELONE_PIN, ANGELONE_TOTP_SECRET")
        print("  Get API key from: https://smartapi.angelone.in")
        return

    ema_p = cfg.get("ema_period", 13)
    ma_p = cfg.get("ma_period", 33)
    interval = cfg.get("check_interval_minutes", 3)
    tf = cfg.get("timeframe", "FIVE_MINUTE")

    print(f"\n  EMA Period   : {ema_p}")
    print(f"  SMA Period   : {ma_p}")
    print(f"  Timeframe    : {tf}")
    print(f"  Check Every  : {interval} minutes")
    print(f"  Stocks       : {len(symbols)}")
    print()

    engine = ScannerEngine(cfg, symbols)
    engine.run()


if __name__ == "__main__":
    main()
