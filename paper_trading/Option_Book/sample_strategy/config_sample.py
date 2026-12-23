"""
User-editable config for the sample strategy framework.

No broker credentials belong in this file. The running execution system owns
broker login, market-data authentication, and order routing.
"""

# --- Connection (no credentials) ---
HOST = "localhost"
PORT = 8765

# --- Subscription safety ---
MAX_SYMBOLS = 200

# --- Instruments universe ---
# Uses the user's local AWS config/profile. No AWS keys should be stored here.
AWS_PROFILE_NAME = "shubham"
INSTRUMENTS_S3_URI = "s3://your-s3-bucket/prod/india/common/instruments_kite_all_symbols_today.parquet"

# Simple stock-list example. See run_sample.py for options/futures examples.
SYMBOLS = ["RELIANCE", "INFY", "TCS"]
DEFAULT_STOCK_EXCHANGE = "NSE"

# --- Timer / strategy schedule ---
START_TIME = "09:20:00"
END_TIME = "15:15:00"
FREQUENCY_SECONDS = 60

# --- Paper trade logging ---
LOG_TRADES = True
LOG_TICKS = True
LOG_DIR = "./paper_trades"

# --- Orders ---
# Keep this False for researchers. When False, send_order() only writes a
# paper-trade row and never sends an order to the execution system.
LIVE_ORDERS_ENABLED = False
# Extra guard for production use. Researchers should not change this.
LIVE_ORDERS_CONFIRMATION = ""
CLIENT_ID = "999999999"
PAPER_CLIENT_ID = "999999999"
DEFAULT_ORDER_TAG = "sample_strategy"

