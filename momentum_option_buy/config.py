"""Settings for the Momentum Option Buying System backtest (NIFTY & SENSEX).

Every rule from "Momentum Option Buying System.pdf" lives here, so a variant
can be tested by editing this file only. Times are IST "HH:MM".
"""
from pathlib import Path

from dotenv import load_dotenv

PROJECT_DIR = Path(__file__).resolve().parent
load_dotenv(PROJECT_DIR / ".env")  # AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY / AWS_REGION

# ---------------------------------------------------------------------------
# Data (S3 -> local)
# ---------------------------------------------------------------------------
# One parquet per weekly expiry (file date = expiry), ~1 month of 1-min bars for
# every strike: timestamp, open, high, low, close, volume (in qty), oi, symbol,
# strike, type (CE/PE). Rows are forward-filled (volume 0) for untraded minutes.
#   s3://your-s3-bucket/userwise/strategy/satwik/opt_data_upstockx/NIFTY/nifty_data_<YYYY-MM-DD>.parquet
#   s3://your-s3-bucket/userwise/strategy/satwik/opt_data_upstockx/SENSEX/sensex_data_<YYYY-MM-DD>.parquet
S3_BUCKET = "your-s3-bucket"
CHAIN_S3_PREFIX = "userwise/strategy/satwik/opt_data_upstockx/{index}/"

DATA_DIR = PROJECT_DIR / "backtest_data"
CHAIN_DIR = DATA_DIR / "chain"        # chain/NIFTY/*.parquet, chain/SENSEX/*.parquet
CACHE_DIR = DATA_DIR / "cache"        # derived: forward_<INDEX>.parquet, lots_<INDEX>.parquet
RESULTS_DIR = PROJECT_DIR / "results"

# Upload the results folder to S3 after a run (off by default).
RESULTS_TO_S3 = False
RESULTS_S3_PREFIX = "userwise/strategy/shubham/momentum_option_buy/result/"

# Ignore option rows after this date (last complete expiry on S3 can be partial).
OPTIONS_DATA_END = "2026-12-03"

# ---------------------------------------------------------------------------
# Backtest window
# ---------------------------------------------------------------------------
# PDF: 2024-09-04 -> 2026-11-11. The chain starts with expiry 2024-10-03 (bars
# from 2024-08-23), so September 2024 has no true weekly option: those days are
# skipped by MAX_TRADE_DTE and only serve as indicator warm-up.
BACKTEST_START = "2024-09-04"
BACKTEST_END = "2026-11-11"
SPLIT_DATE = "2025-09-01"   # report "before / after" columns (PDF: To Sep-25 / After)

# Capital base for % returns in the PDF report (sizes are fixed, not compounded).
# PDF: ~₹1.04 L premium per NIFTY entry (one call + one put can be open) + hedge,
# plus at least 2x the backtest drawdown as risk capital -> ~₹4 L.
CAPITAL = 400_000

# ---------------------------------------------------------------------------
# Instruments
# ---------------------------------------------------------------------------
# trade_days: "every_day"   -> trade the nearest weekly expiry every session
#             "expiry_only" -> trade only on that index's own expiry day (0 DTE)
# Lot size is inferred per (expiry, date) from traded volumes (all volumes are
# multiples of the lot); the schedule is the fallback.
INDICES = {
    "NIFTY": {
        "file_prefix": "nifty_data_",
        "exchange": "NSE",
        "trade_days": "every_day",
        "lot_candidates": [75, 65, 50, 25],
        "lot_schedule": [("2000-01-01", 25), ("2024-11-20", 75), ("2025-12-30", 65)],
    },
    "SENSEX": {
        "file_prefix": "sensex_data_",
        "exchange": "BSE",
        "trade_days": "expiry_only",
        "lot_candidates": [20, 10],
        "lot_schedule": [("2000-01-01", 10), ("2024-11-20", 20)],
    },
}
TRADE_INDICES = ["NIFTY", "SENSEX"]

# Skip a day if the nearest expiry on file is more than this many calendar days
# away (data gap, i.e. not the real nearest weekly).
MAX_TRADE_DTE = 8

