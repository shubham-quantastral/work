import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

BANKBEES_CSV  = os.path.join(BASE_DIR, "BANKBEES_mrs.csv")
MIDCAP_CSV    = os.path.join(BASE_DIR, "MIDCAP_mrs.csv")
NIFTYBEES_CSV = os.path.join(BASE_DIR, "NIFTYBEES_mrs.csv")
EXPIRY_CSV    = os.path.join(BASE_DIR, "in.expiry.dates.csv")
OUTPUT_CSV    = os.path.join(BASE_DIR, "strategy_output.csv")

# Delta Neutral activation band
MRS_LOWER = 40
MRS_UPPER = 60

# Option legs
SHORT_DELTA = 0.30   # sell these
LONG_DELTA  = 0.15   # buy these (wings)

# Minimum DTE to enter a new position
MIN_DTE = 10

# Strategy 4 parameters
S4_RECOVERY_MULTIPLIER = 1.5   # (mrs_5ma - low_30) must exceed this × low_30
S4_MA_GAP_THRESHOLD    = 12    # |mrs_5ma - mrs_5ma_50ma| must exceed this

# Strategy 6 & 7 parameters
S67_ROLLING_DAYS    = 33   # calendar-day window for rolling high/low
S6_LOW_THRESHOLD    = 33   # rolling 33d low of avg_mrs_50ma must be above this
S6_ENTRY_CROSS      = 50   # avg_mrs_50ma crosses above this to enter
S6_EXIT_CROSS       = 40   # avg_mrs_50ma crosses below this to exit
S7_HIGH_THRESHOLD   = 67   # rolling 33d high of avg_mrs_50ma must be below this
S7_ENTRY_CROSS      = 50   # avg_mrs_50ma crosses below this to enter
S7_EXIT_CROSS       = 60   # avg_mrs_50ma crosses above this to exit
