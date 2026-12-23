"""Quarterly calendar with profit locks (quarly_calender.pdf) - configuration."""
from pathlib import Path

from dotenv import load_dotenv

PROJECT_DIR = Path(__file__).parent
load_dotenv(PROJECT_DIR / ".env")

# ---------------------------------------------------------------- data (S3)
# Same source as logic_14_Option_buy: one upstox parquet per NIFTY expiry,
# s3://your-s3-bucket/userwise/strategy/satwik/opt_data_upstockx/NIFTY/nifty_data_<expiry>.parquet
# Monthly-expiry files carry ~3 months of 1-min bars, enough for the quarter-out long legs.
S3_BUCKET = "your-s3-bucket"
S3_CHAIN_PREFIX = "userwise/strategy/satwik/opt_data_upstockx/NIFTY/"
CHAIN_DIR = PROJECT_DIR / "backtest_data" / "chain"      # monthly-expiry files only
CACHE_DIR = PROJECT_DIR / "backtest_data" / "cache"
RESULTS_DIR = PROJECT_DIR / "results"
MIN_MONTHLY_SPAN_DAYS = 45      # a monthly file carries ~90 days of bars
MIN_MONTHLY_ROWS = 500_000       # a monthly file smaller than this is treated as missing (2024-12-26 is partial at source)

# ---------------------------------------------------------------- strategy
SNAP_TIME = "15:20"              # every entry / check / exit (IST)
ENTRY_RETRY_DAYS = 5             # try up to 5 trading days if a leg has no price
LONG_MONTHS_OUT = 2              # current month, next month, then this one
SHORT_DELTA = 0.70               # short legs start ~0.70 delta (in the money)
RESELL_LOW = 0.30                # |delta| below -> buy back, sell fresh 0.50
RESELL_HIGH = 0.85               # |delta| above -> buy back, sell fresh 0.50
RESELL_DELTA = 0.50
EXIT_DAYS_BEFORE = 1             # exit T-1 trading day before the short expiry
RISK_FREE = 0.065                # Black-76 discount rate

LOT_SIZE = 65                    # constant, as in the PDF
LOTS_PER_SET = 2                 # the test ran 2 lots per set; results reported per lot
CAPITAL_PER_LOT = 250_000

IS_END = "2025-09-30"            # entries up to Sep-25 are in-sample
TRIALS_K = 18                    # variants tried on the same months (for deflated Sharpe)

# Profit rules (per lot, net of costs). kind: target / ratchet / halfbook / bestop
CELLS = {
    "L0": dict(label="L0 - fixed target ₹22k/lot (reference)", kind="target", target=22_000),
    "L1": dict(label="L1 - ratchet floor, arm ₹10k/lot, floor 50% of peak", kind="ratchet", arm=10_000, floor=0.5),
    "L2": dict(label="L2 - ratchet floor, arm ₹15k/lot, floor 50% of peak", kind="ratchet", arm=15_000, floor=0.5),
    "L3": dict(label="L3 - half-book: bank 1 lot at ₹11k/lot, runner to ₹22k or ₹0", kind="halfbook",
               bank=11_000, target=22_000, stop=0),
    "L4": dict(label="L4 - ₹22k target + breakeven stop (touch ₹11k -> exit at ₹2k)", kind="bestop",
               target=22_000, touch=11_000, stop=2_000),
    "RULES_OFF": dict(label="Diagnostic - re-sell rules OFF (L0 exits)", kind="target", target=22_000, resell=False),
    "HOLD_T1": dict(label="Diagnostic - hold to T-1, no target (rules on)", kind="hold"),
}
JUDGED = ["L1", "L2", "L3", "L4"]

# ---------------------------------------------------------------- costs
SLIPPAGE_PCT = 0.0025            # of premium, per leg per side
SLIPPAGE_MIN = 0.05              # ₹ per unit
COST_LADDER = [0.0, 0.001, 0.0025, 0.005]   # 0.5% = 2x stress
BROKERAGE_PER_ORDER = 20.0
STT_SELL = 0.001                 # options, on sell premium
EXCH_TXN = 0.0003503
SEBI_FEE = 10 / 1e7
STAMP_BUY = 0.00003
GST = 0.18
