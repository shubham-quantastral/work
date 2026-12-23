import os

S3_SOURCE_FILE_PATH = "s3://your-s3-bucket/userwise/strategy/mohnish/eod_data/usa/ohlcv/equity_adjusted"
S3_FEATURE_PATH = "s3://your-s3-bucket/userwise/strategy/shubham"
# Resolved relative to this file, not the process cwd, so it's found
# regardless of where `python -m usa_feature_calc.run_feature_calc` is invoked from.
UNIVERSE_CSV = os.path.join(os.path.dirname(os.path.abspath(__file__)), "symbols_above_price_floor.csv")
UNIVERSE_SYMBOL_COL = "Symbol"
MISSING_SYMBOLS_FILENAME = "missing_symbols_report.parquet"

USE_LOCAL_OHLC_CACHE = False
OHLC_CACHE_DIR = ".cache/ohlc"

CALCULATION_START_DATE = "2018-01-01"
CALCULATION_END_DATE = None  # None = latest date found in source data

# --- Feature parameters ---
MOM_12_1_SKIP_DAYS = 21
MOM_12_1_LOOKBACK_DAYS = 252
MOM_6_LOOKBACK_DAYS = 126
MA_WINDOWS = (20, 50, 200)
NEW_HIGH_LOW_WINDOW_DAYS = 252
TURNOVER_MA_WINDOW = 20

# --- Price eligibility filter ---
# Applied per date: a symbol counts toward universe stats (Pass B), the
# score pivot (Pass C), and breadth (Pass D) only on days its close falls
# in this band. A stock is excluded just on the specific days it's outside
# the band, and included again once its close re-enters it.
MIN_CLOSE_PRICE = 1.0
MAX_CLOSE_PRICE = 4000.0

# --- Breadth / MBE-Z parameters ---
MASTER_MOVE_THRESHOLD = 0.045
MASTER_SMOOTH_DAYS = 5
MBE_ZSCORE_WINDOW_DAYS = 252
MBE_EMA_SPAN = 10
MBE_LOWER_BAND = -0.5

# --- Combined deliverables written to S3_FEATURE_PATH -- the contract strategy/ reads from ---
SAVE_COMBINED_CALCULATION_FOLDER = "usa-calculation"
SCORE_PIVOT_FILENAME = "score_pivot.parquet"
CLOSE_PIVOT_FILENAME = "close_pivot.parquet"
TURNOVER_PIVOT_FILENAME = "turnover_pivot.parquet"
UNIVERSE_STATS_FILENAME = "universe_stats.parquet"
MBE_BREADTH_FILENAME = "mbe_breadth.parquet"

# --- Per-symbol scratch storage (internal to feature_calc, never read by strategy/) ---
SAVE_CALCULATION_OF_EACH_STOCK_FOLDER = "usa-calculation/stockwise"
# Only affects the ~15,000 per-stock scratch files (the expensive part -- one S3
# call each). The handful of combined files above always go to S3 regardless,
# since there are only a few of them and they're the actual deliverables.
#
# True: per-stock files go straight to S3, durable the instant each is
# written -- survives the machine dying mid-run, at the cost of a network
# round trip per symbol. False: local disk, much faster, but lost if the
# machine is lost (e.g. a spot instance reclaimed mid-run) -- only turn
# this off on a box you're not worried about losing.
SAVE_STOCKWISE_FILES_TO_S3 = True

# --- Data loading / memory ---
GC_COLLECT_EVERY_N_SYMBOLS = 250
PASS_A_MAX_WORKERS = 96
# Pass C reads + rewrites each symbol's calculation CSV directly on S3
# (no local disk) when SAVE_STOCKWISE_FILES_TO_S3, so it's I/O-bound the
# same way Pass A is and needs its own thread pool instead of running the
# rejoin/z-score loop sequentially.
PASS_C_MAX_WORKERS = 96
# Shared pool for concurrent per-year S3 GETs inside load_symbol_history --
# a symbol's ~9 year files (2018-2026) used to be fetched one round trip at a
# time, serializing an outer worker for the sum of all its request latencies.
PASS_A_YEAR_FETCH_WORKERS = 200
# Workers for the up-front symbol/year listing, partitioned by symbol first
# character so pages can be paginated in parallel instead of one sequential scan.
LISTING_WORKERS = 32
