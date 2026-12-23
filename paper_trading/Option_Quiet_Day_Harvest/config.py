import os
from datetime import datetime, timedelta
from pathlib import Path
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / ".env")

# The EC2 clock (and therefore every datetime.now() in the strategy /
# framework) runs in UTC, but the NSE session is naturally expressed in IST
# (UTC+5:30). Define session times below in IST and let this helper convert
# them to the "HH:MM:SS" UTC strings the rest of the code consumes, so the
# config stays readable and there's one place doing the math.
IST_OFFSET = timedelta(hours=5, minutes=30)


def ist_to_utc(hms: str) -> str:
    """'HH:MM:SS' in IST -> 'HH:MM:SS' in UTC (wraps within a 24h day)."""
    t = datetime.strptime(hms, "%H:%M:%S")
    return (t - IST_OFFSET).strftime("%H:%M:%S")

# S3 paths
S3_BUCKET="your-s3-bucket"
S3_INDEX_OHLCV = "prod/nse/ohlcv/ohlcv_idx_parquet/ohlcv_idx.parquet"
S3_PATH_PREFIX = "userwise/strategy/shubham/live_trading/Option_Quiet_Day_Harvest/NIFTY/result"

# Strategy A parameters
# GR_THRESHOLD gates on the DTE-normalized ratio gr_n = opening_range /
# (atm_straddle / sqrt(DTE_eff)), DTE_eff = max(DTE, 0.3) -- see
# Index-Condor-DTE-Suite.pdf ("THE GATE"). This makes one threshold mean
# the same thing at 0, 1 and 4 DTE (the straddle scales with sqrt(time), so
# a raw opening_range/straddle ratio under-fires as DTE rises).
GR_THRESHOLD   = 0.45
# GR_THRESHOLD   = 0.99
# SHORT_OFFSET   = 0.012
# WING_OFFSET    = 0.024
# Short strikes: SHORT_OFFSET is a fraction of ATM (rounded to STRIKE_STEP).
# Wings: WING_OFFSET is in index POINTS beyond each short strike --
# long_put_K = short_put_K - WING_OFFSET, long_call_K = short_call_K +
# WING_OFFSET -- so every spread is exactly WING_OFFSET wide. Keep it a
# multiple of STRIKE_STEP so the wings land on listed strikes.
# WING_OFFSET is the wing for the lots held overnight (users.csv dteN_hold);
# the lots exited at SETTLE_TIME on the entry day (dteN_lots - dteN_hold, i.e.
# every lot on DTE 0) buy their wings WING_OFFSET_SAMEDAY points beyond the
# same short strikes instead -- two condors sharing the shorts, each with its
# own credit and its own TP / SL.
SHORT_OFFSET   = 0.006
WING_OFFSET    = 200
WING_OFFSET_SAMEDAY = 500
STRIKE_STEP    = 50

# Lot size for UNDERLYING's options. Lot sizes get revised periodically
# (SEBI contract-size rules), so a hardcoded number silently goes stale and
# mis-prices every trade's rupee P&L. Leave 0 to auto-derive it at startup
# from INSTRUMENTS_S3_URI (see _lookup_lot_size() in
# nifty_live_option_quiet_day_harvest.py); set explicitly only to override.
LOT_SIZE       = 65
# Per-account lot counts come entirely from users.csv (see USERS_FILE below) --
# there is no single-account fallback any more.

# Entry validity checks (skip the trade if any fail) -- see pdf "Entry
# validity checks".
MIN_SHORT_PREMIUM = 0.10     # each short leg premium must be >= this many points

# Take-profit, every DTE, per side: each lot group's put spread and call
# spread is checked on its own -- once a spread can be bought back for <=
# this fraction of its own credit, that spread (all its open lots) is closed
# early; the other side keeps running. SAMEDAY = the lots exited at
# SETTLE_TIME on the entry day (WING_OFFSET_SAMEDAY wings), HOLD = the lots
# held overnight (WING_OFFSET wings).
TP_CAPTURE_FRACTION_SAMEDAY = 0.50
TP_CAPTURE_FRACTION_HOLD    = 0.20

