import os
from datetime import datetime, timedelta
from pathlib import Path
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / ".env")

# The EC2 clock (and therefore every datetime.now() in the strategy /
# framework) runs in UTC, but the NSE session is naturally expressed in IST
# (UTC+5:30). Define session times below in IST and let this helper convert
# them to the "HH:MM:SS" UTC strings the rest of the code consumes, so the
# config stays readable and there's one place doing the math.
IST_OFFSET = timedelta(hours=5, minutes=30)


def ist_to_utc(hms: str) -> str:
    """'HH:MM:SS' in IST -> 'HH:MM:SS' in UTC (wraps within a 24h day)."""
    t = datetime.strptime(hms, "%H:%M:%S")
    return (t - IST_OFFSET).strftime("%H:%M:%S")

# S3 paths
S3_BUCKET="your-s3-bucket"
S3_INDEX_OHLCV = "prod/nse/ohlcv/ohlcv_idx_parquet/ohlcv_idx.parquet"

# ---------------------------------------------------------------------------
# Option-chain data (upstox only)
# ---------------------------------------------------------------------------
# s3://your-s3-bucket/userwise/strategy/satwik/opt_data_upstockx/NIFTY/nifty_data_<YYYY-MM-DD>.parquet
# -> backtest_data/upstox_chain/. One file per weekly expiry (date = expiry),
# ~1 month of 1-min bars per strike. Expiries 2024-10-03 onwards
# (2024-12-26 is sparse at source).
PROJECT_DIR = Path(__file__).parent
CHAIN_SOURCE = {
    "name": "upstox",
    "s3_bucket": S3_BUCKET,
    "s3_prefix": "userwise/strategy/satwik/opt_data_upstockx/NIFTY/",
    "local_dir": PROJECT_DIR / "backtest_data" / "upstox_chain",
}
# Ignore option rows after this date.
OPTIONS_DATA_END = "2026-12-10"   # last upstox expiry used

INDEX_LOCAL = PROJECT_DIR / "backtest_data" / "ohlcv_idx.parquet"
INDEX_SYMBOL = "NIFTY 50"
CACHE_DIR = PROJECT_DIR / "backtest_data" / "cache"     # derived tables
RESULTS_DIR = PROJECT_DIR / "results"
# Results are uploaded here (and not kept on local disk) when RESULTS_TO_S3 is True.
RESULTS_TO_S3 = True
RESULTS_S3_BUCKET = S3_BUCKET
RESULTS_S3_PREFIX = "userwise/strategy/shubham/Option_buy/result/"

# ---------------------------------------------------------------------------
# NIFTY futures 1-min (volume profiles)
# ---------------------------------------------------------------------------
# s3://your-s3-bucket/prod/nse/futures/data/continuous_breeze_1min/NIFTY/continuous_futures_<YYYY>.parquet.gz
# columns: datetime, open, high, low, close, volume, open_interest, expiry_date
# Coverage: 2022-10-28 -> 2026-03-27.
FUT_SOURCE = {
    "s3_bucket": S3_BUCKET,
    "s3_prefix": "prod/nse/futures/data/continuous_breeze_1min/NIFTY/",
    "local_dir": PROJECT_DIR / "backtest_data" / "fut_1min",
}
USE_FUTURES = True              # False -> option-chain proxy for every day
FUT_FALLBACK_TO_PROXY = True    # days with no futures (after 2026-03-27) use the proxy
FUT_SESSION = ("09:15", "15:29")  # drop pre-open bars

# ---------------------------------------------------------------------------
# Option Book strategy (Option-Book-Strategy-Guide.pdf)
# ---------------------------------------------------------------------------
CAPITAL = 1_000_000
BACKTEST_START = "2024-09-02"   # first upstox file (exp 2024-10-03) has data from 2024-08-23
BACKTEST_END = "2026-12-10"     # = OPTIONS_DATA_END

ENTRY_TIME = "15:25"           # all entries / checks (IST)
WEEKLY_EXIT_TIME = "09:30"     # credit structures closed on expiry day (IST)
PROFILE_END_TIME = "15:25"     # volume profile uses bars up to this time

# Lot size is inferred per (expiry, date) from traded volumes in the chain.
# Fallback by trade date: (effective_from, lot_size)
LOT_SIZE_SCHEDULE = [("2000-01-01", 50), ("2024-04-26", 25), ("2024-11-20", 75), ("2025-12-30", 65)]
LOT_CANDIDATES = [75, 65, 50, 25, 15]

