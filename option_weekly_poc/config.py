"""Configuration for the Weekly POC-retest / Quarterly value-migration backtests
(spec: "Option Weekly POC ratio.pdf", v1 14-Dec-2026).

Decision-support research only: nothing here places orders.
All times are IST.
"""
from pathlib import Path

from dotenv import load_dotenv

PROJECT_DIR = Path(__file__).parent
load_dotenv(PROJECT_DIR / ".env")

# ---------------------------------------------------------------------------
# S3 data
# ---------------------------------------------------------------------------
S3_BUCKET = "your-s3-bucket"
INDICES = ("NIFTY", "BANKNIFTY")

# Front-month futures 1-min (levels + volume).
#  continuous: .../continuous_breeze_1min/<SYM>/continuous_futures_<YYYY>.parquet.gz  (to 2026-03-27)
#  contracts : .../icici_breeze_1min/<SYM>/<YYYYMMDD>/<SYM>.<YYYYMMDD>.parquet.gz     (to 2026-06-18)
S3_FUT_CONTINUOUS = "prod/nse/futures/data/continuous_breeze_1min/{sym}/"
S3_FUT_CONTRACTS = "prod/nse/futures/data/icici_breeze_1min/{sym}/"
# Upstox option 1-min OHLCV+OI, one file per expiry: <sym lower>_data_<YYYY-MM-DD>.parquet
S3_OPT_UPSTOX = "userwise/strategy/satwik/opt_data_upstockx/{sym}/"
# Daily index OHLC (spot), used only for the futures-carry study (section 7)
S3_INDEX_OHLCV = "prod/nse/ohlcv/ohlcv_idx_parquet/ohlcv_idx.parquet"
# Kite instruments snapshot (today's listed contracts): FUT expiries = upcoming monthly expiries
INSTRUMENTS_S3_URI = "s3://your-s3-bucket/prod/india/common/instruments_kite_all_symbols_today.parquet"
INDEX_SYMBOL = {"NIFTY": "NIFTY 50", "BANKNIFTY": "NIFTY BANK"}

DATA_DIR = PROJECT_DIR / "backtest_data"
CACHE_DIR = DATA_DIR / "cache"
RESULTS_DIR = PROJECT_DIR / "results"
# Like logic_14_Option_buy: results are also uploaded to S3 after every run.
RESULTS_TO_S3 = True
RESULTS_S3_PREFIX = "userwise/strategy/shubham/option_weekly_poc/result/"
KEEP_LOCAL_RESULTS = True

OPTIONS_DATA_END = "2026-12-18"     # ignore option rows after this date

# ---------------------------------------------------------------------------
# Section 1: data rules
# ---------------------------------------------------------------------------
SESSION = ("09:15", "15:29")
MIN_DAY_BARS = 300                  # days with fewer futures bars are ignored (if DROP_SHORT_DAYS)
# The spec says to ignore days with < 300 bars, but the prototype's reference
# levels only reproduce when partial days are KEPT (e.g. 2024-10-08 has 259 bars
# from 11:11 and carries the week high 25,388.40). False = match the prototype.
DROP_SHORT_DAYS = False
# "clean"     : continuous file where it holds the true front month; per-contract
#               front month where the continuous file skips a day or carries a
#               far-month contract (NIFTY 5 days, BANKNIFTY 14 days in Feb-Mar 2026).
# "continuous": continuous file as-is (reproduces the prototype, incl. those bad days).
FUT_SOURCE = "clean"
# Days without futures bars (futures data ends 2026-06-18) get a proxy built
# from the option chain: put-call-parity forward of the front-monthly expiry
# per minute, with the chain's total option volume as the "volume". It has no
# intrabar high/low (high = low = close), so results that depend on it are flagged.
FUT_PROXY_FALLBACK = True

