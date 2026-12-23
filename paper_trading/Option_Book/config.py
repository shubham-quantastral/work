"""Option Book live trading -- single source of truth for every setting.

Strategy: Option-Book-Strategy-Guide.pdf (four sleeves: ITM call buying, bull
put spread, bear call spread, short strangle), run in "T-1" mode:

    every decision is computed from data up to the PREVIOUS trading day's
    close (the S3 futures file is refreshed each evening), and executed today
    at ENTRY_TIME.

All clock times below are IST. The EC2 box runs UTC; `ist_to_local()` turns an
IST time into the box's own clock for the framework's START/END timer.
"""

import os
from datetime import date, datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / ".env")

IST = ZoneInfo("Asia/Kolkata")


def ist_to_local(hms: str) -> str:
    """'HH:MM:SS' IST -> 'HH:MM:SS' on this machine's local clock."""
    dt = datetime.combine(date.today(), time.fromisoformat(hms), IST)
    return dt.astimezone().strftime("%H:%M:%S")


# ---------------------------------------------------------------------------
# Session times (IST)
# ---------------------------------------------------------------------------
START_TIME_IST = "09:10:00"        # process start (systemd timer fires a bit before)
MARKET_OPEN_IST = "09:15:00"
ENTRY_TIME_IST = "09:20:00"        # entries, ITM exits / rolls (yesterday's signal)
WEEKLY_EXIT_TIME_IST = "09:30:00"  # weekly structures expiring today are closed
MARKET_CLOSE_IST = "15:29:00"      # last strangle-stop check
END_TIME_IST = "15:30:00"          # process exits

# framework timer (compares against the local clock)
START_TIME = ist_to_local(START_TIME_IST)
END_TIME = ist_to_local(END_TIME_IST)
FREQUENCY_SECONDS = 5

NSE_HOLIDAYS = {
    "2026-01-15", "2026-01-26", "2026-03-03", "2026-03-26", "2026-03-31",
    "2026-04-03", "2026-04-14", "2026-05-01", "2026-05-28", "2026-06-26",
    "2026-09-14", "2026-10-02", "2026-10-20", "2026-11-10", "2026-11-24",
    "2026-12-25",
}

# ---------------------------------------------------------------------------
# Data
# ---------------------------------------------------------------------------
S3_BUCKET = "your-s3-bucket"
AWS_PROFILE_NAME = "shubham"       # falls back to the default chain if absent
# 1-min NIFTY continuous futures, refreshed each evening:
#   s3://<bucket>/<FUT_HISTORY_S3_PREFIX>/continuous_futures_<YYYY>.parquet.gz
FUT_HISTORY_S3_PREFIX = "userwise/strategy/satwik/fut_data_index_breeze/NIFTY"
S3_INDEX_OHLCV = "prod/nse/ohlcv/ohlcv_idx_parquet/ohlcv_idx.parquet"
INDEX_OHLCV_SYMBOL = "NIFTY 50"
INSTRUMENTS_S3_URI = "s3://your-s3-bucket/prod/india/common/instruments_kite_all_symbols_today.parquet"
UNDERLYING = "NIFTY"
OPTION_EXCHANGE = "NFO"
MIN_BARS_PER_DAY = 200             # drops Muhurat-type short sessions (~60 bars) from profiles
HISTORY_SESSIONS = 120             # sessions of futures history used for scores

# ---------------------------------------------------------------------------
# Strategy (PDF)
# ---------------------------------------------------------------------------
RSI_PERIOD = 14
RSI_MAX = 63.0
MAX_GAP_UP = 0.004
BIN_SIZE = 5.0
VALUE_AREA = 0.70
Z_WINDOW = 60
Z_MIN_PERIODS = 20
SCORE_THRESHOLD = 1.0
PROFILE_END_IST = "15:25"          # profile / "15:25 price" / signal low use bars up to here
RISK_FREE = 0.065
SHORT_DELTA = 0.30
WING_DELTA = 0.10
STRIKE_STEP = 50

