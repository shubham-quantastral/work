# ── S3 ────────────────────────────────────────────────────────────────
S3_BUCKET = "your-s3-bucket"

# Source data (full s3:// URIs for pd.read_parquet)
# SYMBOL_REFERANCE_FILE = "index_list.csv"
SYMBOL_REFERANCE_FILE = "etf_list.csv"
FILE_TYPE = "ETF"
# FILE_TYPE = "INDEX"

# S3_SOURCE_FILE_PATH = "s3://your-s3-bucket/prod/nse/ohlcv/ohlcv_idx_parquet/ohlcv_idx.parquet"
S3_SOURCE_FILE_PATH = 's3://your-s3-bucket/prod/nse/ohlcv/ohlcv_etf_parquet/ohlcv_etf.parquet'

S3_EQ_PATH = "s3://your-s3-bucket/prod/nse/ohlcv/ohlcv_nse_frontend_woInd_parquet/ohlcv_nse_frontend_woInd.parquet"

# Output prefixes
# S3_DESTINATION_FILE_PATH = "userwise/strategy/shubham/ADM_with_long_votality_index/index/"
S3_DESTINATION_FILE_PATH = "userwise/strategy/shubham/ADM_with_long_votality_index/etf/"

CONSTITUENT_SYMBOL_COL_EQ = "Symbol"
CONSTITUENT_SYMBOL_COL_ETF = "index_name"
S3_DESTINATION_FILE_PATH_EQ = "userwise/strategy/shubham/ADM_with_long_votality_index/eq/"

# ── Feature parameters ────────────────────────────────────────────────
RANKING_WINDOWS = [30, 60, 90]
ANNUAL_RISK_FREE_RATE = 0.06

# ── Supertrend parameters ────────────────────────────────────────────
SUPERTREND_PERIOD = 10
SUPERTREND_MULTIPLIER = 2

# ── RSI parameters ──────────────────────────────────────────────────
RSI_PERIOD = 14
RSI_MA_PERIOD = 20

# ── Equity (EQ) data ─────────────────────────────────────────────────
S3_PREFIX_CONSTITUENT = "userwise/strategy/shubham/constituent/"


# ── Final ranking weights (30d, 60d, 90d) ────────────────────────────
RANKING_WEIGHTS = {30: 0.5, 60: 0.3, 90: 0.2}
