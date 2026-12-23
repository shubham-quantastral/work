# --- Feature contract with usa_feature_calc/ -- these six values must match
# usa_feature_calc/config.py exactly, since S3 is the only handoff between
# the two pipelines. ---
S3_FEATURE_PATH = "s3://your-s3-bucket/userwise/strategy/shubham"
FEATURE_CALCULATION_FOLDER = "usa-calculation"
SCORE_PIVOT_FILENAME = "score_pivot.parquet"
CLOSE_PIVOT_FILENAME = "close_pivot.parquet"
TURNOVER_PIVOT_FILENAME = "turnover_pivot.parquet"
MBE_BREADTH_FILENAME = "mbe_breadth.parquet"
# Display-only: the risk-off threshold feature_calc used to compute the
# regime column, for drawing the reference band on the MBE-Z chart.
MBE_LOWER_BAND = -0.5

# --- Universe filter ---
# Names with no score (missing from score_pivot, or NaN on the date) are
# dropped first, then the remaining names are ranked by trailing 20MA
# turnover (from feature_calc) and only the top TOP_N_UNIVERSE most-liquid
# names are considered before scoring -- applied per rebalance date, not
# once globally, so it can't look ahead at a name's future liquidity.
TOP_N_UNIVERSE = 500
HIGHEST_PRICE = 4000
LOWEST_PRICE = 0.5

# --- Strategy / backtest parameters ---
BACKTEST_START_DATE = "2020-01-01"
CAPITAL = 1000000
REBALANCE_EVERY_N_DAYS = 21
TOP_N_HOLDINGS = 20
TARGET_WEIGHT = 1.0 / TOP_N_HOLDINGS
COST_BPS = 15

# --- Output ---
CURRENCY_SYMBOL = "$"        # report display only -- USA book is priced in USD
S3_PATH_TO_SAVE = "s3://your-s3-bucket/userwise/strategy/shubham/sentinel/version-1-usa/result"
BACKTEST_OUTPUT_FOLDER = "backtest"
TRADE_LOG_FILENAME = "trade_log.csv"        # one row per closed round-trip (entry -> exit)
ORDERS_LOG_FILENAME = "orders.csv"          # one row per execution leg (entry/trim/topup/exit)
EQUITY_CURVE_FILENAME = "equity_curve.csv"
CURRENT_HOLDINGS_FILENAME = "current_holdings.csv"  # open positions as of the last backtest date
REPORT_FILENAME = "backtest_report.pdf"
