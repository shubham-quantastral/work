# ── S3 ────────────────────────────────────────────────────────────────
S3_BUCKET = "your-s3-bucket"

# Source data (full s3:// URIs for pd.read_parquet)
# SYMBOL_REFERANCE_FILE = "index_list.csv"
SYMBOL_REFERANCE_FILE = "../etf_list.csv"
FILE_TYPE = "ETF"
# FILE_TYPE = "INDEX"

# S3_SOURCE_FILE_PATH = "s3://your-s3-bucket/prod/nse/ohlcv/ohlcv_idx_parquet/ohlcv_idx.parquet"
S3_SOURCE_FILE_PATH = 's3://your-s3-bucket/prod/nse/ohlcv/ohlcv_etf_parquet/ohlcv_etf.parquet'
S3_SOURCE_BACK_UP_FILE_PATH = "s3://your-s3-bucket/prod/nse/ohlcv/ohlcv_nse_a16/ohlcv_nse_a16.parquet"

# Output prefixes
# S3_DESTINATION_FILE_PATH = "userwise/strategy/shubham/dynamic_sl_on_exhaustion/index/"
S3_DESTINATION_FILE_PATH = "userwise/strategy/shubham/dynamic_sl_on_exhaustion/etf/"

S3_AUX_FILE_PATH = "userwise/strategy/shubham/dynamic_sl_on_exhaustion/aux/"
# s3://your-s3-bucket/userwise/strategy/shubham/dynamic_sl_on_exhaustion/aux/rolling_correlation_eigenvalue.csv
# s3://your-s3-bucket/userwise/strategy/shubham/dynamic_sl_on_exhaustion/aux/pairwise_correlation.csv

# ── Feature parameters ────────────────────────────────────────────────
RANKING_WINDOWS = [30, 60, 90]
ANNUAL_RISK_FREE_RATE = 0.06

# ── Supertrend parameters ────────────────────────────────────────────
SUPERTREND_PERIOD = 22
SUPERTREND_MULTIPLIER = 4
SUPERTREND_FAST_PERIOD = 10
SUPERTREND_FAST_MULTIPLIER = 3

# ── Final ranking weights (30d, 60d, 90d) ────────────────────────────
RANKING_WEIGHTS = {30: 0.5, 60: 0.3, 90: 0.2}

# ── Exhaustion parameters ────────────────────────────────────────────
EXHAUSTION_LOOKBACK_SHORT = 30
EXHAUSTION_LOOKBACK_LONG = 252
EXHAUSTION_ROLLING_WINDOW = 3
EXHAUSTION_EXTREME_MULTIPLIER = 2
EXHAUSTION_TRIGGER_THRESHOLD = 3

# ── Moving average periods ───────────────────────────────────────────
MA_PERIODS = [10, 20, 25, 33, 50, 120]
