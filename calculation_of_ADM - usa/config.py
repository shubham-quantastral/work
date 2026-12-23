# ── S3 ────────────────────────────────────────────────────────────────
S3_BUCKET = "your-s3-bucket"

# Source: S3 folder containing ETF OHLCV files
# Each file should have columns: date, symbol, open, high, low, close, volume
S3_ETF_FOLDER = "prod/usa/nyse/ohlcv/etfs_parquet/"

# ETF universe filter
ETF_LIST_PATH = "us_etf_list.csv"
ETF_LEVERAGE_FILTER = "1x"

# Output prefix
S3_PREFIX_ETF_SAVE = "userwise/strategy/shubham/ADM_US_etf/eft/"

# ── Feature parameters ────────────────────────────────────────────────
FIXED_WINDOWS = [30, 45]
SIGNAL_SMOOTH_WINDOW = 30
