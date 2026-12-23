S3_CONSITITUENT="s3://your-s3-bucket/userwise/strategy/shubham/constituent/"
S3_SOURCE_FILE_PATH = "s3://your-s3-bucket/prod/nse/ohlcv/ohlcv_idx_parquet/ohlcv_idx.parquet"
# S3_SOURCE_FILE_PATH = 's3://your-s3-bucket/prod/nse/ohlcv/ohlcv_etf_parquet/ohlcv_etf.parquet'
S3_SOURCE_BACK_UP_FILE_PATH = "s3://your-s3-bucket/prod/nse/ohlcv/ohlcv_nse_a16/ohlcv_nse_a16.parquet"

S3_PATH_TO_SAVE="s3://your-s3-bucket/userwise/strategy/shubham/polaris/70-30-band/result"
SAVE_FILE_LOCALLY=False

INDEX_NAME_IN_CONSTITUENT="NIFTYBEES"
INDEX_NAME_IN_IDX="NIFTY 50"  # trading calendar, benchmark, and the MBE hedge leg

# Universe: local CSV (Symbol column) instead of the S3 constituent file
UNIVERSE_CSV = "symbol.csv"
UNIVERSE_SYMBOL_COL = "Symbol"
MISSING_SYMBOLS_FILENAME = "missing_symbols_report.csv"

# ── 1. Universe (70/30 spec Section 1) ──────────────────────────────────
# NSE series duplicates (-BE / -EQ / -BZ) are collapsed into ONE line per company: the series
# are spliced by date, preferring the plain symbol's print when both exist, so a name can never
# be double-counted.
SERIES_SUFFIXES = ("-BE", "-EQ", "-BZ")

# NSE SME-platform listings (-SM / -ST) are dropped from the universe entirely: thin liquidity,
# lot-size trading and circuit limits make backtest fills unrealistic, and in-sample they lost money
# in both sleeves.
EXCLUDE_SME = True
SME_SUFFIXES = ("-SM", "-ST")

# Point-in-time liquid universe (NSE Momentum final-strategy PDF Section 1, "Build the universe"):
#   turnover_i = close_i x mean(volume_i over LIQUIDITY_LOOKBACK_DAYS)
# on every rebalance (REBALANCE_EVERY_N_DAYS, from the close before the rebalance day) first keep
# the VOLATILITY_PREFILTER_SIZE names with the HIGHEST vol63 (std of VOL_LOOKBACK_DAYS daily
# returns), then rank only those by turnover and keep the top LIQUID_UNIVERSE_SIZE; membership is
# frozen until the next one.
# Only trailing data is used, so delisted names count during their liquid life (survivorship-light).
# Ranks, entries, hold-band exits and MBE breadth are all computed within this universe only.
# NSE price-band (circuit-limit) filter, applied FIRST when the universe is re-picked on a rebalance:
# names whose band is in PRICE_BAND_EXCLUDE are left out of the liquid universe. The band list is
# published daily as PRICE_BAND_FILENAME_FORMAT under PRICE_BAND_S3_PREFIX; the file with the latest
# date in its name is used for every rebalance.
PRICE_BAND_FILTER_ENABLED = False
PRICE_BAND_S3_PREFIX = "s3://your-s3-bucket/userwise/strategy/satwik/price_bands/"
PRICE_BAND_FILENAME_FORMAT = "sec_list_%d%m%Y.csv"   # e.g. sec_list_06102026.csv
PRICE_BAND_SYMBOL_COL = "Symbol"
PRICE_BAND_COL = "Band"
PRICE_BAND_EXCLUDE = (2, 5)

VOLATILITY_PREFILTER_SIZE = 1500
LIQUID_UNIVERSE_SIZE = 750
LIQUIDITY_LOOKBACK_DAYS = 63

LOCAL_OUTPUT_FOLDER = "result"

