from datetime import date

# ── Date range ─────────────────────────────────────────────────────────────
START_DATE = date(2023, 1, 1)
END_DATE   = date.today()          # change to a fixed date if needed

# ── Symbols to download ────────────────────────────────────────────────────
# Trading symbols as listed on NSE; tokens are resolved at runtime
SYMBOLS = ["NIFTYBEES", "MIDCAP", "BANKBEES"]

# ── Candle interval ────────────────────────────────────────────────────────
# Supported: ONE_MINUTE THREE_MINUTE FIVE_MINUTE TEN_MINUTE
#            FIFTEEN_MINUTE THIRTY_MINUTE ONE_HOUR ONE_DAY
INTERVAL = "FIVE_MINUTE"

# ── Exchange ───────────────────────────────────────────────────────────────
EXCHANGE = "NSE"

# ── API limits ─────────────────────────────────────────────────────────────
# Angel One caps intraday history at 30 days per call
CHUNK_DAYS = 30

# ── Output ─────────────────────────────────────────────────────────────────
OUTPUT_DIR = "csv_data"