# Filters
RSI_PERIOD = 14
RSI_MAX = 63.0
MAX_GAP_UP = 0.004             # ITM entry skipped if open > 0.4% above prev close

# Volume profile / scores
BIN_SIZE = 5.0                 # volume-profile bin in points (used when BIN_PCT is None)
# Volume-profile bin as a fraction of price (0.005 = 0.5%, ~130 pts at NIFTY 26,000).
# Bins sit on one fixed log grid shared by all days: bin k covers
# [(1+BIN_PCT)^k, (1+BIN_PCT)^(k+1)), so 1/3/5-day profiles pool cleanly.
# None = fixed BIN_SIZE-point bins (original).
BIN_PCT = 0.01
VALUE_AREA = 0.70
CARRY_RATE = 0.065             # futures -> spot carry adjustment
# False: profiles use the actual futures price, and the ITM checks (15:25 price
# vs POC, signal-day low, R, 2R target, stop) use the actual futures 15:25
# close / low. True: futures carry-adjusted to spot, ITM checks on the
# synthetic 15:25 spot and the index low (original behaviour).
FUT_CARRY_ADJUST = False
Z_WINDOW = 60
Z_MIN_PERIODS = 20             # futures from Oct-2022 -> full 60-session window long before trades
SCORE_THRESHOLD = 1.0

# Option-chain proxy for the futures profile (used only when futures are missing):
# synthetic forward (put-call parity at the ATM strike of the nearest expiry
# after the day) weighted by total chain volume per minute.
PROXY_BIAS_CORRECT = True           # shift proxy by prev-day (index close - proxy close)
NORMALISE_DAILY_VOLUME = True  # each day's volume sums to 1 (keeps futures/proxy days comparable in 3/5-day pools)

# Greeks
RISK_FREE = 0.065
SHORT_DELTA = 0.30
WING_DELTA = 0.10

# Sleeves
ITM_LOTS = 2
WEEKLY_LOTS = 3
ITM_SIGNAL_LIFE = 7            # sessions after signal day
ITM_STRIKE_FACTOR = 0.995      # highest strike <= 0.995 * futures
ITM_MIN_DTE = 7                # nearest expiry with >= 7 days left
ITM_TARGET_R = 2.0             # lot 1 exit
ITM_TIME_EXIT = 14             # lot 2 exit at session 14 after entry
ITM_ROLL_DAYS_BEFORE = 1       # roll on the session before expiry into next weekly

# ITM put buying (live sleeve ITMP, not in the PDF): mirror of the ITM call.
# Signal POC score < -SCORE_THRESHOLD; enter within ITM_SIGNAL_LIFE sessions
# while the 15:25 price < signal POC, gap-down no bigger than ITMP_MAX_GAP_DOWN
# and RSI >= ITMP_RSI_MIN (the RSI <= 63 filter does not apply to it).
# Strike: lowest put >= ITMP_STRIKE_FACTOR x forward. Stop: 15:25 close >= signal-day
# high; R = signal high - entry; lot 1 at entry - 2R, lot 2 at the 14th session;
# expiry / roll as the call.
ITMP_ENABLED = True
ITMP_LOTS = 2
ITMP_RSI_MIN = 37.0
ITMP_MAX_GAP_DOWN = 0.004
ITMP_STRIKE_FACTOR = 1.005
# Strike bands the live bot subscribes (ITM_CE_BAND lower / ITMP_PE_BAND upper):
# an ITM strike outside them is never picked (guards gaps in sparse chain files).
ITM_CE_MIN_FACTOR = 0.94
ITMP_PE_MAX_FACTOR = 1.06

# Costs (per lot, per side)
SLIPPAGE_MIN = 0.20
SLIPPAGE_PCT = 0.01
BROKERAGE_PER_ORDER = 20.0
STT_SCHEDULE = [("2000-01-01", 0.000625), ("2024-10-01", 0.001)]       # options, on sell premium
EXCH_TXN_SCHEDULE = [("2000-01-01", 0.000495), ("2024-10-01", 0.0003503)]
SEBI_FEE = 10 / 1e7
GST = 0.18
STAMP_BUY = 0.00003
