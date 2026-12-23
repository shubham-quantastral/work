from pathlib import Path
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / ".env")

# --- S3 paths (live paper-trade result logs) ---
S3_BUCKET = "your-s3-bucket"
S3_PATH_PREFIX = "userwise/strategy/shubham/paper_trading/Rich_And_Quiet_Harvest/NIFTY/result"

# --- S3 paths used ONLY by bootstrap_history.py (one-time historical backfill) ---
# Same sources the Rich_and_Quiet backtest (userwise/strategy/shubham/Rich_and_Quite)
# used, so the bootstrapped daily_history.csv lines up with the validated backtest.
S3_FUTURES = "prod/nse/futures/data/continuous_breeze_1min/NIFTY"   # 1-min continuous futures -> daily OHLC
S3_CHAINS = "userwise/strategy/satwik/options/NIFTY"                # weekly chain snapshots -> ATM IV history
# Calendar days of history to backfill before going live. Needs to cover
# IV_RANK_LOOKBACK (120 trading days) + TREND_MA (50) + RV_LONG (20) with
# comfortable slack for weekends/holidays -- see bootstrap_history.py.
BOOTSTRAP_LOOKBACK_DAYS = 400

# --- Strategy B parameters (ported from Rich_and_Quiet/config.py backtest) ---
UNDERLYING = "NIFTY"
OPTION_EXCHANGE = "NFO"
STRIKE_STEP = 50

# DTE targeting for the credit spread's expiry (calendar days, not trading
# days -- matches the backtest's data.find_chain_expiry exactly).
DTE_TARGET = 3
DTE_MIN = 2
DTE_MAX = 5

# Q1 -- Vega gate (is IV rich?)
VRP_MIN = 0.0          # VRP = ATM_IV - RV_20 must be strictly positive
IV_RANK_MIN = 50       # ATM IV percentile rank (vs trailing IV_RANK_LOOKBACK days) must be >= this
IV_RANK_LOOKBACK = 120 # trailing trading days for IV rank

# Q2 -- Gamma gate (is the tape quiet?)
RV_SHORT = 5   # short-term realized-vol window (days)
RV_LONG = 20   # long-term realized-vol window (days)

# Q3 -- CPR / strike selection (prior week's H/L/C)
HEDGE_PCT = 0.01   # hedge strike ~1% beyond the short strike
TREND_MA = 50      # days for the 50-DMA bearish-trend confirmation

# Trade management (daily EOD checks; no rolling, ever)
TP_CAPTURE_FRACTION = 0.60   # exit when spread value <= (1 - this) x credit
SL_LOSS_MULT = 1.0           # exit when spread value >= (1 + this) x credit

# Black-Scholes implied-vol inversion (see bs_iv.py) -- the live quotes server
# has no IV field, only LTP/bid/ask, so today's ATM IV is backed out from the
# live CE/PE premiums. This constant risk-free rate is a simplification (no
# term structure); it only affects the vega gate's admission decision, not
# any P&L calculation, so the sensitivity is low.
RISK_FREE_RATE = 0.07

# Lot size for UNDERLYING's options. Leave 0 to auto-derive at startup from
# INSTRUMENTS_S3_URI (see _lookup_lot_size() in strategy_rich_and_quiet.py);
# set explicitly only to override.
LOT_SIZE = 0
NUM_LOTS = 1
INITIAL_CAPITAL = 200000

# --- Persisted state filenames (under LOG_DIR) ---
# Daily bar history (date, open, high, low, close, atm_iv) -- seeded once by
# bootstrap_history.py, then appended to by every live day's run. RV/IV-rank/
# CPR all read off this file; see history_store.py.
DAILY_HISTORY_FILE = "daily_history.csv"
# Today's EOD-computed signal for TOMORROW's entry (or None if standing
# aside) -- written once per day at EOD_TIME, consumed the next day's run.
PENDING_SIGNAL_FILE = "pending_signal.json"
# An open multi-day position, persisted across separate daily process runs.
POSITION_STATE_FILE = "open_position.json"
# Single running log of every result row across all days.
COMMON_RESULTS_FILE = "rich_and_quiet_results_all.csv"

# --- Session times (HH:MM:SS, UTC -- IST minus 5:30; EC2 clock runs UTC) ---
# Real NSE times: open 09:15 IST, EOD snapshot ~15:25 IST, close 15:30 IST.
OPEN_TIME = "03:46:00"    # 09:16 IST -- attempt entry shortly after open
EOD_TIME = "09:55:00"     # 15:25 IST -- daily management + signal snapshot
ENTRY_CUTOFF_TIME = "09:50:00"  # 15:20 IST -- give up on today's entry if still no quotes by here

# Timer loop bounds (sample_strategy framework's START_TIME/END_TIME) -- a
# few minutes either side of the session so ticks are flowing before
# OPEN_TIME and the process stays alive past EOD_TIME to finish orders/logs.
START_TIME = "03:40:00"   # 09:10 IST
END_TIME = "10:00:00"     # 15:30 IST
FREQUENCY_SECONDS = 5

# Strike subscription band around the spot reference (see _spot_reference()
# in strategy_rich_and_quiet.py) -- wide enough to cover both the CPR-derived
# S1/R1 strikes and the ATM straddle used for today's own IV tracking.
STRIKE_RANGE_PCT = 0.06

# --- Live execution system connection (no broker credentials here) ---
HOST = "localhost"
PORT = 8765
MAX_SYMBOLS = 200

# If the sample_strategy/ package is not a sibling folder next to this
# script, set its parent folder here. Leave blank to import the local
# sample_strategy/ folder as-is. sample_strategy/ is .gitignore'd (it's a
# shared/vendored install, not carried by each strategy's own repo -- see
# Option_Quiet_Day_Harvest's .gitignore for the same convention), so on EC2
# this must point at wherever it's actually checked out.
SAMPLE_STRATEGY_PATH = "/data/shubham/test_execution"

INSTRUMENTS_S3_URI = "s3://your-s3-bucket/prod/india/common/instruments_kite_all_symbols_today.parquet"

# --- Paper trade logging ---
LOG_TRADES = True
LOG_TICKS = True
LOG_DIR = "./paper_trades"
CLIENT_ID = "999999999"
PAPER_CLIENT_ID = "999999999"
DEFAULT_ORDER_TAG = "rich_and_quiet"

# Keep paper-only. Live order routing needs both flipped + the exact
# confirmation string in strategy_framework.LIVE_ORDER_CONFIRMATION_TEXT.
LIVE_ORDERS_ENABLED = False
LIVE_ORDERS_CONFIRMATION = ""
