STOCK_UNIVERSE_CSV = "nifty_stock_universe.csv"
CACHE_DIR = "cache"
SOURCE_DIR_1H = "stock_data_1h"
MRS_CSV = "mrs.csv"          # Market Regime Signal — equity_pct column drives paper sizing

# Timeframe: "1H", "2H", or "1D"
TIMEFRAME = "1H"
OUTPUT_DIR = f"output_data_{TIMEFRAME.lower()}"
PRICE_LOOKUP_PARQUET = f"price_lookup_{TIMEFRAME.lower()}.parquet"

# Backtest config
PAPER_CAPITAL = 1_00_00_000  # 1 Crore
BACKTEST_START = "2023-01-01"
TOP_STOCKS = 10
MAX_PERCENTILE = 90    # Long: keep A-B pairs with percentile >= this (stock held up well)
MIN_TRADE_CAPITAL = 5000  # Positions below this value are fully closed on MRS downgrade

# Exit parameters (no time-based exit — only target or stoploss)
TARGET       = 0.30    # 30% profit target
STOPLOSS     = 0.09    # 9% stop loss
SLIPPAGE_PCT = 0.0025  # 0.25% slippage

# Entry filter
MAX_SIGNAL_PRICE_CHANGE_PCT = 50  # Skip trade if A-B price change % exceeds this
