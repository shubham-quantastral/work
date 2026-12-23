"""NIFTY VAL-Reclaim 2+2 (see 'NIFTY VAL-Reclaim 2+2 — Developer Spec.pdf').

Data is read from the logic_14_Option_buy project (already synced from S3 there):
  futures : continuous_breeze_1min NIFTY  -> backtest_data/fut_1min/continuous_futures_<YYYY>.parquet.gz
  options : upstox NIFTY 1-min per expiry -> backtest_data/upstox_chain/nifty_data_<expiry>.parquet
"""
from pathlib import Path

PROJECT_DIR = Path(__file__).parent
DATA_ROOT = Path("/home/shubham/quant_work/logic_14_Option_buy/backtest_data")
FUT_DIR = DATA_ROOT / "fut_1min"
CHAIN_DIR = DATA_ROOT / "upstox_chain"
RESULTS_DIR = PROJECT_DIR / "results"
REFERENCE_CSV = PROJECT_DIR / "reference_trades.csv"

# Test window (options window Oct-2024 -> Nov-2026)
START = "2024-10-01"
END = "2026-11-30"

# 1. Data
SESSION = ("09:15", "15:29")
MIN_BARS_PER_DAY = 300
CARRY_RATE = 0.065

# 2. Levels
BIN_FRAC = 0.0005          # bin width = 0.0005 x median price of the period
VALUE_AREA = 0.70
MIN_PERIOD_BARS = 10
SMA_DAYS = 50
CANDLE_MIN = 15
N_CANDLES = 4

# 3. Entry window (signal minute i)
ENTRY_FROM = "09:30"
ENTRY_TO = "14:45"

# 4. Option & position
MIN_EXPIRY_DAYS = 3
STRIKE_STEP = 50
FILL_LOOKAHEAD = 5         # minutes
LOT_SIZE = 65
LOTS_A = 2                 # intraday
LOTS_B = 2                 # overnight
TARGET_R = 2.0

# 5. Exits
EOD_TIME = "15:20"

# 6. Costs
COST_MULT = 1.0            # 2.0 for the 2x-cost run

# Report (backtest.pdf): returns are shown on this fixed capital (not compounded)
CAPITAL = 1_000_000
