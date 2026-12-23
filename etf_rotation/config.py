"""Settings for the ETF Ratio Rotation backtest (ETF Rotation Study.pdf, adopted 'daily v2' rules)."""
import os
from datetime import date

BASE = os.path.dirname(os.path.abspath(__file__))

# ---- data: 5-min NSE ETF bars
#   "s3"    -> read every ETF's 5-min file from S3 on each run (always latest; no local files needed)
#   "local" -> read ./data/5min/<SYM>.parquet; a missing file is downloaded from S3 once and cached
DATA_SOURCE = "s3"
DATA_FOLDER = os.path.join(BASE, "data")
FIVE_MIN_DIRS = [os.path.join(BASE, "data", "5min")]
S3_BUCKET = "your-s3-bucket"
FIVE_MIN_S3_PREFIX = "prod/nse/ohlcv/ohlcv_5min_parquet/"  # <SYM>.NSE.5min.parquet
# daily candles, used only for an ETF that has no 5-min file on S3
DAILY_FALLBACK = "s3://your-s3-bucket/prod/nse/ohlcv/ohlcv_etf_parquet/ohlcv_etf.parquet"
ENV_FILE = os.path.join(BASE, ".env")  # AWS credentials (AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY / AWS_REGION)

# ---- backtest window (study: Apr-2022 -> 20-Nov-2026; first decision Friday 2022-04-01)
BACKTEST_START_DATE = "2022-04-01"
BACKTEST_END_DATE = date.today().isoformat()   # run day; the backtest ends at the last session in the data
CAPITAL = 1_000_000

# ---- costs (study 3.5: 0.03% per side)
COST_MODEL = "flat"                # "flat" (study) or "india_etf" (actual statutory charges)
TRANSACTION_COST_BPS = 3           # per side, used when COST_MODEL == "flat"
SLIPPAGE_BPS = 0
INDIA_ETF_COSTS = {
    "brokerage_pct": 0.0, "stt_sell_pct": 0.00001, "exchange_txn_pct": 0.0000307,
    "sebi_fee_pct": 0.000001, "gst_pct": 0.18, "stamp_buy_pct": 0.00015, "dp_charge_per_sell": 15.34,
}
NO_STT_ETFS = ["GOLDBEES", "SILVERBEES", "LIQUIDBEES"]

# ---- leverage via MTF (margin trading facility)
# position size = LEVERAGE x account equity (1.3 -> Rs10L account holds Rs13L). Idle cash earns LIQUID565; any
# borrowed amount (positions above equity, i.e. negative cash) pays MTF interest per CALENDAR day.
LEVERAGE = 1.0
MTF_RATE_PER_LAKH_PER_DAY = 40     # Rs40 per Rs1,00,000 borrowed per day (= 0.04%/day, ~14.6%/yr simple)

# ---- cash = LIQUID565: 100 on the first data day, compounding 5.65%/yr on calendar days
CASH_RATE = 0.0565
CASH_BASE_DATE = "2022-01-03"

# ---- strategy parameters (study 3.2 - 3.5)
ST_PERIOD, ST_FACTOR = 10, 3       # Supertrend(10, 3), Wilder ATR
VA_BINS, VA_PCT = 60, 0.70         # monthly value area
CROSS_LOOKBACK = 5                 # "5-day cross" above monthly VAH
CORE_RANK_LOOKBACK = 61            # tie-break among qualifying core ETFs
VOL_LOOKBACK = 20                  # sector tie-break: lowest 20-day volatility
MIN_HISTORY = 30                   # ETF usable after 30 trading days
MAX_SECTORS = 3
CORE_STOP = 0.07                   # core -7% stop on daily close
# core Supertrend exit (manager's rule): a held core ETF X is checked daily on its ratio lines X/other-core (each)
# and X/cash; if at least this many close below their Supertrend -> sell at the next session's open (0 = off)
CORE_ST_EXIT_MIN = 2
# "hourly": Supertrend(10,3) on HOURLY ratio candles (09:15-10:15 ... 15:15-15:30), checked at every hourly close,
#           exit at the next candle's open (next hour, or the next session's 09:15 open after the last hour)
# "daily":  Supertrend on daily ratio candles, checked at the daily close, exit at the next session's open
CORE_ST_EXIT_TF = "hourly"
CORE_HOURLY_ST_PERIOD, CORE_HOURLY_ST_FACTOR = 20, 3   # Supertrend settings for the hourly core exit
# profit exit (manager's rule, core + sectors): daily close of the position's ratio line (core X/cash, sector
# S/NIFTYBEES) below the PREVIOUS week's VAH of that ratio AND the ETF's close above its average buy price
# -> sell at the next session's open
WEEKLY_VAH_PROFIT_EXIT = True
DRIFT_TOLERANCE = 0.02             # no re-weighting for drifts under 2% of capital
EXEC_DELAY = 0                     # extra sessions between Friday decision and execution (robustness)

# ---- outputs (POLARIS layout: uploaded to <S3_PATH_TO_SAVE>/backtest/<tag>_<file>)
S3_PATH_TO_SAVE = "s3://your-s3-bucket/userwise/strategy/shubham/etf_rotation/version-2/result"
SAVE_FILE_LOCALLY = True           # False -> local copies are deleted after the S3 upload (as in POLARIS)
UPLOAD_TO_S3 = True
RESULT_TAG = "etf_rotation_full"
BACKTEST_OUTPUT_FOLDER = os.path.join(BASE, "result", "backtest")
TRADE_LOG_FILENAME = "trade_log.csv"
ORDERS_LOG_FILENAME = "orders.csv"
EQUITY_CURVE_FILENAME = "equity_curve.csv"
CURRENT_HOLDINGS_FILENAME = "current_holdings.csv"
SIGNALS_FILENAME = "weekly_signals.csv"     # Friday decision table (every core / sector check)
REPORT_FILENAME = "etf_rotation_report.pdf"
