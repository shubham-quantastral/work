# ──────────────────────────────────────────────
# S3 paths
# ──────────────────────────────────────────────
S3_EQ_PATH = "s3://your-s3-bucket/prod/nse/ohlcv/ohlcv_nse_frontend_woInd_parquet/ohlcv_nse_frontend_woInd.parquet"
S3_BUCKET = "your-s3-bucket"
S3_KEY_PARQUET = "prod/nse/ohlcv/ohlcv_nse_frontend_woInd_parquet/ohlcv_nse_frontend_woInd.parquet"
S3_PREFIX_EQ_SAVE = "userwise/strategy/shubham/nested_allocation/eq/"
S3_PREFIX_AUX_SAVE = "userwise/strategy/shubham/nested_allocation/aux_file/"

# ──────────────────────────────────────────────
# Local paths
# ──────────────────────────────────────────────
UNIVERSE_CSV = "nifty_stock_universe.csv"
LOCAL_PARQUET = "/tmp/ohlcv.parquet"
LOCAL_STOCK_DIR = "stock_files"                   # local dir for per-stock CSVs
DAILY_REFERENCE_CSV = "daily_reference.csv"
ALLOCATION_SUMMARY_CSV = "allocation_summary.csv"
CAP_ALLOCATION_CSV = "cap_allocation.csv"

# ──────────────────────────────────────────────
# Parquet column names
# ──────────────────────────────────────────────
COL_DATE = "DATE_YYMMDD"
COL_SYMBOL = "SYMBOL"
COL_OPEN = "OPEN"
COL_HIGH = "HIGH"
COL_LOW = "LOW"
COL_CLOSE = "CLOSE"
COL_VOLUME = "VOLUME"

# ──────────────────────────────────────────────
# Parameters
# ──────────────────────────────────────────────
ROLLING_WINDOW = 20           # rolling window for correlation matrix, TER, log returns
REBALANCE_DAYS = 10           # rebalance every N trading days
ZSCORE_LOOKBACK = 120         # lookback for z-score normalization
MOMENTUM_WINDOW = 20          # 20-day momentum for breadth calculation
MOMENTUM_SLOW_WINDOW = 40     # 40-day momentum for acceleration calc
ATR_FAST_WINDOW = 20          # ATR window for volatility expansion (fast)
ATR_SLOW_WINDOW = 50          # ATR window for volatility expansion (slow)
TOP_STOCKS_PER_BUCKET = 4     # max stocks to pick per sector-cap bucket
MOMENTUM_Z_TOP4_AVG_MIN = 1.2 # minimum momentum_z_top4_avg to qualify