# Stop-loss, every DTE, per side like the TP: close a spread once buying it
# back costs >= (1 + STOPLOSS_PCT) x its credit -- i.e. the loss has
# reached STOPLOSS_PCT of the credit. Checked on the same
# TP_CHECK_INTERVAL_SEC cadence as the take-profit. STOPLOSS_ENABLED = False
# switches it off: positions then exit only on TP or at SETTLE_TIME.
STOPLOSS_ENABLED = False
STOPLOSS_PCT = 0.15

# How often (seconds) an open position (today's, or last night's held lots)
# re-checks the TP / SL buyback price off live option LTPs.
TP_CHECK_INTERVAL_SEC = 300

# Filename (under LOG_DIR) for a single running log of every result row
# across all days, in addition to the per-day dated CSVs -- created on
# first write, appended to on every later one.
COMMON_RESULTS_FILE = "quiet_day_harvest_results_all.csv"

# --- Underlying (Nifty50) ---
UNDERLYING        = "NIFTY"
OPTION_EXCHANGE   = "NFO"
# Live spot proxy: the quotes server has no "INDEX" symbol_type (only
# EQ/FUT/OPT/CE/PE are valid), so we track the front-month NIFTY future's LTP
# instead of the raw index -- see get_latest_future() in nifty_live_option_quiet_day_harvest.py.

# SYMBOL value to filter on within S3_INDEX_OHLCV (used only to center the
# strike subscription band in _spot_reference()). NIFTY's rows there are
# tagged "NIFTY 50"; if UNDERLYING is switched to SENSEX this must become
# "SENSEX" to match.
INDEX_OHLCV_SYMBOL = "NIFTY 50"

# Days-to-expiry variant(s) to trade -- the pdf (Index-Condor-DTE-Suite.pdf)
# names 0, 1 and 4. DTE picks the expiry and feeds the gr_n gate (DTE_eff);
# it also picks each account's lot counts (users.csv dteN_lots / dteN_hold).
# Every position is managed the same way whatever its DTE: TP (and SL if
# STOPLOSS_ENABLED) all day, then at SETTLE_TIME exit dteN_lots - dteN_hold
# (all lots on DTE 0), with the held lots exited at SETTLE_TIME on the
# position's own expiry day (DTE 0).
#
# DTE can be a single int (run only that variant, standing aside on days it
# doesn't match) or a list of candidates, e.g. DTE = [0, 1, 4]. With a list,
# nifty_live_option_quiet_day_harvest.main() checks each candidate against today and
# runs whichever one's target expiry lands exactly that many trading days
# (Mon-Fri only -- NSE holidays aren't excluded) from today -- there's only
# one weekly expiry, so normally exactly one candidate matches on any given
# day. If more than one matches (rare), only the first-listed one is
# traded, to avoid ever opening more than one position at once (see pdf
# "Same factor, 3 times" -- these are correlated bets on the same book).
#
# The expiry itself is not configured here -- main() resolves it at startup
# from INSTRUMENTS_S3_URI: whichever upcoming UNDERLYING options expiry
# (name == UNDERLYING, segment == f"{OPTION_EXCHANGE}-OPT") sits exactly N
# trading days from today, for whichever DTE candidate matched. If none of
# the candidates match, the strategy stands aside for the day.
DTE = [0, 1, 2, 3, 4]

# Optional manual override for the spot estimate used to center the option
# strike subscription band (see STRIKE_RANGE_PCT). Leave 0 to auto-derive it
# from the last NIFTY 50 close in S3_INDEX_OHLCV.
SPOT_REFERENCE   = 0
STRIKE_RANGE_PCT = 0.05   # subscribe strikes within +-5% of the spot estimate

# --- Opening range / session times (HH:MM:SS, IST) ---
# Real NSE session times per the pdf: opening range 09:15-09:45 IST, entry
# 09:45 IST, hold to expiry settlement 15:30 IST. Set them here in IST;
# ist_to_utc() converts to the UTC strings the strategy/framework compare
# against datetime.now() on the (UTC) EC2 box.

