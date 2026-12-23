"""Configuration for the Option Book backtest (Option Book Spec.pdf, v1.0).

Scope of this run: NIFTY 50 only
  Sleeve 1 : 09:20 ATM short straddle on 0/1 DTE (NIFTY)           spec §3
  Sleeve 2 : multi-timeframe Supertrend ATM option buy (NIFTY)     spec §4
SENSEX (sleeve 1) is not modelled here - there is no SENSEX chain in the data set.
"""
from pathlib import Path

from dotenv import load_dotenv

PROJECT_DIR = Path(__file__).parent
load_dotenv(PROJECT_DIR / ".env")  # AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY / AWS_REGION

# ---------------------------------------------------------------------------
# Data (same sources as ../logic_14_Option_buy)
# ---------------------------------------------------------------------------
S3_BUCKET = "your-s3-bucket"

# Local data folder. Defaults to the already-synced folder of logic_14_Option_buy
# (1.3 GB chain, identical S3 sources) so nothing is downloaded twice.
# Point it at PROJECT_DIR / "backtest_data" for a standalone copy, then run
# `python backtest.py --sync`.
_SHARED = PROJECT_DIR.parent / "logic_14_Option_buy" / "backtest_data"
DATA_DIR = _SHARED if _SHARED.exists() else PROJECT_DIR / "backtest_data"

# NIFTY weekly option chain, 1-min bars, one file per expiry (file date = expiry).
# s3://your-s3-bucket/userwise/strategy/satwik/opt_data_upstockx/NIFTY/nifty_data_<YYYY-MM-DD>.parquet
CHAIN_SOURCE = {
    "name": "upstox",
    "s3_bucket": S3_BUCKET,
    "s3_prefix": "userwise/strategy/satwik/opt_data_upstockx/NIFTY/",
    "local_dir": DATA_DIR / "upstox_chain",
}
OPTIONS_DATA_END = "2026-11-17"  # last day with chain data

# NIFTY continuous front-month futures, 1-min (sleeve-2 signal series).
# s3://your-s3-bucket/prod/nse/futures/data/continuous_breeze_1min/NIFTY/continuous_futures_<YYYY>.parquet.gz
# Coverage 2022-10-28 -> 2026-03-27. Later days use the option-chain parity
# forward (spot-equivalent) as the signal series - see SIGNAL_FALLBACK_TO_PROXY.
FUT_SOURCE = {
    "s3_bucket": S3_BUCKET,
    "s3_prefix": "prod/nse/futures/data/continuous_breeze_1min/NIFTY/",
    "local_dir": DATA_DIR / "fut_1min",
}

# Per-contract NIFTY futures 1-min (ICICI Breeze), used for days the continuous
# series does not cover or where it is not on the front month (e.g. 2026-03-27).
# s3://your-s3-bucket/prod/nse/futures/data/icici_breeze_1min/NIFTY/<YYYYMMDD>/NIFTY.<YYYYMMDD>.parquet.gz
# Coverage up to 2026-06-18.
FUT_CONTRACT_SOURCE = {
    "s3_bucket": S3_BUCKET,
    "s3_prefix": "prod/nse/futures/data/icici_breeze_1min/NIFTY/",
    "local_dir": DATA_DIR / "fut_contracts",
}

# Daily index OHLC (trading calendar).
S3_INDEX_OHLCV = "prod/nse/ohlcv/ohlcv_idx_parquet/ohlcv_idx.parquet"
INDEX_LOCAL = DATA_DIR / "ohlcv_idx.parquet"
INDEX_SYMBOL = "NIFTY 50"

CACHE_DIR = PROJECT_DIR / "cache"        # derived tables built by this project
RESULTS_DIR = PROJECT_DIR / "results"

# Results are always written to RESULTS_DIR; with RESULTS_TO_S3 they are also uploaded.
RESULTS_TO_S3 = False
RESULTS_S3_BUCKET = S3_BUCKET
RESULTS_S3_PREFIX = "userwise/strategy/shubham/option_book/result/"

# ---------------------------------------------------------------------------
# Backtest window / book
# ---------------------------------------------------------------------------
BACKTEST_START = "2024-10-01"   # book window (spec §1: Oct-2024 -> Nov-2026)
BACKTEST_END = OPTIONS_DATA_END
SLEEVE2_START = "2024-09-26"    # sleeve-2 signals from here (spec §8.1 "all trades 26-Sep-2024 ->");
                                # the book counts sleeve-2 trades with exit >= BACKTEST_START
CAPITAL = 500_000               # only used for % returns in the report (margin ~2.5L straddle + premium)
FULL_SESSION_MIN_HOURS = 5.0    # sessions shorter than this (Muhurat) are not trading days

SLEEVE1_ENABLED = True
SLEEVE2_ENABLED = True
PAPER = True                    # live flag, unused by the backtest
BOOK_KILL_LOSS = -15_000        # operational kill-switch (spec §5) - NOT applied in the backtest

