"""
Quarterly Value-Area Breakout -- POC backtest config.

Every knob the backtest reads lives here. Source spec:
"Quarterly Value-Area Breakout" (SYSTEMATIC STRATEGY SPECIFICATION - LEVERAGED ETFS).

IMPORTANT DEVIATION FROM THE SPEC
--------------------------------
The published strategy runs on 1-HOUR bars (entry = hourly close crossing VAH,
ranking = 200 *hourly*-bar relative strength). The only data we have is the
EOD (daily) OHLCV store, so this POC runs the identical logic on DAILY bars:

  * volume profile is built from daily typical-price / daily volume,
  * the breakout trigger is a DAILY close crossing above VAH,
  * the RS tie-break lookback is expressed in trading days (RS_LOOKBACK_DAYS),
    chosen as the daily-bar equivalent of 200 US RTH hourly bars
    (200 / ~6.5 bars per day ~= 31 -> rounded to 30).

Results therefore will NOT reproduce the PDF's track record; treat this as a
daily-frequency approximation of the same idea.
"""

# --------------------------------------------------------------------------
# Data sources (S3)
# --------------------------------------------------------------------------
# User-supplied source. NOTE: this prefix holds individual EQUITIES only
# ({sym}.{year}.parquet.gz) -- none of the 21 leveraged ETFs nor SPY are in it.
S3_EQUITY_SOURCE_FILE_PATH = "s3://your-s3-bucket/userwise/strategy/mohnish/eod_data/usa/ohlcv/equity_adjusted"

# Where the universe ETFs + the SPY benchmark actually live: one adjusted file
# per symbol, {sym}.parquet.gz (no per-year split), columns
# date, open, high, low, close, volume.
S3_ETF_SOURCE_FILE_PATH = "s3://your-s3-bucket/userwise/strategy/mohnish/eod_data/us/ohlcv/etf_adjusted"

# The backtest reads the universe + benchmark from here.
S3_SOURCE_FILE_PATH = S3_ETF_SOURCE_FILE_PATH

# Where every output (CSVs + PDF report + run manifest) is written.
S3_PATH_TO_SAVE = "s3://your-s3-bucket/userwise/strategy/shubham/poc/version-1-usa/result"

# Also keep a local copy of everything under ./result/ .
SAVE_FILE_LOCALLY = True
LOCAL_OUTPUT_FOLDER = "result"

# --------------------------------------------------------------------------
# Universe
# --------------------------------------------------------------------------
# The 21 long / bullish leveraged ETFs from section 2 of the spec.
UNIVERSE_CSV = "symbols.csv"
UNIVERSE_SYMBOL_COL = "symbol"
BENCHMARK_SYMBOL = "SPY"          # RS denominator + buy&hold comparison

# --------------------------------------------------------------------------
# Dates
# --------------------------------------------------------------------------
CALCULATION_START_DATE = "2018-01-01"   # history loaded from here (profile / RS warm-up)
BACKTEST_START_DATE = "2020-01-01"      # first day a trade may be opened
BACKTEST_END_DATE = None                # None = last date available in the data

# --------------------------------------------------------------------------
# Volume-profile / value-area parameters  (spec section 3)
# --------------------------------------------------------------------------
PROFILE_WINDOW_DAYS = 63     # ~1 calendar quarter of bars
PROFILE_REFRESH_DAYS = 5     # recompute the profile every N trading days
HIST_BINS = 40              # equal-width price bins across [min low, max high]
VALUE_AREA_PCT = 0.70       # grow out from POC until >= 70% of window volume enclosed

# --------------------------------------------------------------------------
# Ranking -- relative strength vs SPY  (spec: "200-hour relative strength")
# --------------------------------------------------------------------------
# Daily-bar equivalent of a 200 hourly-bar lookback (see module docstring).
RS_LOOKBACK_DAYS = 30

# --------------------------------------------------------------------------
# Entry / exit / sizing  (spec sections 4-6)
# --------------------------------------------------------------------------
MAX_POSITIONS = 3           # hold at most 3 names
HOLD_DAYS = 21             # time exit: sell at the close 21 trading days after entry
POSITION_SIZE_DIVISOR = 3  # each new position = current equity / 3
USE_STOP_LOSS = False       # spec: deliberately none
USE_PROFIT_TARGET = False   # spec: deliberately none

# --------------------------------------------------------------------------
# Costs & capital
# --------------------------------------------------------------------------
INITIAL_CAPITAL = 10_0000.0  # spec track record starts at $10,000
COST_BPS_PER_SIDE = 5.0     # 5 bps (0.05%) slippage + commission, per side

# --------------------------------------------------------------------------
# Reporting
# --------------------------------------------------------------------------
TRADING_DAYS_PER_YEAR = 252
EQUITY_CURVE_FILENAME = "equity_curve.csv"
TRADE_LOG_FILENAME = "trade_log.csv"
ORDERS_LOG_FILENAME = "orders.csv"
SIGNALS_LOG_FILENAME = "signals.csv"
LEVELS_FILENAME = "value_area_levels.csv"
CURRENT_HOLDINGS_FILENAME = "current_holdings.csv"
METRICS_FILENAME = "metrics.json"
REPORT_FILENAME = "backtest_report.pdf"
RUN_MANIFEST_FILENAME = "run_manifest.json"