# ── 2-3. Signals ─────────────────────────────────────────────────────────
START_DATE = "2021-01-01"     # data history start (warmup for 252d MBE z-score + 63d signals)
VOL_LOOKBACK_DAYS = 63        # vol63 = std of last 63 daily simple returns
MOMENTUM_LOOKBACK_DAYS = 63   # RS = 63d return / (vol63 * sqrt(63))

# ── 4. Portfolio construction (two equal-weight sleeves) ───────────────
MOM_SLEEVE_SIZE = 15
MOM_SLEEVE_WEIGHT = 0.70      # 70% / 15 = 4.67% each
MOM_MAX_ANN_VOL = 0.65        # skip NEW momentum entries with vol63 * sqrt(252) above this (None = off);
                              # held names are not force-sold, the hold-band still decides their exit
LOWVOL_SLEEVE_SIZE = 10
LOWVOL_SLEEVE_WEIGHT = 0.30   # 30% / 10 = 3.0% each

# ── 6. Hold-band exits (membership hysteresis, on a 5-day-average rank) ─
HOLD_BAND_AVG_DAYS = 5
MOM_EXIT_RANK = 60            # drop a momentum name once its 5d-avg RS rank > 60
LOWVOL_EXIT_RANK = 30         # drop a low-vol name once its 5d-avg low-vol position > 30

# ── 7. Ordinary rebalance ────────────────────────────────────────────────
BACKTEST_START_DATE = "2022-07-12"
OOS_START_DATE = "2025-01-01"  # holdout window reported separately (spec: "2025-26 holdout")
CAPITAL = 1000000
REBALANCE_EVERY_N_DAYS = 33

TRANSACTION_COST_BPS = 15     # flat all-in cost on stock notional traded
SLIPPAGE_BPS = 0

# ── 8. MBE breadth gate ──────────────────────────────────────────────────
# 5 features (% above 20/50/200-day SMA, 4.5% up/down thrust ratio, net new 52w highs - lows),
# each z-scored over a trailing year, averaged, 10-day-EMA smoothed. Checked daily on
# yesterday's score.
MBE_ENABLED = True
MBE_ZSCORE_LOOKBACK_DAYS = 252
MBE_ZSCORE_CLIP = 3.0
MBE_SMOOTH_SPAN = 10
MBE_BURST_RETURN_PCT = 0.045
MBE_HIGH_LOW_LOOKBACK_DAYS = 252
MBE_RISK_OFF_THRESHOLD = -0.5  # go to MBE_DERISK_EXPOSURE when score <= this
MBE_REENTRY_THRESHOLD = -0.2   # back to 1.0x only once score > this (dead-band in between)
MBE_DERISK_EXPOSURE = 0.5
# "index_hedge": stock sleeves stay put; a short NIFTY futures/index-ETF leg neutralises
#                (1 - exposure) of NAV (spec Section 8). "scale_holdings": sell down the stocks.
# "scale_holdings" chosen: the book is small/mid-cap heavy, so a NIFTY 50 short has basis risk
# (Jan-Feb 2025: book -20%, NIFTY -7%, hedge barely helped).
MBE_EXECUTION = "scale_holdings"
HEDGE_COST_BPS = 5             # cost per hedge switch/resize, on hedge notional traded
HEDGE_SYMBOL = "NIFTY_HEDGE"

BACKTEST_OUTPUT_FOLDER = "result/backtest"
TRADE_LOG_FILENAME = "trade_log.csv"        # one row per closed round-trip (entry -> exit)
ORDERS_LOG_FILENAME = "orders.csv"          # one row per execution leg (entry/trim/topup/exit/hedge)
EQUITY_CURVE_FILENAME = "equity_curve.csv"
CURRENT_HOLDINGS_FILENAME = "current_holdings.csv"  # open positions as of the last backtest date
REBALANCE_HOLDINGS_FILENAME = "rebalance_holdings.csv"  # post-rebalance book on every rebalance day
REBALANCE_UNIVERSE_FILENAME = "rebalance_universe.csv"  # ranked universe on every rebalance day (by RS rank)
REPORT_FILENAME = "polaris_backtest_report.pdf"
