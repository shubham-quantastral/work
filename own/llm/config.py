"""
Trading AI Configuration
"""

# ─── Timeframe Settings ───
TIMEFRAME = "1m"              # "30s" or "1m"
SYMBOL = "NIFTY"              # Trading symbol
LOOKBACK_BARS = 500           # Bars to keep in memory
FEATURE_WINDOW = 20           # Rolling window for indicators

# ─── Model Settings ───
RETRAIN_EVERY_N_BARS = 100    # Retrain after N new bars
MIN_TRAINING_SAMPLES = 200    # Minimum samples before first train
PREDICTION_THRESHOLD = 0.6    # Confidence threshold for signal (0.5-1.0)
MODEL_SAVE_PATH = "models/"

# ─── Z-Score Settings ───
ZSCORE_WINDOW = 20
ZSCORE_ENTRY_THRESHOLD = 2.0  # Z-score > 2 = overbought, < -2 = oversold

# ─── Risk Management ───
STOP_LOSS_PCT = 0.3           # 0.3% stop loss
TARGET_PCT = 0.6              # 0.6% target (2:1 reward-risk)
MAX_TRADES_PER_SESSION = 20

# ─── Feature Engineering ───
RSI_PERIOD = 14
MACD_FAST = 12
MACD_SLOW = 26
MACD_SIGNAL = 9
BOLLINGER_WINDOW = 20
BOLLINGER_STD = 2
ATR_PERIOD = 14
EMA_PERIODS = [5, 10, 20, 50]
VOLUME_MA_PERIOD = 20
