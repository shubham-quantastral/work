import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# ---------------------------------------------------------------------------
# Data source
# ---------------------------------------------------------------------------
S3_DATA_PATH = "s3://your-s3-bucket/prod/nse/ohlcv/ohlcv_nse_a16/ohlcv_nse_a16.parquet"
LOCAL_DATA_CACHE = os.path.join(BASE_DIR, "data", "ohlcv_nse_a16.parquet")
AWS_REGION = os.environ.get("AWS_REGION", "ap-south-1")

SYMBOL_CSV_PATH = os.path.join(BASE_DIR, "Symbol.csv")
EXCHANGE = "NSE"  # data source also contains BSE rows; we trade NSE only

# ---------------------------------------------------------------------------
# Backtest period
# ---------------------------------------------------------------------------
START_DATE = "2021-01-01"
END_DATE = None  # None = use the latest date available in the data

# ---------------------------------------------------------------------------
# Portfolio construction
# ---------------------------------------------------------------------------
INITIAL_CAPITAL = 1_000_000
MAX_POSITIONS = 20
REBALANCE_FREQUENCY_DAYS = 21  # trading days between rebalances

# ---------------------------------------------------------------------------
# Signal: moving-average crossover
# ---------------------------------------------------------------------------
FAST_MA_PERIOD = 3
SLOW_MA_PERIOD = 252

# ---------------------------------------------------------------------------
# Risk management (exits)
# ---------------------------------------------------------------------------
STOP_LOSS_PCT = 0.08            # hard stop measured from entry price
TRAILING_STOP_LOSS_PCT = 0.10   # trailing stop measured from peak price since entry

# ---------------------------------------------------------------------------
# Transaction costs (set to 0 to disable)
# ---------------------------------------------------------------------------
COMMISSION_PCT = 0.0005  # per trade, each side
SLIPPAGE_PCT = 0.0005    # per trade, each side

# ---------------------------------------------------------------------------
# Liquidity filter for new entries (set MIN_AVG_DAILY_VOLUME = 0 to disable)
# ---------------------------------------------------------------------------
MIN_PRICE = 5.0
MIN_AVG_DAILY_VOLUME = 10_000  # trailing 20-day average volume, in shares

# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------
OUTPUT_DIR = os.path.join(BASE_DIR, "output")
