S3_BUCKET = "your-s3-bucket"
S3_KEY_PARQUET_DAILY = "prod/nse/ohlcv/ohlcv_nse_frontend_woInd_parquet/ohlcv_nse_frontend_woInd.parquet"
S3_KEY_PARQUET_5MINUTE = "prod/nse/ohlcv/ohlcv_5min_parquet/"
UNIVERSE_CSV = "nifty_stock_universe.csv"
OUTPUT_FOLDER_FOR_1H = "one_hour_folder"
OUTPUT_FOLDER_FOR_1D = "one_day_folder"

INDEX_TO_CALCULATE_MRS = ["NIFTYBEES", "MIDCAP", "BANKBEES"]
CONSTITUENT_FILE_FOLDER = "s3://your-s3-bucket/userwise/strategy/shubham/constituent/"

SUPERTREND_PERIOD = 22
SUPERTREND_MULTIPLIER = 4

MARKET_START = "09:15"
MARKET_END = "15:30"

DAILY_BREADTH = "daily_combine_feature.csv"
HOURLY_BREADTH = "hourly_combine_feature.csv"

PERCENTILE_LOOKBACK = 252

START_DATE = "2023-01-01"
MRS_OUTPUT = "mrs.csv"

# HRS weights (hourly composite, must sum to 1.0)
W_HBP  = 0.35
W_HBMP = 0.30
W_HBAP = 0.15
W_HTSP = 0.20

# DRS weights (daily composite, must sum to 1.0)
W_DBP  = 0.35
W_DBMP = 0.25
W_DBAP = 0.15
W_DTSP = 0.25

# MRS weights (must sum to 1.0)
W_DRS = 0.60
W_HRS = 0.40