# ATM sanity: if the best |C(k*) - P(k*)| exceeds this, the chain has no real ATM quotes
# (e.g. the sparse 2024-12-26 expiry file) -> sleeve 1 logs SKIP / sleeve 2 skips the signal.
MAX_PARITY_GAP = 100.0

# Lot size "from master". "schedule" = by trade date from LOT_SIZE_SCHEDULE (reproduces the
# spec's reference quantities: 75 from 2024-11-20, 65 from 2025-12-30); "inferred" = from
# traded volumes per (expiry, date) - unreliable in this data set (returns 25 in Jan-2025).
LOT_SIZE_SOURCE = "schedule"
# (effective_from, lot_size)
LOT_SIZE_SCHEDULE = [("2000-01-01", 50), ("2024-04-26", 25), ("2024-11-20", 75), ("2025-12-30", 65)]
LOT_CANDIDATES = [75, 65, 50, 25, 15]

# ---------------------------------------------------------------------------
# Sleeve 1 - 09:20 ATM short straddle (spec §3), NIFTY only
# ---------------------------------------------------------------------------
SLEEVE1 = {
    "index": "NIFTY",
    "strike_step": 50,
    "lots": 1,
    "dte_allowed": (0, 1),       # trading sessions to nearest weekly expiry
    # ATM reference minute (parity forward). Spec text says 09:19, but its §8.3 reference
    # trades are only reproduced with the 09:20 close (2025-05-28: 09:19 -> 24,850,
    # 09:20 -> 24,900 = spec; the other 3 reference days give the same strike either way).
    "ref_time": "09:20",
    "entry_time": "09:20",       # sell CE + PE at this minute's close
    "leg_sl_pct": 0.50,          # leg stop = entry x (1 + pct), on 1-min close
    "lock_start": 1_000,         # ratchet arms when peak MTM >= this (per lot)
    "lock_step": 500,
    "max_loss": -6_000,          # per lot per day
    "time_exit": "14:45",
}
# Sleeve-1 costs: 0.25% slippage per side + NSE statutory charges
# (reproduces the spec's sleeve-1 nets to within a few rupees per day).
S1_SLIPPAGE = 0.0025
S1_BROKERAGE_PER_ORDER = 20.0
S1_EXCH_TXN = 0.0003503         # NSE options, on premium turnover
S1_SEBI_FEE = 10 / 1e7
S1_GST = 0.18                   # on brokerage + exchange + SEBI
S1_STT_SELL = 0.001             # on sell premium
S1_STAMP_BUY = 0.00003          # on buy premium

# ---------------------------------------------------------------------------
# Sleeve 2 - multi-timeframe Supertrend ATM option buy (spec §4)
# ---------------------------------------------------------------------------
CARRY_RATE = 0.065              # futures -> spot-equivalent: P / (1 + 6.5% x T)
SESSION = ("09:15", "15:30")
TIMEFRAMES = {"5m": 5, "15m": 15, "1h": 60, "4h": 240}
ATR_PERIOD = 10                 # Wilder
FACTOR_MODE = "STD"             # STD | ADJ
FACTOR_STD = 3.0
FACTOR_ADJ = {"5m": (3.0, 6.0), "15m": (2.5, 5.0), "1h": (2.0, 4.0), "4h": (2.5, 2.5)}  # (lo, hi); 4h fixed 2.5
ER_PERIOD = 20
S2_QTY = 75                     # spec: backtest used 75 throughout (reconcile); live uses master lot
S2_USE_MASTER_LOT = False       # True -> 1 lot of the master lot size instead of S2_QTY
S2_STRIKE_STEP = 50
S2_LAST_ENTRY = "15:00"         # 5m bar must close <= this
S2_FORCED_EXIT = "15:20"        # on the option's expiry day
S2_ENTRY_LOOKFWD = 5            # minutes
S2_EXIT_LOOKFWD = 5
S2_EXIT_LOOKBACK = 30
SIGNAL_FALLBACK_TO_PROXY = True # days without futures -> option-chain parity forward (spot-equivalent)
# Proxy 1-min bar range: "synthetic" = high/low from the ATM strike's CE high - PE low /
# CE low - PE high (delta-one synthetic); "close" = close-only bars (H = L = C, ATR too small).
PROXY_RANGE = "synthetic"

# Sleeve-2 costs (spec §4.6)
S2_SLIPPAGE = 0.0025
S2_SLIP_FLOOR = 0.05            # Rs per unit per side
S2_BROKERAGE_PER_ORDER = 20.0
S2_EXCH_OTHER = 0.0004          # on entry + exit premium
S2_STT_SELL = 0.001             # on exit premium

# Slippage levels for the sensitivity table (spec §8.1)
SLIPPAGE_SWEEP = [0.0, 0.001, 0.0025, 0.005, 0.01]
