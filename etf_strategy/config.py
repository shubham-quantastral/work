SOURCE_PATH="s3://your-s3-bucket/prod/nse/ohlcv/ohlcv_etf_parquet/ohlcv_etf.parquet"
FIVE_MIN_S3_PREFIX = "s3://your-s3-bucket/prod/nse/ohlcv/ohlcv_5min_parquet/"  # <SYM>.NSE.5min.parquet

# ---- local data cache (filled by download_data.py)
DATA_FOLDER = "data"

# ---- backtest (ETF-Strategy-Spec.pdf Section 8)
BACKTEST_START_DATE = "2023-10-06"
BACKTEST_END_DATE = "2026-11-16"
CAPITAL = 1000000
COST_MODEL = "india_etf"           # "india_etf" (actual statutory charges) or "flat" (spec: 0.25% per side)
TRANSACTION_COST_BPS = 25          # used only when COST_MODEL == "flat"
SLIPPAGE_BPS = 0                   # bid-ask spread / impact, applied to the fill price on every leg

# Actual charges on NSE ETF delivery trades (discount broker, verified Nov-2026)
INDIA_ETF_COSTS = {
    "brokerage_pct": 0.0,           # Zerodha delivery = Rs 0
    "stt_sell_pct": 0.00001,        # 0.001% sell side, equity-oriented ETFs only
    "exchange_txn_pct": 0.0000307,  # NSE 0.00307% both sides
    "sebi_fee_pct": 0.000001,       # Rs 10 per crore both sides
    "gst_pct": 0.18,                # on brokerage + exchange + SEBI fee
    "stamp_buy_pct": 0.00015,       # 0.015% buy side
    "dp_charge_per_sell": 15.34,    # Rs per scrip per day on sell (incl. GST)
}
NO_STT_ETFS = ["GOLDBEES", "SILVERBEES", "LIQUIDBEES"]  # gold / silver / liquid ETFs: STT not applicable
CASH_RATE = 0.06                   # idle cash (LIQUIDBEES) yield per year
LIQUIDITY_MIN_TRADED_VALUE = 1e7   # Rs 1 crore, 60-day median close x volume
REVERSAL_POC_SOURCE = "5min"       # "5min" or "daily" (spec's reference run used daily bars for reversal POC)

# ---- outputs (same layout / names as POLARIS, saved locally only)
BACKTEST_OUTPUT_FOLDER = "result/backtest"
TRADE_LOG_FILENAME = "trade_log.csv"        # one row per closed round-trip (entry -> exit)
ORDERS_LOG_FILENAME = "orders.csv"          # one row per execution leg (entry/trim/topup/exit)
EQUITY_CURVE_FILENAME = "equity_curve.csv"
CURRENT_HOLDINGS_FILENAME = "current_holdings.csv"  # open positions as of the last backtest date
REGIME_FILENAME = "regime.csv"              # daily breadth, washout state, gauge, risk-on/off
REPORT_FILENAME = "etf_backtest_report.pdf"
