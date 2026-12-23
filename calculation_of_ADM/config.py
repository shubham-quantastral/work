# ── S3 ────────────────────────────────────────────────────────────────
S3_BUCKET = "your-s3-bucket"

# Source data (full s3:// URIs for pd.read_parquet)
S3_COMM_PATH = "s3://your-s3-bucket/prod/nse/ohlcv/ohlcv_comm_parquet/ohlcv_comm.parquet"
S3_ETF_PATH = "s3://your-s3-bucket/prod/nse/ohlcv/ohlcv_etf_parquet/ohlcv_etf.parquet"
S3_EQ_PATH = "s3://your-s3-bucket/prod/nse/ohlcv/ohlcv_nse_frontend_woInd_parquet/ohlcv_nse_frontend_woInd.parquet"
S3_INDEX_PATH = "s3://your-s3-bucket/prod/nse/ohlcv/ohlcv_idx_parquet/ohlcv_idx.parquet"

# Constituent file prefixes (latest CSV is picked automatically)
S3_PREFIX_CONSTITUENT = "userwise/strategy/shubham/constituent/"
CONSTITUENT_SYMBOL_COL_EQ = "Symbol"
CONSTITUENT_SYMBOL_COL_ETF = "index_name"

# Output prefixes
S3_PREFIX_ETF_SAVE = "userwise/strategy/shubham/adaptive_relative_momentum/eft/"
S3_PREFIX_EQ_SAVE = "userwise/strategy/shubham/adaptive_relative_momentum/eq/"
S3_PREFIX_AUX_SAVE = "userwise/strategy/shubham/adaptive_relative_momentum/aux_file/"

# ── Feature parameters ────────────────────────────────────────────────
FIXED_WINDOWS = [72, 216]
SIGNAL_SMOOTH_WINDOW = 30
ANNUAL_RISK_FREE_RATE = 0.06
RF_DAYS = 365
TRADING_DAYS = 252

# ── Benchmark symbols ────────────────────────────────────────────────
NIFTY_GS_COMPOSITE_SYMBOL = "NIFTY GS COMPSITE"
NIFTY_200_SYMBOL = "NIFTY 200"
GOLD_SYMBOL = "Gold"
SILVER_SYMBOL = "Silver"
