STOCK_UNIVERSE_CSV = "nifty_stock_universe.csv"
CACHE_DIR = "cache"
SOURCE_DIR_1H = "stock_data_1h"
OUTPUT_DIR_1H = "output_data_1h"

# Backtest config
INITIAL_CAPITAL = 1_00_00_000  # 1 Crore
BACKTEST_START = "2023-01-01"
TOP_STOCKS = 10
HOLDING_DAYS = 10
MAX_PERCENTILE = 90  # Filter out A-B pairs above this percentile (weak setups)
PRICE_LOOKUP_CSV = "price_lookup.csv"
PRICE_LOOKUP_PARQUET = "price_lookup.parquet"


