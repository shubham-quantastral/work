S3_EQ_PATH = "s3://your-s3-bucket/prod/nse/ohlcv/ohlcv_nse_frontend_woInd_parquet/ohlcv_nse_frontend_woInd.parquet"
STOCK_UNIVERSE_CSV = "nifty_stock_universe.csv"
OUTPUT_DIR = "stock_data"
CACHE_DIR = "cache"
OHLC_5M = "s3://your-s3-bucket/prod/nse/ohlcv/ohlcv_5min_parquet/"
OUTPUT_DIR_1H = "stock_data_1h"

# Backtest config
INITIAL_CAPITAL = 1_00_00_000  # 1 Crore
BACKTEST_START = "2023-01-01"
TOP_STOCKS = 10
REBALANCE_DAYS = 10

# Bucket 1 — Mean Reversion (50% capital): 200MA < close < 50MA
BUCKET1_CAPITAL_PCT = 0.50
BUCKET1_RSI200_MIN = 10
BUCKET1_RSI200_MAX = 30
BUCKET1_RSI200_SLOPE_MIN = 10

# Bucket 2 — Momentum (50% capital): 200MA < 50MA < close
BUCKET2_CAPITAL_PCT = 0.50
BUCKET2_RSI200_MIN = 30
BUCKET2_RSI200_MAX = 75

# Risk management
TARGET_ATR_MULTIPLE = 3.0
STOPLOSS_ATR_MULTIPLE = 1.5
SLIPPAGE_PCT = 0.0025  # 0.25%
