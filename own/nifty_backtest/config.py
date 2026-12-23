# config.py — All tunable parameters in one place

# ─── Data Settings ───
TIMEFRAME = "ONE_MINUTE"       # FIVE_MINUTE, FIFTEEN_MINUTE, ONE_HOUR
CANDLES_PER_DAY = 375            # 75 for 5-min (9:15 to 15:25)
LOOKBACK_DAYS = 10            # ~2 years trading days
FETCH_CHUNK_DAYS = 60           # Angel One max per request

# ─── Buffer ───
BUFFER_SIZE = 100               # Rolling buffer size (candles)

# ─── Indicator Parameters ───

# 1. Acceleration
ACC_EMA_PERIOD = 8              # EMA period for smoothing raw acceleration

# 2. Moving Averages (for angles)
MA_SHORT = 3                    # Short MA period
MA_MID = 16                     # Mid MA period
MA_LONG = 21                    # Long MA period
ANGLE_LOOKBACK = 1              # Bars for angle calculation

# 3. Polynomial Regression (on 21 MA)
POLY_WINDOW = 10                # Rolling window for polyfit
POLY_DEGREE = 2                 # Degree 2 = parabola
POLY_A_THRESHOLD = 0.15         # |a| > this = significant curve
POLY_R2_THRESHOLD = 0.70        # R² > this = good fit

# 4. MA Cross & Spread ROC (uses MA_MID and MA_LONG)
SPREAD_ROC_LOOKBACK = 2         # ROC lookback for spread

# 5. Efficiency Ratio (Arc Length)
EFF_WINDOW = 8                 # Rolling window for efficiency
EFF_TREND_THRESHOLD = 0.50      # Above = trending
EFF_CHOP_THRESHOLD = 0.30       # Below = choppy

# ─── Output ───
OUTPUT_EXCEL = "indicators_output.xlsx"
