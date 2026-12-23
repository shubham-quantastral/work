import os

# ---------------------------------------------------------------------------
# Data source
# ---------------------------------------------------------------------------
S3_DATA_PATH = "s3://your-s3-bucket/prod/nse/ohlcv/ohlcv_nse_a16/ohlcv_nse_a16.parquet"
S3_PATH_TO_SAVE = "s3://your-s3-bucket/userwise/strategy/shubham/own-holding/version-1/result"

EXCHANGE = "NSE"

# Local cache of the S3 parquet file (231MB) so repeated backtest runs don't
# re-download from S3 every time. Delete this file (or shrink CACHE_TTL_HOURS)
# to force a refresh once new data lands upstream.
LOCAL_DATA_CACHE_PATH = "cache/ohlcv_nse_a16.parquet"
CACHE_TTL_HOURS = 12

# ---------------------------------------------------------------------------
# Universe
# ---------------------------------------------------------------------------
SYMBOL_CSV_PATH = "Symbol.csv"
SYMBOL_COLUMN = "Symbol"

# ---------------------------------------------------------------------------
# Strategy: moving averages
# ---------------------------------------------------------------------------
MA_PERIODS = [2, 4, 8, 16, 32,64, 252]

# Weight applied to each MA's % distance from current close when building the
# composite score. Keys must match MA_PERIODS exactly.
# SCORE_WEIGHTS = {
#     2: 0.40,
#     3: 0.30,
#     17: 0.15,
#     21: 0.10,
#     56: 0.05,
#     252: 0.0
# }

SCORE_WEIGHTS = {
    2: 0.0,
    4: 0.20,
    8: 0.20,
    16: 0.20,
    32: 0.10,
    64: 0.10,
    252: 0.20
    
}

# SCORE_WEIGHTS = {
#     2: 0.20,
#     3: 0.20,
#     17: 0.10,
#     21: 0.10,
#     56: 0.10,
#     252: 0.30
# }

# Rebalance cadence, in trading days.
REBALANCE_EVERY_N_DAYS = 21

# The backtest runs two independent sleeves off separate halves of
# INITIAL_CAPITAL: one ranks the universe ascending (smallest/weakest score
# first -> picks stocks that just barely cleared all MAs, i.e. the least
# extended), the other descending (most extended / strongest momentum
# first). See backtest.run(). Each sleeve holds up to TOP_N positions on
# its own, so the combined portfolio can hold up to 2 * TOP_N names.
TOP_N = 25

# Filter 2: close must be <= the highest intraday `high` over the preceding
# N trading days (today excluded) - i.e. skip stocks that just made a fresh
# N-day high, on top of filter 1 (close > all MAs).
HIGH_FILTER_LOOKBACK_DAYS = 400

# Filter 3: look at the highest intraday `high` over a HIGH_FILTER_LOOKBACK_DAYS
# window that ends REBALANCE_EVERY_N_DAYS days ago (i.e. the most recent
# rebalance cycle is excluded entirely, not just today - unlike filter 2
# above). Close must not exceed that older high by more than this fraction.
HIGH_FILTER_TOLERANCE_PCT = 0.1  # 10%

# Trade-log-only diagnostic (does not affect any buy/sell decision): slope
# of the 252-day MA, recorded at entry as ma_252_slope_pct - the % change in
# the 252-day MA itself over the preceding MA_252_SLOPE_LOOKBACK_DAYS trading
# days. Positive = the long-term average was still rising when the position
# was opened; negative = it was already turning down.
MA_252_SLOPE_LOOKBACK_DAYS = 21

# ---------------------------------------------------------------------------
# Trading costs / rebalancing behavior
# ---------------------------------------------------------------------------
REBALANCE_CHARGE_PCT = 0.0025  # 0.25%, applied to both buy and sell trade value

# Trailing stop-loss, checked every trading day (not just rebalance days).
# If a holding's close falls to/below this fraction below its highest close
# since entry, it is sold immediately at that day's close. Proceeds go to
# cash and sit there until the *next* scheduled rebalance (they are not
# redeployed same-day).
TRAILING_STOP_LOSS_PCT = 0.20  # 10%

# On a rebalance date, a currently-held stock is only sold if its return
# since entry is below this fraction. A position doing at least this well
# is kept as-is even if it no longer passes the entry filters or fell out
# of the top-N by score. See Portfolio.rebalance() in portfolio.py.
REBALANCE_MIN_RETURN_PCT = 0.10  # 5%

# ---------------------------------------------------------------------------
# Backtest
# ---------------------------------------------------------------------------
BACKTEST_START_DATE = "2021-01-01"
BACKTEST_END_DATE = None  # None = latest date available in the data
INITIAL_CAPITAL = 1000_000.0

# Fraction of INITIAL_CAPITAL allocated to each sleeve in backtest.run().
# Must sum to 1.0.
ASCENDING_CAPITAL_PCT = 0.0
DESCENDING_CAPITAL_PCT = 1.0

# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------
OUTPUT_DIR = "output"
HOLDINGS_FILENAME = "current_holding.csv"
TRADE_LOG_FILENAME = "trade_log.csv"
REPORT_FILENAME = "report.pdf"

UPLOAD_RESULTS_TO_S3 = False  # set True to also push output/ to S3_PATH_TO_SAVE

# ---------------------------------------------------------------------------
# AWS credentials: taken from the environment (.env is loaded by main.py via
# python-dotenv). Do NOT hardcode credentials here.
# ---------------------------------------------------------------------------
AWS_ACCESS_KEY_ID = os.environ.get("AWS_ACCESS_KEY_ID")
AWS_SECRET_ACCESS_KEY = os.environ.get("AWS_SECRET_ACCESS_KEY")
AWS_REGION = os.environ.get("AWS_REGION", "ap-south-1")
