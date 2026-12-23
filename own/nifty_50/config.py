INSTRUMENT = {
    "exchange": "NSE",
    "symbol": "NIFTY",
    "symboltoken": "99926000",
    "interval": "ONE_MINUTE",  # SmartAPI smallest; 15-sec not available via this API
}

LOOKBACK_DAYS = 3

# Indicator parameters
MA_SHORT = 3       # 3-period SMA
EMA_MID = 9        # 9-period EMA
MA_LONG = 18       # 18-period SMA
ANGLE_WINDOW = 3   # rolling window for angle calculation
ANGLE_WINDOW_MA_SHORT = 2

# Output
OUTPUT_FILE = "15sec_nifty.csv"
SOURCE_FILE = "15sec_nifty.csv"
DEN_FILE = "nifty_50_ohlcv.csv"

# ── Backtest parameters ───────────────────────────────────────────────────────
BT_V_PCT_3MA_9EMA_MAX  = -0.01    # At V: pct_3MA_from_9EMA must be <= this (3MA well below 9EMA)
BT_V_PCT_18MA_9EMA_MIN =  0.01    # At V: pct_18MA_from_9EMA must be >= this (18MA above 9EMA)
BT_V_ANGLE_18MA_MIN    = -60.0    # At V: angle_18MA must be > this (18MA not falling too steeply)
BT_ENTRY_ANGLE_MIN     =  75.0    # Entry condition: angle_3MA must be >= this
BT_ENTRY_PCT_3MA_MIN   = -0.006   # Entry condition: pct_3MA_from_9EMA lower bound
BT_ENTRY_PCT_3MA_MAX   =  0.006   # Entry condition: pct_3MA_from_9EMA upper bound
BT_EXIT_ANGLE_MAX      =  -75.0    # Exit: angle_3MA <= this triggers angle-exit

# Case 2 entry: all MAs rising with minimum angles
BT_C2_ANGLE_3MA_MIN    =  30.0    # Case 2: angle_3MA must be > this
BT_C2_ANGLE_9EMA_MIN   =  30.0    # Case 2: angle_9EMA must be > this
BT_C2_ANGLE_18MA_MIN   =  20.0    # Case 2: angle_18MA must be > this

# ── S3 settings for OHLC collector ───────────────────────────────────────────
S3_BUCKET = "your-s3-bucket"
S3_PREFIX = "userwise/strategy/shubham/nifty50/15sec"

# ── 3/7 MA crossover strategy ─────────────────────────────────────────────────
CROSS37_DATA_FILE = "nifty_50_2.json"
CROSS37_MA_FAST   = 3
CROSS37_MA_SLOW   = 7
CROSS37_ANGLE_MIN = 45.0   # degrees; fast-MA slope at the cross must be >= this to accept the signal