# ---------------------------------------------------------------------------
# Underlying series for the chart (PDF: option-implied forward ~ futures)
# ---------------------------------------------------------------------------
# Per minute: median over the PARITY_STRIKES strikes nearest ATM of K + C - P,
# using the nearest expiry strictly after the day (stable on expiry days).
# "forward" = that synthetic forward; "spot" = forward carried back to spot.
UNDERLYING = "forward"
PARITY_STRIKES = 3
RISK_FREE = 0.065

# ---------------------------------------------------------------------------
# Session (IST)
# ---------------------------------------------------------------------------
SESSION_OPEN = "09:15"
SESSION_CLOSE = "15:29"      # last 1-min bar
BAR_MINUTES = 3
LAST_ENTRY = "15:25"         # new entries only at minutes before this
TIME_EXIT = "15:28"          # everything flat at this minute
MIN_SESSION_MINUTES = 300    # shorter sessions (Muhurat etc.) are not traded

# ---------------------------------------------------------------------------
# Indicators (3-minute candles, continuous across days)
# ---------------------------------------------------------------------------
ST_CALL = (10, 3.0)          # Supertrend A (ATR len, multiplier): call filter + exit
ST_PUT = (10, 4.0)           # Supertrend B: put filter + exit
RSI_LEN = 14
BB_LEN = 20
BB_STD = 3.5
WILLR_LEN = 14
ADX_DI_LEN = 14
ADX_SMOOTH = 14
WARMUP_BARS = 200            # ignore signals until this many 3-min bars exist

# ---------------------------------------------------------------------------
# Entry rules
# ---------------------------------------------------------------------------
CALL_RSI_MIN = 75.0
CALL_WILLR_MIN = -10.0
CALL_FIRST_BAR = "09:15"     # first signal candle start (calls)

PUT_RSI_MAX = 25.0
PUT_ADX_MAX = 30.0
PUT_FIRST_BAR = "09:20"      # candle start >= 09:20 -> first is the 09:21 candle

LOTS = 4
TARGET_PREMIUM = 400.0       # strike whose LTP is closest to this
MAX_PREMIUM_DEVIATION = 0.25 # skip if the closest LTP is outside 400 ± 25% (sparse / broken chain)
REQUIRE_TRADED_BAR = True    # option must have volume in the entry minute ("filled")
MAX_ENTRIES_PER_DAY = 10     # per index (main legs, both sides)

# ---------------------------------------------------------------------------
# Exit rules (main leg) — stops are checked on 1-min closes, filled next minute
# ---------------------------------------------------------------------------
CALL_STOP_PCT = 0.15         # initial stop = entry * (1 - 0.15)
CALL_TRAIL_STEP = 0.15       # every +15% of entry ...
CALL_TRAIL_RAISE = 0.15      # ... raise the stop by 15% of entry
PUT_STOP_PCT = 0.20          # fixed, no trail
PUT_TRAIL_STEP = None
PUT_TRAIL_RAISE = None

# ---------------------------------------------------------------------------
# 0-DTE hedge: opposite-side option with |delta| ~ 0.30, same expiry, held to TIME_EXIT
# ---------------------------------------------------------------------------
HEDGE_ENABLED = {"NIFTY": True, "SENSEX": True}
HEDGE_0DTE_ONLY = True
HEDGE_DELTA = 0.30
HEDGE_MIN_PRICE = 0.5        # ignore near-zero quotes when picking the hedge

# ---------------------------------------------------------------------------
# Fills and costs
# ---------------------------------------------------------------------------
# Fills at the OPEN of the action minute (entry = minute the signal candle
# closes; exit = minute after the stop close / the candle close).
SLIPPAGE = 0.0025                                   # per side, fraction of price
SLIPPAGE_LADDER = [0.0, 0.001, 0.0025, 0.005, 0.01]

BROKERAGE_PER_ORDER = 20.0
STT_SCHEDULE = [("2000-01-01", 0.000625), ("2024-10-01", 0.001)]   # on sell premium
EXCH_TXN_SCHEDULE = {                                               # on premium turnover
    "NSE": [("2000-01-01", 0.000495), ("2024-10-01", 0.0003503)],
    "BSE": [("2000-01-01", 0.0005), ("2024-10-01", 0.000325)],
}
SEBI_FEE = 10 / 1e7
STAMP_BUY = 0.00003
GST = 0.18                   # on brokerage + exchange + SEBI
