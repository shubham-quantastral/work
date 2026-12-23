# ── S3 ──────────────────────────────────────────────────────────────────────
S3_BUCKET      = "your-s3-bucket"
S3_FUTURES     = "prod/nse/futures/data/continuous_breeze_1min/NIFTY"
S3_CHAINS      = "userwise/strategy/satwik/options/NIFTY"
S3_PATH_PREFIX = "userwise/strategy/shubham/paper_trading/Rich_And_Quiet_Backtest/result"

# ── Backtest window ──────────────────────────────────────────────────────────
START_DATE = "2024-01-01"
END_DATE   = "2025-12-31"

# ── Instrument ───────────────────────────────────────────────────────────────
LOT_SIZE        = 75        # units per lot (fixed by NSE)
LOTS            = 1         # number of lots to trade per signal
INITIAL_CAPITAL = 200_000   # starting capital in Rs
TICKER          = "NIFTY"
STRIKE_STEP     = 50        # NIFTY strike interval

# ── DTE targeting ────────────────────────────────────────────────────────────
DTE_TARGET = 3          # preferred days-to-expiry at entry
DTE_MIN    = 2          # minimum DTE accepted
DTE_MAX    = 5          # maximum DTE accepted

# ── Q1 — Vega gate (is IV rich?) ─────────────────────────────────────────────
VRP_MIN          = 0.0  # VRP must be strictly positive
IV_RANK_MIN      = 50   # IV percentile rank must be >= this
IV_RANK_LOOKBACK = 120  # trailing trading days for IV rank

# ── Q2 — Gamma gate (is tape quiet?) ─────────────────────────────────────────
RV_SHORT = 5            # short-term RV window (days)
RV_LONG  = 20           # long-term RV window (days)

# ── Q3 — CPR / Strike selection ──────────────────────────────────────────────
HEDGE_PCT = 0.01        # hedge strike ~1% beyond the short strike
TREND_MA  = 50          # days for trend MA (bearish confirmation)

# ── Trade management ─────────────────────────────────────────────────────────
TP_CAPTURE   = 0.60     # exit when 60% of credit is captured
SL_LOSS_MULT = 1.0      # exit when unrealised loss >= 1x credit (spread value >= 2x credit)
EOD_HOUR     = 15       # hour for EOD snapshot (15:25)
EOD_MINUTE   = 25

# ── NSE F&O cost model (per option leg, 1 lot) ───────────────────────────────
BROKERAGE_FLAT = 20.0     # Rs flat cap per order
BROKERAGE_PCT  = 0.0003   # 0.03% of turnover
STT_PCT        = 0.001    # 0.10% of turnover on SELL leg only (post-2024)
EXCHANGE_PCT   = 0.00035031  # NSE exchange transaction charge
SEBI_PCT       = 0.000001    # SEBI turnover fee
STAMP_PCT      = 0.00003     # 0.003% on BUY leg only
GST_PCT        = 0.18        # 18% on (brokerage + exchange + SEBI)
