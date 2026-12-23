from pathlib import Path
from dotenv import load_dotenv
import os

load_dotenv(Path(__file__).parent / ".env")

# S3 paths
S3_FUTURES = "your-s3-bucket/prod/nse/futures/data/continuous_breeze_1min/NIFTY"
S3_CHAINS  = "your-s3-bucket/userwise/strategy/satwik/options/NIFTY"
S3_PATH_PREFIX = "userwise/strategy/shubham/Option_Quiet_Day_Harvest/result"

# Strategy A parameters
GR_THRESHOLD   = 0.55   
SHORT_OFFSET   = 0.006  
WING_OFFSET    = 0.018  
STRIKE_STEP    = 50     
LOT_SIZE       = 75
INITIAL_CAPITAL = 10_000_000  # INR 1 crore
ENTRY_TIME     = "09:45"
SETTLE_TIME    = "15:20"
OPENING_START  = "09:15"
OPENING_END    = "09:44"  
