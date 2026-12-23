import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# ---------------------------------------------------------------------------
# Data source
# ---------------------------------------------------------------------------
S3_SOURCE_BACK_UP_FILE_PATH = "s3://your-s3-bucket/prod/nse/ohlcv/ohlcv_nse_a16/ohlcv_nse_a16.parquet"
LOCAL_DATA_CACHE = os.path.join(BASE_DIR, "data", "ohlcv_nse_a16.parquet")
AWS_REGION = os.environ.get("AWS_REGION", "ap-south-1")

SYMBOL_CSV_PATH = os.path.join(BASE_DIR, "symbol.csv")
EXCHANGE = "NSE"  # cash segment; the data source also contains BSE rows

# ---------------------------------------------------------------------------
# Volatility score
# ---------------------------------------------------------------------------
VOL_WINDOWS = [5, 15, 24, 50]  # rolling windows (trading days) of daily log-return std
TOP_N = 50

# ---------------------------------------------------------------------------
# RSI signal
# ---------------------------------------------------------------------------
RSI_PERIOD = 14
RSI_THRESHOLD = 35

HISTORY_DAYS = 250  # trading days of daily signal history to write

# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------
OUTPUT_DIR = os.path.join(BASE_DIR, "output")
