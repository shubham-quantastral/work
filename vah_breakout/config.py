S3_SOURCE_FILE_PATH = "s3://your-s3-bucket/userwise/strategy/mohnish/intra_day_data/us/ohlcv/etf_adjusted"
S3_FEATURE_PATH = "s3://your-s3-bucket/userwise/strategy/shubham/vah_breakout"

# --- Volume profile (quarterly VAH/VAL/POC) ---
PROFILE_N_BINS = 40            # number of price bins spanning the quarter's low-high range
PROFILE_VALUE_AREA_PCT = 0.70  # value area = bins holding this fraction of total volume

# --- Not-wide gate: (VAH - VAL) / POC must be <= ceiling ---
NOT_WIDE_CEILING_DEFAULT = 0.30  # equity index, single-stock, commodity ETFs
NOT_WIDE_CEILING_CRYPTO = 0.80   # crypto ETFs (wider ranges)

# --- Selection & sizing ---
MAX_POSITIONS = 5
POSITION_PCT = 0.20         # fraction of current equity per position
LEVERAGE = 2.0              # multiplier applied to position notional (1.0 = no leverage)
RS_LOOKBACK_DAYS = 100      # trailing window (trading days) for ETF/SPY relative strength ranking

# --- Costs ---
COST_BPS = 0.0005  # 5 bps per fill, applied on both entry and exit

# --- Exit rules ---
STOP_LOSS_MULT = 0.90     # initial stop = entry price * this multiple (fixed, never trailed)
TIME_EXIT_DAYS = 21       # exit at close on the Nth trading day after entry if stop not hit

# --- Backtest ---
STARTING_CAPITAL = 1_000_000.0
TRADING_DAYS_PER_YEAR = 252  # used for annualizing vol/Sharpe in the report

# First date the simulation trades from (positions start flat on this date). Data from
# before this date is still loaded/used to build quarterly profiles and warm up signals/RS.
# None = start as soon as the earliest symbol has a valid live profile.
CALCULATION_DATE = "2020-01-01"