# OPENING_START = ist_to_utc("15:24:00")
# OPENING_END   = ist_to_utc("15:25:00")
# ENTRY_TIME    = ist_to_utc("15:27:00")
# SETTLE_TIME   = ist_to_utc("15:28:00")

# # Timer loop bounds (sample_strategy framework's START_TIME/END_TIME) --
# # a few minutes either side of the session so ticks are already flowing
# # before OPENING_START and the process stays alive past SETTLE_TIME to
# # finish sending orders/logging/S3 sync.
# START_TIME = ist_to_utc("15:24:00")
# END_TIME   = ist_to_utc("15:28:00")


OPENING_START = ist_to_utc("09:15:00")
OPENING_END   = ist_to_utc("09:45:00")
ENTRY_TIME    = ist_to_utc("09:45:00")
SETTLE_TIME   = ist_to_utc("14:50:00")
# Hold to expiry (users.csv dteN_hold): at SETTLE_TIME a DTE>=1 position
# exits only dteN_lots - dteN_hold; the held lots stay open (TP still
# checked) until SETTLE_TIME on the position's own expiry day (DTE 0). Held
# lots from several days stack -- each condor is tracked and exited on its
# own. DTE 0 always exits every lot at SETTLE_TIME.

# NSE trading holidays (weekdays the exchange is closed), "YYYY-MM-DD". On
# these days the strategy does nothing at all -- no entry, no TP/SL checks,
# no exits; held lots simply carry to the next trading day. They are also
# skipped when counting DTE. Update every year from NSE's holiday circular;
# a run in a year with no dates listed here logs a warning.
NSE_HOLIDAYS = {
    "2026-01-15",  # Municipal Corporation elections (Maharashtra)
    "2026-01-26",  # Republic Day
    "2026-03-03",  # Holi
    "2026-03-26",  # Shri Ram Navami
    "2026-03-31",  # Shri Mahavir Jayanti
    "2026-04-03",  # Good Friday
    "2026-04-14",  # Dr. Baba Saheb Ambedkar Jayanti
    "2026-05-01",  # Maharashtra Day
    "2026-05-28",  # Bakri Id
    "2026-06-26",  # Muharram
    "2026-09-14",  # Ganesh Chaturthi
    "2026-10-02",  # Mahatma Gandhi Jayanti
    "2026-10-20",  # Dussehra
    "2026-11-10",  # Diwali Balipratipada
    "2026-11-24",  # Prakash Gurpurb Sri Guru Nanak Dev
    "2026-12-25",  # Christmas
}

# Timer loop bounds (sample_strategy framework's START_TIME/END_TIME) --
# a few minutes either side of the session so ticks are already flowing
# before OPENING_START and the process stays alive past SETTLE_TIME to
# finish sending orders/logging/S3 sync.
START_TIME = ist_to_utc("09:10:00")
END_TIME   = ist_to_utc("15:30:00")


FREQUENCY_SECONDS = 5

# --- Live execution system connection (no broker credentials here) ---
HOST = "localhost"
PORT = 8765
MAX_SYMBOLS = 200

# If the sample_strategy/ package is not a sibling folder next to this
# script (e.g. on EC2 it may be checked out elsewhere), set its parent folder
# here. Leave blank to import the local sample_strategy/ folder as-is.
SAMPLE_STRATEGY_PATH = "/data/shubham/test_execution"

AWS_PROFILE_NAME = "shubham"
INSTRUMENTS_S3_URI = "s3://your-s3-bucket/prod/india/common/instruments_kite_all_symbols_today.parquet"

# --- Paper trade logging ---
LOG_TRADES = True
LOG_TICKS  = True
LOG_DIR    = "./trades"
# S3 subpath (under S3_PATH_PREFIX) the dated ticks/trades/results CSVs are
# mirrored to. Kept separate from the local dir name so they can be renamed
# independently.
LOG_S3_SUBPATH = "trades"
DEFAULT_ORDER_TAG = "quiet_day_harvest"