ITM_SIGNAL_LIFE = 7                # sessions after the signal day
ITM_STRIKE_FACTOR = 0.995          # highest strike <= 0.995 x forward
ITM_MIN_DTE = 7                    # calendar days
ITM_TARGET_R = 2.0
ITM_TIME_EXIT = 14                 # sessions after entry

# ITM put buying: the mirror of the ITM call sleeve (not in the PDF, not backtested).
# Signal POC score < -SCORE_THRESHOLD; enter while the 15:25 price < signal POC,
# gap-down no bigger than ITMP_MAX_GAP_DOWN and RSI >= ITMP_RSI_MIN. Stop: 15:25
# close >= signal-day high. Signal life, expiry, 2R target, time exit and roll
# are shared with the call (ITM_* above).
ITMP_RSI_MIN = 37.0                # mirror of RSI_MAX (100 - 63)
ITMP_MAX_GAP_DOWN = 0.004          # skip a day that opened > 0.4% below the previous close
ITMP_STRIKE_FACTOR = 1.005         # lowest put strike >= 1.005 x forward
WEEKLY_MAX_DTE = 7                 # nearest expiry 1..7 calendar days ahead

STR_STOP_MULT = 3.0                # strangle overlay: exit if a leg trades >= 3x entry
# Strangle same-day exit: any open strangle is bought back at this IST time
# (entry 09:20 -> exit 15:20 the same session). None = hold to the 09:30 exit
# on expiry day (PDF rule).
STR_EXIT_TIME_IST = "15:20:00"
STOP_CHECK_INTERVAL_SEC = 60

# Quote subscription bands (fraction of the reference price)
# (reference = yesterday's 15:25 price; wide enough for a ~3% opening gap).
# If the total exceeds MAX_SYMBOLS the strikes furthest from the reference are dropped.
WEEKLY_CE_BAND = (0.95, 1.07)      # weekly expiry calls (OTM side for delta picks)
WEEKLY_PE_BAND = (0.93, 1.05)      # weekly expiry puts
ITM_CE_BAND = (0.94, 1.04)         # ITM / roll expiry calls
ITM_PE_BAND = (0.96, 1.04)         # ITM / roll expiry puts (parity forward only)
ITMP_CE_BAND = (0.96, 1.04)        # ITM put / roll expiry calls (parity forward only)
ITMP_PE_BAND = (0.96, 1.06)        # ITM put / roll expiry puts
QUOTE_WAIT_SEC = 120               # wait this long for missing quotes before skipping

# ---------------------------------------------------------------------------
# Execution system / orders (same box as Quiet-Day Harvest)
# ---------------------------------------------------------------------------
HOST = "localhost"
PORT = 8765
MAX_SYMBOLS = 200
SAMPLE_STRATEGY_PATH = "/data/shubham/test_execution"
LOG_TRADES = True
LOG_TICKS = False
LOG_DIR = "./trades"
LOG_S3_SUBPATH = "trades"
DEFAULT_ORDER_TAG = "option_book"
LOGIC_NUMBER = "logic14"           # tag sent with every order and matched in the execution log (Quiet-Day uses logic10)

USERS_FILE = "users.csv"
STATE_DIR = "./state"
STATE_S3_SUBPATH = "state"
S3_PATH_PREFIX = "userwise/strategy/shubham/live_trading/Option_Book/NIFTY"

LIVE_TRADING_ENABLED = True
LIVE_TRADING_CONFIRMATION = "I_UNDERSTAND_THIS_SENDS_REAL_ORDERS"
ORDER_EXPECT_REPLY = False
ORDER_SEND_TIMEOUT_SEC = 10
ORDER_MAX_RETRIES = 1

EXECUTION_LOG_DIR = "/data/shubham/execution_live_logs"
FILL_CHECK_DELAY_SEC = 180         # wait this long for COMPLETE per order wave
FILL_POLL_SEC = 5

GCHAT_WEBHOOK_URL = os.getenv("GCHAT_WEBHOOK_URL", "")
