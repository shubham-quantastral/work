S3_EQ_PATH = "s3://your-s3-bucket/prod/nse/ohlcv/ohlcv_nse_frontend_woInd_parquet/ohlcv_nse_frontend_woInd.parquet"
STOCK_UNIVERSE_CSV = "nifty_stock_universe.csv"

# ──────────────────────────────────────────────
# S3 paths
# ──────────────────────────────────────────────
# S3_EQ_PATH = "s3://your-s3-bucket/prod/nse/ohlcv/ohlcv_nse_frontend_woInd_parquet/ohlcv_nse_frontend_woInd.parquet"
S3_BUCKET = "your-s3-bucket"
OHLC_DAY = "prod/nse/ohlcv/ohlcv_nse_frontend_woInd_parquet/ohlcv_nse_frontend_woInd.parquet"
OHLC_5M = "s3://your-s3-bucket/prod/nse/ohlcv/ohlcv_5min_parquet/"
# S3_PREFIX_EQ_SAVE = "userwise/strategy/shubham/nested_allocation/eq/"
# S3_PREFIX_AUX_SAVE = "userwise/strategy/shubham/nested_allocation/aux_file/"

# ──────────────────────────────────────────────
# Local paths
# ──────────────────────────────────────────────
UNIVERSE_CSV = "nifty_stock_universe.csv"
LOCAL_PARQUET = "/tmp/ohlcv.parquet"
LOCAL_STOCK_DIR = "stock_files"                   # local dir for per-stock CSVs
DAILY_REFERENCE_CSV = "daily_reference.csv"
ALLOCATION_SUMMARY_CSV = "allocation_summary.csv"
CAP_ALLOCATION_CSV = "cap_allocation.csv"

OUTPUT_DIR_DAY = "stock_data_day"
OUTPUT_DIR_1H = "stock_data_1h"

CACHE_DIR_DAY = "cache_day"
CACHE_DIR_1H = "cache_1H"

# Universe columns
UNIVERSE_LARGE_CAP = "Large Cap"
UNIVERSE_MID_CAP = "Mid Cap"
UNIVERSE_SMALL_CAP = "Small Cap"
UNIVERSE_MICRO_CAP = "Micro Cap"
UNIVERSE_NIFTY_100 = "Nifty 100"

# Breadth output
BREADTH_CSV = "breadth_calculate.csv"

# Breadth column names
LARGE_CAP_5 = "large_cap_5"
LARGE_CAP_90 = "large_cap_90"
LARGE_CAP_SCORE = "large_cap_score"

MID_CAP_5 = "mid_cap_5"
MID_CAP_90 = "mid_cap_90"
MID_CAP_SCORE = "mid_cap_score"

SMALL_CAP_5 = "small_cap_5"
SMALL_CAP_90 = "small_cap_90"
SMALL_CAP_SCORE = "small_cap_score"

MICRO_CAP_5 = "micro_cap_5"
MICRO_CAP_90 = "micro_cap_90"
MICRO_CAP_SCORE = "micro_cap_score"

NIFTY_100_5 = "nifty_100_5"
NIFTY_100_90 = "nifty_100_90"
NIFTY_100_SCORE = "nifty_100_score"

# Cap allocation column names (% out of 100%)
LARGE_CAP_ALLOCATION = "large_cap_allocation"
MID_CAP_ALLOCATION = "mid_cap_allocation"
SMALL_CAP_ALLOCATION = "small_cap_allocation"
MICRO_CAP_ALLOCATION = "micro_cap_allocation"
NIFTY_100_ALLOCATION = "nifty_100_allocation"

# Rank CSVs (rows=stocks, columns=dates)
UPMOVE_RANK_CSV = "upmove_rank.csv"
PULLBACK_RANK_CSV = "pullback_rank.csv"
VOLATILITY_RANK_CSV = "volatility_rank.csv"
CORE_SCORE_CSV = "core_score.csv"
ENTRY_RANK_CSV = "entry_rank.csv"
FINAL_SCORE_CSV = "final_score.csv"
HOURLY_TIMESTAMPS = ["09:15", "10:15", "11:15", "12:15", "13:15", "14:15", "15:15"]

# Rank column names (used in per-stock CSVs)
COL_UPMOVE_RANK = "Upmove_Rank"
COL_PULLBACK_RANK = "Pullback_Rank"
COL_VOLATILITY_RANK = "Volatility_Rank"
COL_CORE_SCORE = "Core_Score"

# Risk management
SLIPPAGE_PCT = 0.0025  # 0.25%
SL_ATR_MULT = 1.5            # StopLoss = Entry - SL_ATR_MULT * ATR_14
TARGET_ATR_MULT = 2.0        # Target (normal) = Entry + TARGET_ATR_MULT * ATR_14
TARGET_ATR_MULT_EXT = 5.0    # Target (extended) = Entry + TARGET_ATR_MULT_EXT * ATR_14
BREADTH_90_THRESHOLD = 0.20  # Extended target when Breadth_90 < this
BREADTH_5_THRESHOLD = 0.45   # AND Breadth_5 > this

# Backtest config
INITIAL_CAPITAL = 10000000  # 1 Crore
BACKTEST_START = "2025-01-01"
TOP_STOCKS_PER_CAP = 3
BACKTEST_REPORTS = "backtest_reports"