# --- Multi-user live trading (order_router / state_store / users) ---
# Roster of real accounts to trade, one row per user:
#   user_id,client_id,lots,status      (status = active | inactive)
# Path is resolved relative to this file's directory if not absolute. If the
# file is absent, or present with zero active accounts, the strategy alerts
# (log + Google Chat, see fill_check.send_gchat()) and stands aside for the
# day -- it never trades a synthetic/placeholder account.
USERS_FILE = "users.csv"

# Lock file, atomic JSON run-state, order ledger and raw order-response log
# all live here on local disk (the source of truth for crash recovery).
STATE_DIR = "./state"

# The state artefacts (harvest_state.json, orders_ledger.csv,
# order_responses.log) are also mirrored to
#   s3://S3_BUCKET/S3_PATH_PREFIX/<STATE_S3_SUBPATH>/
# On startup, any of those files that is missing locally is pulled back from
# here first -- so a replaced or wiped box resumes the open position instead
# of starting a fresh entry. The host-local lock file is never synced.
STATE_S3_SUBPATH = "state"

# OUR order router's live gate (separate from LIVE_ORDERS_ENABLED above).
# Both must be set for a real order to leave the box: LIVE_TRADING_ENABLED
# True *and* LIVE_TRADING_CONFIRMATION exactly equal to the confirmation
# text ("I_UNDERSTAND_THIS_SENDS_REAL_ORDERS"). Otherwise the router logs the
# intent to the ledger as a paper row and sends nothing.
LIVE_TRADING_ENABLED = True
LIVE_TRADING_CONFIRMATION = "I_UNDERSTAND_THIS_SENDS_REAL_ORDERS"
# LIVE_ORDERS_ENABLED = False
# LIVE_ORDERS_CONFIRMATION = ""

# Does the execution system send a reply frame back on the order websocket?
#   True  -> after each send, wait up to ORDER_SEND_TIMEOUT_SEC for one frame
#            and log it (raw_response / order_responses.log). A timeout counts
#            as a failed send.
#   False -> fire-and-forget: send the frame, do not wait for anything, mark
#            the leg SENT with an empty raw_response (note="no-reply-mode").
# Leave True for the first test run so we can see what (if anything) comes
# back; flip to False if that shows the server never replies.
ORDER_EXPECT_REPLY = False

# Per-leg live-order send: seconds to wait for the execution system's reply
# (only when ORDER_EXPECT_REPLY), and how many times to retry a leg on a
# send/ws error before giving up and marking that user MANUAL_REVIEW (other
# users are unaffected).
ORDER_SEND_TIMEOUT_SEC = 10
ORDER_MAX_RETRIES = 1

# --- Post-send fill reconciliation + alerting (fill_check.py) ---
# The execution system is a *separate* process from this strategy and keeps
# its own per-day order log CSVs (order_start/order_updates/order_final),
# named <EXECUTION_LOG_DIR>/<YYYYMMDD>/<YYYYMMDD>.order_updates.csv, flushed
# on its own ~30s interval. We tag every live order with our intent_id (see
# order_router.py) so a leg can be matched back to exactly one row there.
#
# FILL_CHECK_DELAY_SEC is the total window fill_check.poll_until_complete()
# polls a batch of sends for before giving up on whatever hasn't confirmed --
# it must be >= the execution system's own flush interval (with margin), or a
# perfectly good fill can read as "not found yet" and false-alarm.
# FREQUENCY_SECONDS is how often it re-reads the CSV within that window (a
# leg confirming mid-window triggers its next action immediately, it doesn't
# wait for the rest of the window to elapse).
EXECUTION_LOG_DIR    = "/data/shubham/execution_live_logs"
FILL_CHECK_DELAY_SEC = 300
FREQUENCY_SECONDS    = 5

# Google Chat incoming-webhook URL to post fill-check alerts to (one message
# per user per batch, listing every leg that isn't cleanly status=COMPLETE /
# pending_qty=0). Read from .env (it's effectively a bearer-token secret,
# same treatment as the AWS keys above) -- leave GCHAT_WEBHOOK_URL blank
# there to just log alerts instead of sending them.
GCHAT_WEBHOOK_URL = os.getenv("GCHAT_WEBHOOK_URL", "")
LOGIC_NUMBER = 'logic10'