# Lot sizes. NIFTY by expiry (spec). BANKNIFTY: "actual" = inferred per expiry
# from traded volumes in the chain (fallback schedule below); "flat" = 30.
NIFTY_LOTS = [("2000-01-01", 25), ("2024-11-28", 75), ("2026-01-01", 65)]   # (expiry >=, lot)
BANKNIFTY_LOTS_FALLBACK = [("2000-01-01", 15), ("2024-11-28", 30), ("2025-04-24", 35), ("2026-01-01", 30)]
BANKNIFTY_FLAT_LOT = 30
BANKNIFTY_LOT_MODE = "actual"       # "actual" | "flat"; the report always shows both
LOT_CANDIDATES = [75, 65, 35, 30, 25, 15]

# ---------------------------------------------------------------------------
# Section 2: shared building blocks
# ---------------------------------------------------------------------------
PROFILE_BINS = 40
VALUE_AREA = 0.70
MIN_WEEK_BARS = 300
MIN_QUARTER_BARS = 5000

ITM_DELTA = 0.60
ITM_DELTA_BAND = (0.53, 0.67)
MIN_T_DAYS = 0.2                    # floor on time to expiry for IV / delta
NO_IV_EPS = 0.05                    # price <= intrinsic + eps -> no IV
RISK_FREE = 0.0

# ---------------------------------------------------------------------------
# Section 3: Strategy 1, weekly POC-retest ratio (NIFTY)
# ---------------------------------------------------------------------------
WEEKLY = dict(
    index="NIFTY",
    sides=("short",),               # ("short",) reference | ("long",) | ("short", "long")
    itm_delta=ITM_DELTA,
    conversion="touch",             # touch | close15 | va  (15-min close beyond week W's VAH (short) / VAL (long))
    exit_time="15:15",              # 15:15 | 10:30 on expiry day
    quarterly_filter=False,         # short only if trigger close < static quarterly POC (long: above)
    expiry="next-week",             # next-week | current-week
    last_trigger_close="15:00",     # trigger bar must close at or before this time
    fill_wait_min=10,               # wait up to N minutes for all legs to print
    # --- stop loss / target (not in the spec; off by default so the reference run is unchanged)
    stop="none",                    # none | va : short (puts) stops above the PREVIOUS week's VAH, long (calls)
                                    #   below the previous week's VAL; rolling: re-read every week the trade is open
    stop_trigger="touch",           # touch (1-min high/low beyond the level) | close (1-min close beyond it)
    hold_hours=0,                   # time target: exit N trading hours after entry (0 = hold to expiry)
    start="2024-10-01",             # option data starts Oct-2024
    end=OPTIONS_DATA_END,
)

# ---------------------------------------------------------------------------
# Section 4: Strategy 2, quarterly value-migration ratio (NIFTY, BANKNIFTY)
# ---------------------------------------------------------------------------
QUARTERLY = dict(
    indices=("NIFTY", "BANKNIFTY"),
    sides=("short", "long"),
    context="loose",                # loose | strict
    target="candle",                # candle | va_width | none
    target_mult=5.0,
    conversion="touch",             # touch (day high/low) | close (daily close beyond far edge)
    min_dte=7,                      # calendar days to current-month expiry, else next monthly
    time_stop="quarter_end_q1",     # last trading day of quarter Q+1
    decision_time="15:20",          # daily close = futures close at 15:20
    eod_fill_from="15:20",          # option fill = last 1-min close at/after 15:20
    instrument="options",           # options | futures (short side, section 7)
    futures_mode="near",            # near (front month rolled at each monthly expiry) | quarterly (3rd month held)
    futures_lots=1,
    futures_margin_pct=0.12,        # approx. SPAN+exposure as fraction of notional
    start="2024-08-01",
    end=OPTIONS_DATA_END,
)

# ---------------------------------------------------------------------------
# Section 4.5: costs / capital / metrics
# ---------------------------------------------------------------------------
SLIPPAGE_PCT = 0.0025               # of premium, per leg per side
SLIPPAGE_MIN = 0.05                 # rupees per leg order per side (reproduces the prototype)
STRESS_SLIPPAGE = (0.001, 0.0025, 0.005)
SHORT_MARGIN_PCT = 0.02             # capital = net debit x lot + 2% of ATM notional per short lot
FUT_SLIPPAGE_PCT = 0.0001           # futures: 1 bp per side (section 7 study)
