"""
Strategy A -- "Quiet-Day Harvest" (gamma-gated iron condor), live trading on
config.UNDERLYING for a roster of real accounts (see users.csv / users.py).
config.DTE lists which of the three pdf variants to run -- e.g. DTE = [0, 1, 4]
-- and main() checks each candidate against today, running whichever one's
target expiry lands exactly that many trading days from today (there's only
one weekly expiry, so normally exactly one candidate matches on any given
day; see config.py and Options-Calculations-and-Logic.pdf). The expiry itself
is not hardcoded -- main() resolves it each run from config.INSTRUMENTS_S3_URI.

Multi-user model (see MULTI_USER_TRADING.md):
  * ONE process handles every account. Quotes are shared, so the signal
    (opening range, gamma gate, chosen strikes, entry premiums) is computed
    exactly once; accounts differ only by client_id and lot count.
  * All run state lives under config.STATE_DIR via state_store: a singleton
    lock, an atomically-written harvest_state.json, an append-only
    orders_ledger.csv (the idempotency source of truth on restart), and
    order_responses.log (every raw reply the execution system sent back).
  * Real orders go through order_router.OrderRouter, one send per (user, leg),
    idempotent on intent_id. A send that cannot be completed flags just that
    user MANUAL_REVIEW; the other accounts are unaffected.

Each run of this script covers one trading day and is expected to be invoked
fresh every day (cron), and kept alive within the day (systemd
Restart=always) so a crash is recovered by an immediate relaunch: on start
it takes the lock, loads harvest_state.json, and resumes from run_phase / the
ledger instead of repeating work. A DTE>=1 trade spans several daily runs.

Decision flow (see Options-Calculations-and-Logic.pdf):
  0. On startup: do nothing at all on an NSE holiday (config.NSE_HOLIDAYS).
     Take the lock, load state. An earlier trading day's run that still
     holds overnight lots is added to harvest_held.json and managed
     alongside today's run (see 5). A position opened today is
     resumed. If today's run already SETTLED/SKIPPED, only the held lots (if
     any) are managed. Otherwise resume or start a fresh run.
  1. Fresh run: check each config.DTE candidate against today
     (resolve_expiry_for_dte()); stand aside if none match.
  2. Track the opening range (config.OPENING_START-OPENING_END) from the
     front-month UNDERLYING future's LTP (live spot proxy).
  3. At config.ENTRY_TIME: gr_n = opening_range * sqrt(DTE_eff) / ATM_straddle,
     DTE_eff = max(DTE, 0.3). gr_n > config.GR_THRESHOLD -> stand aside. Else
     check entry validity and, per account, sell the iron condor scaled to
     that account's lot count for today's DTE (users.csv dteN_lots; 0 sits
     the account out).
  4. Each account's lots are two condors sharing the short strikes: the
     dteN_hold lots buy wings config.WING_OFFSET beyond the shorts, the rest
     ("sameday", every lot on DTE 0) config.WING_OFFSET_SAMEDAY beyond. Each
     condor's put spread and call spread is its own unit. Every
     config.TP_CHECK_INTERVAL_SEC (every DTE), per unit: buyback <=
     TP_CAPTURE_FRACTION_SAMEDAY / _HOLD x its credit -> exit that unit's
     lots (closed_tp); if config.STOPLOSS_ENABLED, buyback >=
     (1 + STOPLOSS_PCT) x its credit -> exit them (closed_sl). At
     config.SETTLE_TIME the sameday units still open exit (closed_settle, or
     closed_settle_partial when hold lots remain) and TP/SL
     keeps running on the held lots until END_TIME. Exits are priced off
     live leg LTPs (intrinsic value only if a quote is missing).
  5. Later trading days: the held lots keep TP/SL checks from OPENING_START
     and are exited at config.SETTLE_TIME on their own expiry day
     (closed_dte0 / closed_tp_held / closed_sl_held), without blocking the
     same process's opening-range capture and gr_n-gated fresh entry. Held
     lots from several days stack; each condor is managed on its own, and
     only one exit batch is in flight at a time.
  6. Log one result row per account per exit to
     LOG_DIR/<date>_quiet_day_harvest_results.csv (+ the common file), and
     push the day's CSVs + state artefacts to S3.

Prerequisite: the execution system (ws://HOST:PORT/quotes and ws://HOST:PORT/)
must already be running.

Run:
    python nifty_live_option_quiet_day_harvest.py
"""

from __future__ import annotations

import csv
import os
import sys
import time
from datetime import date, datetime, timedelta
from io import BytesIO
from typing import Optional

import boto3
import pandas as pd

import config
import costs
import fill_check
import order_router
import s3_utils
import state_store
import users

if config.SAMPLE_STRATEGY_PATH:
    sys.path.insert(0, os.path.expanduser(config.SAMPLE_STRATEGY_PATH))

from sample_strategy import config_sample  # noqa: E402
from sample_strategy.strategy_framework import SampleStrategy  # noqa: E402

# Our config.py is the single source of truth; override the framework's
# built-in defaults so we don't have to keep two configs in sync.
config_sample.AWS_PROFILE_NAME = config.AWS_PROFILE_NAME
config_sample.INSTRUMENTS_S3_URI = config.INSTRUMENTS_S3_URI
config_sample.MAX_SYMBOLS = config.MAX_SYMBOLS

from sample_strategy.symbol_utils import get_latest_future, load_instruments  # noqa: E402


_RESULT_FIELDS = [
    "user_id", "client_id", "lots",
    "date", "status", "expiry", "dte", "traded", "reason_skip", "spot_at_entry", "atm_strike",
    "opening_range", "atm_straddle", "dte_eff", "gr_n", "short_put_K", "long_put_K",
    "short_call_K", "long_call_K", "lot_size", "credit_pts", "spot_at_settle",
    "p_sp_exit", "p_lp_exit", "p_sc_exit", "p_lc_exit",
    "settle_val_pts", "cost_pts", "pnl_pts", "pnl_rs",
]

# Entry is two gated waves, not one flat batch: buy the protective wings
# first (wave 1), and only sell the short strikes (wave 2) once the execution
# system's own order_updates.csv shows both wings status=COMPLETE. A user
# whose wings don't confirm within config.FILL_CHECK_DELAY_SEC gets a Google
# Chat alert, a reverse trade to flatten the wings, and never gets sold.
#
# Every account's lots split into two lot groups sharing the short strikes:
# "hold" (users.csv dteN_hold, held to the expiry day) buys its wings
# config.WING_OFFSET beyond the shorts, "sameday" (the rest, exited at
# SETTLE_TIME on the entry day) config.WING_OFFSET_SAMEDAY beyond. Each
# group's put spread and call spread is then managed as its own unit -- own
# credit, own TP / SL (config.TP_CAPTURE_FRACTION_<GROUP>), own exit legs.
_GROUPS = ("sameday", "hold")
_SIDES = ("put", "call")
# unit key -> its two legs: (leg_role, signal key of the tradingsymbol,
# signal key of the entry premium, signal key of the strike) for the short
# and the wing, plus the option type and the exit-price keys. The sameday
# units' legs get their own leg_roles (shorts included) so their exits never
# share an intent_id with the hold units'.
_UNITS = {
    "sameday_put": {
        "group": "sameday", "side": "put", "stype": "PE",
        "short": ("short_put_sameday", "short_put_sym", "p_sp", "short_put_K"),
        "wing": ("long_put_sameday", "long_put_sameday_sym", "p_lp_sameday", "long_put_sameday_K"),
        "exit_px": ("p_sp_exit", "p_lp_exit"),
    },
    "sameday_call": {
        "group": "sameday", "side": "call", "stype": "CE",
        "short": ("short_call_sameday", "short_call_sym", "p_sc", "short_call_K"),
        "wing": ("long_call_sameday", "long_call_sameday_sym", "p_lc_sameday", "long_call_sameday_K"),
        "exit_px": ("p_sc_exit", "p_lc_exit"),
    },
    "hold_put": {
        "group": "hold", "side": "put", "stype": "PE",
        "short": ("short_put", "short_put_sym", "p_sp", "short_put_K"),
        "wing": ("long_put", "long_put_sym", "p_lp", "long_put_K"),
        "exit_px": ("p_sp_exit", "p_lp_exit"),
    },
    "hold_call": {
        "group": "hold", "side": "call", "stype": "CE",
        "short": ("short_call", "short_call_sym", "p_sc", "short_call_K"),
        "wing": ("long_call", "long_call_sym", "p_lc", "long_call_K"),
        "exit_px": ("p_sc_exit", "p_lc_exit"),
    },
}
_SAMEDAY_UNITS = ("sameday_put", "sameday_call")
_HOLD_UNITS = ("hold_put", "hold_call")
# (leg_role, key in signal for the tradingsymbol, symbol_type, side)
_ENTRY_WAVE1 = {  # buy the wings, per lot group
    "hold": [
        ("long_put", "long_put_sym", "PE", "BUY"),
        ("long_call", "long_call_sym", "CE", "BUY"),
    ],
    "sameday": [
        ("long_put_sameday", "long_put_sameday_sym", "PE", "BUY"),
        ("long_call_sameday", "long_call_sameday_sym", "CE", "BUY"),
    ],
}
_ENTRY_WAVE2 = [  # sell the shorts (the actual credit)
    ("short_put", "short_put_sym", "PE", "SELL"),
    ("short_call", "short_call_sym", "CE", "SELL"),
]
# Exit is per unit and NOT gated like entry -- both of the unit's legs go
# out together in one batch (buy back the short, sell out the wing); polling
# afterward just alerts on whatever isn't COMPLETE in time, with no reverse
# trade.
def _exit_legs(unit: str) -> list:
    u = _UNITS[unit]
    return [
        (u["short"][0], u["short"][1], u["stype"], "BUY"),
        (u["wing"][0], u["wing"][1], u["stype"], "SELL"),
    ]


_ENTRY_LTP_KEY = {
    "short_put": "p_sp", "long_put": "p_lp", "short_call": "p_sc", "long_call": "p_lc",
    "long_put_sameday": "p_lp_sameday", "long_call_sameday": "p_lc_sameday",
}
_EXIT_LTP_KEY = {
    role: px_key for u in _UNITS.values()
    for role, px_key in zip((u["short"][0], u["wing"][0]), u["exit_px"])
}


def _unit_credit(sig: dict, unit: str) -> float:
    """The unit's own credit: its short's entry premium minus its wing's."""
    u = _UNITS[unit]
    return sig[u["short"][2]] - sig[u["wing"][2]]


def _tp_fraction(unit: str) -> float:
    if _UNITS[unit]["group"] == "sameday":
        return config.TP_CAPTURE_FRACTION_SAMEDAY
    return config.TP_CAPTURE_FRACTION_HOLD


# ======================================================================
# Result CSV (now one row per account per day)
# ======================================================================
def _results_path() -> str:
    return os.path.join(config.LOG_DIR, f"{date.today():%Y%m%d}_quiet_day_harvest_results.csv")


def _common_results_path() -> str:
    return os.path.join(config.LOG_DIR, config.COMMON_RESULTS_FILE)


def _append_row(path: str, trade: dict) -> None:
    is_new = not (os.path.isfile(path) and os.path.getsize(path) > 0)
    with open(path, "a", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=_RESULT_FIELDS, extrasaction="ignore")
        if is_new:
            writer.writeheader()
        writer.writerow(trade)


def write_result_row(trade: dict) -> None:
    os.makedirs(config.LOG_DIR, exist_ok=True)
    _append_row(_results_path(), trade)
    _append_row(_common_results_path(), trade)
    # S3 is a mirror -- the local CSV is authoritative. A sync failure must
    # never abort a settlement loop partway through.
    try:
        s3_utils.sync_paper_trade_files(config.LOG_DIR, f"{date.today():%Y%m%d}", config.LOG_S3_SUBPATH)
        s3_utils.upload_file(_common_results_path(), f"{config.LOG_S3_SUBPATH}/{config.COMMON_RESULTS_FILE}")
    except Exception as exc:
        print(f"[quiet_day_harvest] WARN: S3 sync of result CSVs failed: {exc}")


# ======================================================================
# Shared helpers (unchanged maths)
# ======================================================================
def _round_strike(x: float) -> float:
    return round(x / config.STRIKE_STEP) * config.STRIKE_STEP


def _is_trading_day(d: date) -> bool:
    return d.weekday() < 5 and d.isoformat() not in config.NSE_HOLIDAYS


def _prev_trading_day(d: date) -> date:
    d -= timedelta(days=1)
    while not _is_trading_day(d):
        d -= timedelta(days=1)
    return d


def _trading_days_between(start: date, end: date) -> int:
    n = 0
    d = start
    while d < end:
        d += timedelta(days=1)
        if _is_trading_day(d):
            n += 1
    return n


def resolve_expiry_for_dte(
    underlying: str, exchange: str, today: date, dte: int, lookahead: int = 6
) -> Optional[str]:
    df = load_instruments()
    name_col = _find_column(df, "name", "underlying", "underlying_symbol")
    expiry_col = _find_column(df, "expiry", "expiry_date")

    mask = df[name_col].astype(str).str.strip().str.upper().eq(underlying.upper())
    try:
        segment_col = _find_column(df, "segment")
        mask &= df[segment_col].astype(str).str.strip().str.upper().eq(f"{exchange.upper()}-OPT")
    except ValueError:
        exch_col = _find_column(df, "exchange")
        type_col = _find_column(df, "instrument_type", "instrumenttype")
        mask &= df[exch_col].astype(str).str.upper().eq(exchange.upper())
        mask &= df[type_col].astype(str).str.upper().isin(["CE", "PE"])

    expiry_dates = pd.to_datetime(df.loc[mask, expiry_col], errors="coerce").dt.date
    upcoming = sorted({d for d in expiry_dates.dropna() if d >= today})

    for expiry in upcoming[:lookahead]:
        if _trading_days_between(today, expiry) == dte:
            return expiry.isoformat()
    return None


def _lookup_lot_size(underlying: str, exchange: str) -> int:
    df = load_instruments()
    name_col = _find_column(df, "name", "underlying", "underlying_symbol")
    lot_col = _find_column(df, "lot_size")

    mask = df[name_col].astype(str).str.strip().str.upper().eq(underlying.upper())
    try:
        segment_col = _find_column(df, "segment")
        mask &= df[segment_col].astype(str).str.strip().str.upper().eq(f"{exchange.upper()}-OPT")
    except ValueError:
        exch_col = _find_column(df, "exchange")
        type_col = _find_column(df, "instrument_type", "instrumenttype")
        mask &= df[exch_col].astype(str).str.upper().eq(exchange.upper())
        mask &= df[type_col].astype(str).str.upper().isin(["CE", "PE"])

    lot_sizes = sorted(pd.to_numeric(df.loc[mask, lot_col], errors="coerce").dropna().unique())
    if not lot_sizes:
        raise ValueError(f"No lot_size found for {underlying} options in {config.INSTRUMENTS_S3_URI}")
    if len(lot_sizes) > 1:
        print(
            f"[quiet_day_harvest] WARNING: multiple lot sizes found for {underlying} "
            f"({lot_sizes}) -- using {int(lot_sizes[0])}"
        )
    return int(lot_sizes[0])


def _spot_reference() -> float:
    if config.SPOT_REFERENCE:
        return float(config.SPOT_REFERENCE)

    session = boto3.Session(profile_name=config.AWS_PROFILE_NAME)
    s3 = session.client("s3")
    response = s3.get_object(Bucket=config.S3_BUCKET, Key=config.S3_INDEX_OHLCV)
    raw = response["Body"].read()
    df = pd.read_parquet(BytesIO(raw))

    df = df[df["SYMBOL"].astype(str).str.strip().str.upper() == config.INDEX_OHLCV_SYMBOL.upper()]
    if df.empty:
        raise ValueError(f"No '{config.INDEX_OHLCV_SYMBOL}' rows found in {config.S3_INDEX_OHLCV}")

    date_raw = df["DATE_YYMMDD"].astype(str).str.strip().str.zfill(6)
    dates = pd.to_datetime(date_raw, format="%y%m%d", errors="coerce")
    if dates.isna().any():
        dates = pd.to_datetime(date_raw, format="%Y%m%d", errors="coerce")
    df = df.assign(_dt=dates).sort_values("_dt")

    spot = float(df["CLOSE"].iloc[-1])
    print(
        f"[quiet_day_harvest] spot reference (last {config.INDEX_OHLCV_SYMBOL} close, "
        f"{config.S3_INDEX_OHLCV}): {spot}"
    )
    return spot


def _find_column(df: pd.DataFrame, *candidates: str) -> str:
    lookup = {c.lower(): c for c in df.columns}
    for candidate in candidates:
        if candidate.lower() in lookup:
            return lookup[candidate.lower()]
    raise ValueError(f"None of {candidates} found in columns: {list(df.columns)}")


def build_strike_map(
    underlying: str, expiry: str, strike_from: float, strike_to: float, exchange: str
) -> tuple[dict[tuple[float, str], str], list[tuple[str, str]]]:
    df = load_instruments()
    sym_col = _find_column(df, "tradingsymbol", "trading_symbol", "symbol")
    exch_col = _find_column(df, "exchange")
    type_col = _find_column(df, "instrument_type", "instrumenttype")
    strike_col = _find_column(df, "strike")
    expiry_col = _find_column(df, "expiry", "expiry_date")
    try:
        name_col = _find_column(df, "name", "underlying", "underlying_symbol")
    except ValueError:
        name_col = None

    low, high = sorted((float(strike_from), float(strike_to)))
    mask = df[exch_col].astype(str).str.upper().eq(exchange.upper())
    mask &= df[type_col].astype(str).str.upper().isin(["CE", "PE"])
    mask &= pd.to_numeric(df[strike_col], errors="coerce").between(low, high)
    mask &= (
        pd.to_datetime(df[expiry_col], errors="coerce")
        .dt.strftime("%Y-%m-%d")
        .eq(pd.to_datetime(expiry).strftime("%Y-%m-%d"))
    )
    if name_col:
        mask &= df[name_col].astype(str).str.upper().eq(underlying.upper())
    else:
        mask &= df[sym_col].astype(str).str.upper().str.startswith(underlying.upper())

    strike_map: dict[tuple[float, str], str] = {}
    subs: list[tuple[str, str]] = []
    for _, row in df.loc[mask].iterrows():
        strike = float(row[strike_col])
        opt_type = str(row[type_col]).strip().upper()
        symbol = str(row[sym_col]).strip().upper()
        strike_map[(strike, opt_type)] = symbol
        subs.append((symbol, opt_type))

    if not strike_map:
        raise ValueError(
            f"No {underlying} options found for expiry={expiry}, "
            f"strikes=[{low},{high}], exchange={exchange}"
        )
    return strike_map, subs


def _intrinsic_value(sig: dict, unit: str, S: float) -> float:
    """The unit's (one vertical spread's) intrinsic value at spot `S`."""
    u = _UNITS[unit]
    short_K, wing_K = sig[u["short"][3]], sig[u["wing"][3]]
    if u["side"] == "put":
        return float(max(short_K - S, 0) - max(wing_K - S, 0))
    return float(max(S - short_K, 0) - max(S - wing_K, 0))


# ======================================================================
# Per-user order placement + settlement (shared by entry class and manager)
# ======================================================================
def _roster_by_id(roster) -> dict:
    return {u.user_id: u for u in roster}


def _reconcile_roster(state: dict, roster) -> None:
    """Log roster changes seen since the position was opened. No action is
    taken beyond logging -- see MULTI_USER_TRADING.md."""
    by_id = _roster_by_id(roster)
    state_ids = set(state["users"])
    for u in roster:
        if u.is_active and u.user_id not in state_ids:
            print(
                f"[roster] LATE_ADD_SKIPPED: {u.user_id} is active but was not in the "
                "open position -- not entering mid-cycle."
            )
    for uid, us in state["users"].items():
        u = by_id.get(uid)
        holding = us["phase"] in (state_store.USER_ENTERED, state_store.USER_PENDING_SETTLE,
                                  state_store.USER_HELD, state_store.USER_MANUAL_REVIEW)
        if holding and (u is None or not u.is_active):
            print(
                f"[roster] SETTLING_INACTIVE: {uid} is no longer active but holds an open "
                "position -- it will still be managed and settled."
            )


def _seed_missing_active_users(state: dict, roster) -> None:
    """Pre-entry only: fold in accounts that became active after the state
    file was first created (signal not yet computed)."""
    dte = int(state["dte"])
    for u in roster:
        if u.is_active and u.user_id not in state["users"]:
            state["users"][u.user_id] = {
                "client_id": u.client_id,
                "lots": u.lots_for(dte),
                "lots_hold": u.hold_for(dte),
                "open": {},  # {unit: open lots}, set at entry
                "lot_size_at_entry": state["lot_size"],
                "phase": state_store.USER_PENDING_ENTRY,
                "entry_orders": {},
                "exit_orders": {},
                "pnl_pts": None,
                "pnl_rs": None,
                "last_error": "",
            }
            print(f"[roster] seeded newly-active account {u.user_id} before entry")


def _result_row(state: dict, uid: str, status: str, lots: Optional[int] = None,
                unit: Optional[str] = None, exit_px: Optional[dict] = None) -> dict:
    """`lots` overrides the account's entered lot count -- exit rows carry
    the lots closed by that exit (e.g. 7 at SETTLE_TIME, 3 the next day).
    An exit row is for one `unit`: it shows that spread's strikes and credit
    (the other side's strike / exit columns left blank) and its `exit_px`."""
    sig = state["signal"]
    us = state["users"][uid]
    row = dict(sig)
    if unit is not None:
        u = _UNITS[unit]
        side, other = ("put", "call") if u["side"] == "put" else ("call", "put")
        row[f"long_{side}_K"] = sig.get(u["wing"][3])
        row[f"short_{other}_K"] = row[f"long_{other}_K"] = ""
        row.update(dict.fromkeys(("p_sp_exit", "p_lp_exit", "p_sc_exit", "p_lc_exit"), ""))
        row["credit_pts"] = _unit_credit(sig, unit)
    row.update(exit_px or {})
    row.update(
        user_id=uid,
        client_id=us.get("client_id"),
        lots=us.get("lots") if lots is None else lots,
        lot_size=us.get("lot_size_at_entry") or state.get("lot_size"),
        status=status,
        traded=(sig.get("decision") == "trade" and us["phase"] != state_store.USER_SKIPPED),
        reason_skip=sig.get("reason_skip", "") or us.get("last_error", ""),
        pnl_pts=us.get("pnl_pts"),
        pnl_rs=us.get("pnl_rs"),
    )
    return row


def _place_leg_batch(router, *, td, phase, u, lots, lot_size, sig, ltp_key, legs) -> tuple[dict, list[dict], bool]:
    """Send one wave (`legs`) for one user. Returns (orders_by_role,
    checks_for_legs_actually_sent_live, had_send_error). `td` keys the
    intent_id (the position's entry date); fills are always looked up in
    today's execution log."""
    orders: dict = {}
    checks: list[dict] = []
    had_error = False
    fill_date = date.today().isoformat()
    for role, symkey, stype, side in legs:
        symbol = sig[symkey]
        # Newest existing execution-log row for this symbol, so an earlier
        # order's COMPLETE row can't confirm this one (see fill_check._latest).
        # Only meaningful for a fresh send: an ALREADY_SENT leg's own rows
        # may already be in the log, so it falls back to no baseline.
        baseline = fill_check.latest_ts(fill_date, u.client_id, symbol) if router.is_armed() else ""
        res = router.place(
            trading_date=td, phase=phase, user=u, leg_role=role,
            symbol=symbol, symbol_type=stype, side=side, lots=lots,
            lot_size=lot_size, ltp=sig.get(ltp_key[role]),
        )
        orders[role] = res
        if res == order_router.OrderResult.SEND_ERROR:
            had_error = True
        elif res in (order_router.OrderResult.SENT, order_router.OrderResult.ALREADY_SENT):
            # ALREADY_SENT means a prior (possibly crashed) run already placed
            # this leg -- it genuinely reached the execution system, so its
            # fill still needs verifying before the next wave fires. Only
            # PAPER (never armed at all) has nothing real to check.
            checks.append({
                "intent_id": state_store.intent_id(td, u.user_id, phase, role),
                "client_id": u.client_id, "symbol": symbol,
                "after_ts": baseline if res == order_router.OrderResult.SENT else "",
                "user_id": u.user_id, "leg_role": role, "side": side, "symbol_type": stype,
                "lots": lots,
            })
    return orders, checks, had_error


def _reverse_timed_out(router, *, td, phase, u, lot_size, timed_out: dict, note: str, state) -> None:
    """A wave that never confirmed COMPLETE: send an opposite-side, same-qty
    (each leg's own lots) reverse trade for every leg that was sent, flag
    the user MANUAL_REVIEW, and alert. Never sends the next wave for these
    users."""
    for uid, checks in timed_out.items():
        us = state["users"][uid]
        for c in checks:
            reverse_side = "SELL" if c["side"] == "BUY" else "BUY"
            router.place(
                trading_date=td, phase=phase, user=u[uid], leg_role=f"{c['leg_role']}_reverse",
                symbol=c["symbol"], symbol_type=c["symbol_type"], side=reverse_side,
                lots=c["lots"], lot_size=lot_size[uid], ltp=None,
            )
        us["phase"] = state_store.USER_MANUAL_REVIEW
        us["last_error"] = note
        state_store.save_state(state)
        print(f"[quiet_day_harvest] {uid}: {note}")

    if timed_out:
        flat = [c for checks in timed_out.values() for c in checks]
        failed = fill_check.check_intents(td, flat)
        fill_check.alert_failed(td, failed, note=note)


def _notify_entry(uid: str, us: dict, sig: dict) -> None:
    sameday = _open(us, "sameday_put")
    hold = _open(us, "hold_put")
    text = (
        f"\U0001F7E2 ENTERED {uid} ({us.get('client_id')}): "
        f"SP {sig.get('short_put_sym')} / SC {sig.get('short_call_sym')} x{us.get('lots')} lot(s)"
    )
    if sameday:
        text += (
            f" | same-day x{sameday}: LP {sig.get('long_put_sameday_sym')} / "
            f"LC {sig.get('long_call_sameday_sym')}, credit {sig.get('credit_sameday_pts', 0):.2f} pts"
        )
    if hold:
        text += (
            f" | hold x{hold}: LP {sig.get('long_put_sym')} / "
            f"LC {sig.get('long_call_sym')}, credit {sig.get('credit_pts', 0):.2f} pts"
        )
    fill_check.send_gchat(text)


def _notify_exit(uid: str, us: dict, status: str, lots: int) -> None:
    fill_check.send_gchat(
        f"\U0001F534 EXITED {uid} ({us.get('client_id')}): {status} "
        f"pnl={us.get('pnl_pts', 0):.2f}pts (Rs{us.get('pnl_rs', 0):,.0f}) x{lots} lot(s)"
    )


def _held_exit_failed_users(today_iso: str) -> set:
    """Accounts whose exit of any held position's overnight lots failed ->
    MANUAL_REVIEW since the previous trading day's SETTLE_TIME (on a TP/SL
    hit, or at SETTLE_TIME on their expiry day). A failed exit of a
    same-day position (EXIT_PARTIAL / EXIT) is deliberately not included."""
    prev = _prev_trading_day(date.fromisoformat(today_iso))
    since = f"{prev.isoformat()}T{config.SETTLE_TIME}"
    return {
        uid for pos in state_store.load_held() for uid, us in pos["users"].items()
        if us["phase"] == state_store.USER_MANUAL_REVIEW
        and us.get("failed_exit_phase") == state_store.EXIT_HOLD
        and us.get("exit_failed_at", "") >= since
    }


def place_entry_all_users(strategy, state: dict, roster, router) -> None:
    """Two-wave entry per account: buy the wings (long_put + long_call)
    first; only once *both* read status=COMPLETE in the execution system's
    own order_updates.csv does that account's short strikes get sold. An
    account whose wings don't confirm within config.FILL_CHECK_DELAY_SEC gets
    a Google Chat alert and a reverse trade to flatten the wings -- it never
    gets sold. Idempotent: a leg already SENT (this run or a prior one) is
    skipped by the ledger."""
    sig = state["signal"]
    td = state["trading_date"]
    dte = int(state["dte"])
    by_id = _roster_by_id(roster)
    held_exit_failed = _held_exit_failed_users(td)

    users_by_id: dict = {}
    lots_by_id: dict = {}
    wave1_pending: dict[str, list[dict]] = {}
    wave2_pending: dict[str, list[dict]] = {}

    def _fire_wave2(uid, _wave1_checks) -> None:
        us = state["users"][uid]
        u = users_by_id[uid]
        lots = lots_by_id[uid]
        orders, checks, had_error = _place_leg_batch(
            router, td=td, phase=state_store.ENTRY, u=u, lots=lots,
            lot_size=state["lot_size"], sig=sig, ltp_key=_ENTRY_LTP_KEY,
            legs=_ENTRY_WAVE2,
        )
        us["entry_orders"].update(orders)
        if strategy is not None:
            for role, symkey, stype, side in _ENTRY_WAVE2:
                strategy.send_order(
                    sig[symkey], qty=(lots if side == "BUY" else -lots),
                    symbol_type=stype, tag="quiet_day_harvest_entry", client_id=u.client_id,
                )
        if had_error:
            us["phase"] = state_store.USER_MANUAL_REVIEW
            us["last_error"] = "entry sell-leg send error -- see orders_ledger.csv"
            print(f"[quiet_day_harvest] {uid}: sell-leg send failed -> MANUAL_REVIEW")
        elif checks:
            wave2_pending[uid] = checks
            print(f"[quiet_day_harvest] {uid}: wings confirmed, shorts sold x{lots} lot(s) -- watching fill")
        else:
            us["phase"] = state_store.USER_ENTERED
            print(f"[quiet_day_harvest] {uid}: iron condor sold x{lots} lot(s)")
            _notify_entry(uid, us, sig)
        state_store.save_state(state)

    def _mark_entered(uid, _wave2_checks) -> None:
        us = state["users"][uid]
        us["phase"] = state_store.USER_ENTERED
        state_store.save_state(state)
        print(f"[quiet_day_harvest] {uid}: short legs confirmed {fill_check.OK_STATUS}")
        _notify_entry(uid, us, sig)

    for uid, us in state["users"].items():
        if us["phase"] != state_store.USER_PENDING_ENTRY:
            continue
        u = by_id.get(uid)
        if u is None or not u.is_active:
            # Went inactive before we entered -- just skip it.
            us["phase"] = state_store.USER_SKIPPED
            us["last_error"] = "inactive_at_entry"
            state_store.save_state(state)
            write_result_row(_result_row(state, uid, "skipped"))
            continue
        if uid in held_exit_failed and not u.trade_if_held_exit_failed:
            # Last night's held lots may still be open -- don't stack a new
            # condor on top (users.csv trade_if_held_exit_failed=false).
            us["phase"] = state_store.USER_SKIPPED
            us["last_error"] = "held_exit_failed"
            state_store.save_state(state)
            write_result_row(_result_row(state, uid, "skipped"))
            msg = (
                f"⚠️ Quiet-Day Harvest: {uid} ({u.client_id}) skipped today's entry -- "
                "yesterday's held lots not confirmed closed (MANUAL_REVIEW)."
            )
            print(f"[quiet_day_harvest] {msg}")
            fill_check.send_gchat(msg)
            continue
        lots = u.lots_for(dte)
        if lots == 0:
            # users.csv dteN_lots = 0: this account sits today's DTE out.
            us["phase"] = state_store.USER_SKIPPED
            us["last_error"] = f"no_lots_for_dte{dte}"
            state_store.save_state(state)
            write_result_row(_result_row(state, uid, "skipped"))
            print(f"[quiet_day_harvest] {uid}: dte{dte}_lots = 0 -- not trading today")
            continue

        # At least one lot always exits the same day (hold capped at lots - 1).
        hold = max(0, min(u.hold_for(dte), lots - 1))
        group_lots = {"hold": hold, "sameday": lots - hold}
        users_by_id[uid] = u
        lots_by_id[uid] = lots
        us["lots"] = lots
        us["lots_hold"] = hold
        us["open"] = {unit: group_lots[_UNITS[unit]["group"]] for unit in _UNITS}
        us["lot_size_at_entry"] = state["lot_size"]

        checks, had_error = [], False
        for group, n in group_lots.items():
            if n == 0:
                continue
            orders, group_checks, group_error = _place_leg_batch(
                router, td=td, phase=state_store.ENTRY, u=u, lots=n,
                lot_size=state["lot_size"], sig=sig, ltp_key=_ENTRY_LTP_KEY,
                legs=_ENTRY_WAVE1[group],
            )
            us["entry_orders"].update(orders)
            checks += group_checks
            had_error = had_error or group_error
            if strategy is not None:
                for role, symkey, stype, side in _ENTRY_WAVE1[group]:
                    strategy.send_order(
                        sig[symkey], qty=(n if side == "BUY" else -n),
                        symbol_type=stype, tag="quiet_day_harvest_entry", client_id=u.client_id,
                    )
        if had_error:
            us["phase"] = state_store.USER_MANUAL_REVIEW
            us["last_error"] = "entry buy-leg (wings) send error -- see orders_ledger.csv"
            state_store.save_state(state)
            print(f"[quiet_day_harvest] {uid}: wing send failed -> MANUAL_REVIEW")
            continue
        state_store.save_state(state)

        if checks:
            wave1_pending[uid] = checks
        else:
            _fire_wave2(uid, [])  # nothing live to watch (paper/already-sent) -- proceed now

    timed_out = fill_check.poll_until_complete(td, wave1_pending, _fire_wave2)
    _reverse_timed_out(
        router, td=td, phase=state_store.ENTRY, u=users_by_id,
        lot_size={uid: state["lot_size"] for uid in users_by_id}, timed_out=timed_out,
        note="entry wings not confirmed COMPLETE -- reversed", state=state,
    )

    wave2_timed_out = fill_check.poll_until_complete(td, wave2_pending, _mark_entered)
    for uid in wave2_timed_out:
        us = state["users"][uid]
        us["phase"] = state_store.USER_MANUAL_REVIEW
        us["last_error"] = "entry short legs not confirmed COMPLETE"
        state_store.save_state(state)
    if wave2_timed_out:
        flat = [c for checks in wave2_timed_out.values() for c in checks]
        failed = fill_check.check_intents(td, flat)
        fill_check.alert_failed(td, failed, note="entry short legs not confirmed complete")


# ======================================================================
# Exits (shared by today's position and last night's held lots)
# ======================================================================
def _open(us: dict, unit: str) -> int:
    """Open lots of one unit. State files from before the per-side units
    have no "open": every open lot (open_lots, or all entered lots before
    the overnight hold) is a hold-group lot, both sides open."""
    if "open" in us:
        return int(us["open"].get(unit, 0))
    if unit in _SAMEDAY_UNITS:
        return 0
    return int(us["open_lots"] if "open_lots" in us else us.get("lots") or 0)


def _set_open(us: dict, unit: str, lots: int) -> None:
    if "open" not in us:
        us["open"] = {u: _open(us, u) for u in _UNITS}
    us["open"][unit] = lots


def _open_lots(us: dict) -> int:
    """Lots with at least one side still open."""
    return sum(max(_open(us, f"{g}_{side}") for side in _SIDES) for g in _GROUPS)


def _in_flight(us: dict) -> dict:
    """{unit: in-flight exit}. An exit persisted before the per-side units
    closed the whole (hold) condor at once -- resumed as its two hold units
    (same leg_roles, so idempotent via the ledger), its P&L on the put row."""
    exits = us.get("exiting") or {}
    if "phase" in exits:
        return {
            "hold_put": {**exits, "px": {}},
            "hold_call": {**exits, "pnl_pts": 0.0, "px": {}},
        }
    return exits


def _user_phase(us: dict) -> str:
    if us.get("exiting"):
        return state_store.USER_PENDING_SETTLE
    if any(_open(us, u) for u in _SAMEDAY_UNITS):
        return state_store.USER_ENTERED
    if any(_open(us, u) for u in _HOLD_UNITS):
        return state_store.USER_HELD
    return state_store.USER_SETTLED


def _price_exit(strategy, pos: dict, status: str, unit: str) -> dict:
    """The prices of `unit`'s exit about to be sent: live leg LTPs (buyback
    + exit costs), or the spread's intrinsic value off the future's LTP if
    either leg quote is missing."""
    sig = pos["signal"]
    u = _UNITS[unit]
    lot_size = int(pos["lot_size"])
    S = strategy.get_ltp(strategy.index_symbol) or sig["spot_at_entry"]
    p_short, p_wing = strategy.get_ltp(sig[u["short"][1]]), strategy.get_ltp(sig[u["wing"][1]])
    if p_short is not None and p_wing is not None:
        V = p_short - p_wing
        exit_cost_pts = costs.spread_exit_cost(p_short, p_wing, lot_size)
    else:
        print(f"[quiet_day_harvest] missing leg quote(s) at exit -- pricing {status} ({unit}) at intrinsic value")
        V = _intrinsic_value(sig, unit, S)
        exit_cost_pts = 0.0
        p_short = p_wing = None
    cost_pts = costs.spread_cost(sig[u["short"][2]], sig[u["wing"][2]], lot_size) + exit_cost_pts
    return {
        u["exit_px"][0]: p_short, u["exit_px"][1]: p_wing,
        "spot_at_settle": S, "settle_val_pts": V, "cost_pts": cost_pts,
        "pnl_pts": _unit_credit(sig, unit) - V - cost_pts, "status": status,
    }


class _ExitBatch:
    """Exit legs sent for a group of accounts, awaiting status=COMPLETE in the
    execution system's order_updates.csv. poll() never blocks, so a batch
    is driven from the strategy's timer loop and the rest of the process
    (e.g. the next morning's opening-range capture) keeps running."""

    def __init__(self, pending: dict, on_done, on_timeout):
        self.pending = pending
        self.on_done = on_done
        self.on_timeout = on_timeout
        self.deadline = time.monotonic() + config.FILL_CHECK_DELAY_SEC

    def poll(self) -> bool:
        """One check; True once every account confirmed or the deadline passed."""
        fill_check.poll_once(date.today().isoformat(), self.pending, self.on_done)
        if not self.pending:
            return True
        if time.monotonic() < self.deadline:
            return False
        self.on_timeout(self.pending)
        return True


def start_exit(strategy, pos: dict, router, save, *, phase: str, unit: str, lots_by_uid: dict,
               priced: Optional[dict] = None) -> _ExitBatch:
    """Send both of `unit`'s exit legs in one batch (no wave-gating),
    closing lots_by_uid[uid] of that unit's lots for each listed account of
    `pos`, at the `priced` exit (_price_exit()). `save` persists `pos`
    (state_store.save_state or save_held).

    An account is done -- the unit's open lots reduced, phase per
    _user_phase(), one result row for exactly the lots closed -- as soon as
    both legs confirm COMPLETE (see _ExitBatch). One whose send fails, or
    whose legs don't confirm within config.FILL_CHECK_DELAY_SEC, goes
    MANUAL_REVIEW (Google Chat alert on a timeout) -- no reverse trade on
    exit. Each account's in-flight exit is persisted under
    us["exiting"][unit] first, so a crash mid-exit is resumed by the next
    run (see _Book.busy(), which passes no `priced` -- the persisted one is
    kept), idempotently via the ledger."""
    sig = pos["signal"]
    td = pos["trading_date"]
    fill_date = date.today().isoformat()
    pending: dict[str, list[dict]] = {}

    def _done(uid, _checks) -> None:
        us = pos["users"][uid]
        exits = _in_flight(us)
        ex = exits.pop(unit)
        us["exiting"] = exits
        lots = int(ex["lots"])
        lot_size = int(us.get("lot_size_at_entry") or pos["lot_size"])
        _set_open(us, unit, max(_open(us, unit) - lots, 0))
        us["pnl_pts"] = ex["pnl_pts"]
        us["pnl_rs"] = ex["pnl_pts"] * lot_size * lots
        if us["phase"] != state_store.USER_MANUAL_REVIEW:  # another unit's exit failed -- stays flagged
            us["phase"] = _user_phase(us)
        save(pos)
        write_result_row(_result_row(pos, uid, ex["status"], lots=lots, unit=unit, exit_px=ex["px"]))
        print(
            f"[quiet_day_harvest] {uid}: {ex['status']} ({unit}) pnl={us['pnl_pts']:.2f}pts "
            f"(Rs{us['pnl_rs']:,.0f}) x{lots} lot(s), still open {us['open']}"
        )
        _notify_exit(uid, us, f"{ex['status']} ({unit})", lots)

    def _manual_review(uid, note: str) -> None:
        us = pos["users"][uid]
        exits = _in_flight(us)
        ex = exits.pop(unit, {})
        us["exiting"] = exits
        lots = int(ex.get("lots") or 0)
        us["phase"] = state_store.USER_MANUAL_REVIEW
        us["last_error"] = note
        us["failed_exit_phase"] = phase  # EXIT_HOLD gates the next entry, see _held_exit_failed_users()
        us["exit_failed_at"] = datetime.now().isoformat(timespec="seconds")
        save(pos)
        write_result_row(_result_row(pos, uid, "manual_review", lots=lots, unit=unit, exit_px=ex.get("px")))
        print(f"[quiet_day_harvest] {uid}: {note} ({unit}) -> MANUAL_REVIEW")

    def _timed_out(remaining) -> None:
        for uid in remaining:
            _manual_review(uid, f"{phase} legs not confirmed COMPLETE")
        flat = [c for checks in remaining.values() for c in checks]
        failed = fill_check.check_intents(fill_date, flat)
        fill_check.alert_failed(fill_date, failed, note=f"{phase} ({unit}) legs not confirmed complete")

    for uid, lots in lots_by_uid.items():
        us = pos["users"][uid]
        lots = int(lots)
        lot_size = int(us.get("lot_size_at_entry") or pos["lot_size"])
        exits = _in_flight(us)
        if priced is not None and (exits.get(unit) or {}).get("phase") != phase:
            exits[unit] = {
                "phase": phase, "lots": lots, "status": priced["status"], "pnl_pts": priced["pnl_pts"],
                "px": priced,
            }
        us["exiting"] = exits
        us["phase"] = state_store.USER_PENDING_SETTLE
        save(pos)

        u = users.User(user_id=uid, client_id=us["client_id"], status="active")
        orders, checks, had_error = _place_leg_batch(
            router, td=td, phase=phase, u=u, lots=lots, lot_size=lot_size,
            sig={**sig, **exits[unit]["px"]}, ltp_key=_EXIT_LTP_KEY, legs=_exit_legs(unit),
        )
        us["exit_orders"].setdefault(phase, {}).update(orders)
        if strategy is not None:
            for role, symkey, stype, side in _exit_legs(unit):
                strategy.send_order(
                    sig[symkey], qty=(lots if side == "BUY" else -lots),
                    symbol_type=stype, tag="quiet_day_harvest_exit", client_id=us["client_id"],
                )
        if had_error:
            _manual_review(uid, f"{phase} send error -- see orders_ledger.csv")
            continue
        save(pos)

        if checks:
            pending[uid] = checks
        else:
            _done(uid, [])  # nothing live to watch (paper) -- done now

    return _ExitBatch(pending, _done, _timed_out)


class _Book:
    """Exit management for one open condor inside the running strategy.
    `pos` is a run-state dict -- today's harvest_state.json, or last night's
    harvest_held.json -- and `save` persists it. Tracks the exit batches
    still awaiting fills and the TP/SL check cadence."""

    def __init__(self, strategy, pos: dict, router, save):
        self.strategy = strategy
        self.pos = pos
        self.router = router
        self.save = save
        self.batches: list[_ExitBatch] = []
        self._resumed = False
        self._interval = timedelta(seconds=getattr(config, "TP_CHECK_INTERVAL_SEC", 300))
        self._next_check = datetime.now()  # check on the first eligible tick
        self._hits: dict[str, str] = {}  # {unit: "tp"/"sl"} not yet exited

    def leg_subs(self) -> list[tuple[str, str]]:
        sig = self.pos["signal"]
        return list(dict.fromkeys(
            (sig[u[leg][1]], u["stype"]) for u in _UNITS.values() for leg in ("short", "wing")
            if sig.get(u[leg][1])  # held positions from before the sameday wings have none
        ))

    def open_lots(self, *phases: str, unit: Optional[str] = None) -> dict:
        """{uid: open lots} for accounts in any of `phases` still holding lots
        (only `unit`'s lots, if given)."""
        count = _open_lots if unit is None else (lambda us: _open(us, unit))
        return {
            uid: count(us) for uid, us in self.pos["users"].items()
            if us["phase"] in phases and count(us) > 0
        }

    def busy(self) -> bool:
        """Advance in-flight exits (first resuming any a crash interrupted);
        True while any is still awaiting fills."""
        if not self._resumed:
            self._resumed = True
            by_exit: dict[tuple[str, str], dict] = {}
            for uid, us in self.pos["users"].items():
                for unit, ex in _in_flight(us).items():
                    by_exit.setdefault((ex["phase"], unit), {})[uid] = int(ex["lots"])
            for (phase, unit), lots_by_uid in by_exit.items():
                print(f"[quiet_day_harvest] resuming in-flight {phase} ({unit}) for {sorted(lots_by_uid)}")
                self.batches.append(start_exit(
                    self.strategy, self.pos, self.router, self.save,
                    phase=phase, unit=unit, lots_by_uid=lots_by_uid,
                ))
        self.batches = [b for b in self.batches if not b.poll()]
        return bool(self.batches)

    def tp_sl_hit(self, now: datetime, units) -> Optional[tuple[str, str]]:
        """(unit, "tp" / "sl") once a unit's live buyback crosses either of
        its own levels (SL only if config.STOPLOSS_ENABLED), each of `units`
        checked at most every TP_CHECK_INTERVAL_SEC; None otherwise (or on a
        missing quote -- hold and retry next interval). Hits are returned one
        unit per call, so two units never exit (the same short strike) at
        once; the others come back on the next calls."""
        if now >= self._next_check:
            self._next_check = now + self._interval
            for unit in units:
                hit = self._check_unit(unit)
                if hit:
                    self._hits[unit] = hit
        for unit in units:
            if unit in self._hits:
                return unit, self._hits.pop(unit)
        return None

    def _check_unit(self, unit: str) -> Optional[str]:
        sig = self.pos["signal"]
        u = _UNITS[unit]
        credit = _unit_credit(sig, unit)
        p_short, p_wing = self.strategy.get_ltp(sig[u["short"][1]]), self.strategy.get_ltp(sig[u["wing"][1]])
        if p_short is None or p_wing is None:
            print(f"[quiet_day_harvest] missing {unit} leg quote(s) at TP/SL check -- holding, retry later")
            return None
        buyback = p_short - p_wing
        tp_level = _tp_fraction(unit) * credit
        sl_on = getattr(config, "STOPLOSS_ENABLED", True)
        sl_level = (1 + config.STOPLOSS_PCT) * credit
        hit = "tp" if buyback <= tp_level else "sl" if sl_on and buyback >= sl_level else None
        sl_text = f"SL >= {sl_level:.2f}" if sl_on else "SL off"
        print(
            f"[quiet_day_harvest] {self.pos['trading_date']} {unit}: buyback={buyback:.2f} "
            f"(TP <= {tp_level:.2f}, {sl_text}) -> {hit or 'holding'}"
        )
        return hit

    def exit(self, *, phase: str, status: str, unit: str, lots_by_uid: dict) -> None:
        if not lots_by_uid:
            return
        priced = _price_exit(self.strategy, self.pos, status, unit)
        print(f"[quiet_day_harvest] {status}: sending {phase} ({unit}) for {lots_by_uid} (lots)")
        self.batches.append(start_exit(
            self.strategy, self.pos, self.router, self.save,
            phase=phase, unit=unit, lots_by_uid=lots_by_uid, priced=priced,
        ))


# ======================================================================
# The day's strategy process
# ======================================================================
class QuietDayHarvestLive(SampleStrategy):
    """One trading day's process. `state` is today's run -- entry, then
    TP/SL and SETTLE_TIME management -- or None when today needs no run of
    its own (already done / standing aside). `held` is every position in
    harvest_held.json; each one still open is managed (TP/SL, then exit at
    SETTLE_TIME on its expiry day) in the same timer loop."""

    def __init__(self, state: Optional[dict], roster, router: order_router.OrderRouter,
                 *, held: Optional[list[dict]] = None):
        super().__init__(config)
        self.state = state
        self.roster = roster
        self.router = router
        self.expiry = state["expiry"] if state else None
        self.dte = int(state["dte"]) if state else 0
        self.strike_map: dict[tuple[float, str], str] = {}
        self.index_symbol: Optional[str] = state["signal"].get("index_symbol") if state else None
        self.opening_high: Optional[float] = None
        self.opening_low: Optional[float] = None
        self.done = False

        self.book: Optional[_Book] = None
        if state and state["run_phase"] in (state_store.PENDING_SETTLE, state_store.HELD):
            self.book = _Book(self, state, router, state_store.save_state)
        held = held or []
        save_held = lambda _pos: state_store.save_held(held)  # noqa: E731
        self.held_books = [
            _Book(self, pos, router, save_held) for pos in held
            if pos["run_phase"] != state_store.SETTLED
        ]

        self._opening_start = datetime.strptime(config.OPENING_START, "%H:%M:%S").time()
        self._opening_end = datetime.strptime(config.OPENING_END, "%H:%M:%S").time()
        self._entry_time = datetime.strptime(config.ENTRY_TIME, "%H:%M:%S").time()
        self._settle_time = datetime.strptime(config.SETTLE_TIME, "%H:%M:%S").time()

    def _subscribe_all(self, option_subs) -> None:
        subs = [(self.index_symbol, "FUT")] + list(option_subs)
        for book in self._books():
            subs += book.leg_subs()
        self.subscribe(list(dict.fromkeys(subs)))

    def set_universe(self, strike_map, option_subs, index_symbol: str) -> None:
        """Entry day: the future, today's strike band, and any held legs."""
        self.strike_map = strike_map
        self.index_symbol = index_symbol
        self.state["signal"]["index_symbol"] = index_symbol
        self._subscribe_all(option_subs)

    def set_manage_universe(self, index_symbol: str) -> None:
        """No entry left today: just the future and the open condors' legs."""
        self.index_symbol = index_symbol
        self._subscribe_all([])

    # ------------------------------------------------------------------
    def on_tick(self, symbol: str, data: dict) -> None:
        if self.state is None or symbol != self.index_symbol:
            return
        ltp = data.get("ltp")
        if ltp is None:
            return
        now = datetime.now().time()
        if self._opening_start <= now <= self._opening_end:
            ltp = float(ltp)
            hi = ltp if self.opening_high is None else max(self.opening_high, ltp)
            lo = ltp if self.opening_low is None else min(self.opening_low, ltp)
            if hi != self.opening_high or lo != self.opening_low:
                self.opening_high, self.opening_low = hi, lo
                # Checkpoint the range so a crash + relaunch inside/after the
                # opening window does not lose it (local only -- no S3 churn).
                self.state["signal"]["opening_high"] = hi
                self.state["signal"]["opening_low"] = lo
                state_store.save_state(self.state, sync=False)

    def on_timer(self) -> None:
        if self.done:
            return
        now = datetime.now()
        for book in self._books():
            book.busy()  # advance in-flight exits
        # One exit batch at a time: fills are matched by client_id + symbol
        # (fill_check._latest), so two condors closing the same strike at
        # once could both be confirmed by one fill.
        for book in self.held_books:
            if self._exiting():
                break
            self._manage_held(book, now)

        if self.state is not None:
            phase = self.state["run_phase"]
            if phase == state_store.PENDING_ENTRY and now.time() >= self._entry_time:
                if self._exiting():
                    # Entry blocks the loop while it waits on fills; let the
                    # held lots' exit confirm first.
                    print("[quiet_day_harvest] held-lot exit still confirming -- entry waits")
                else:
                    self._try_entry()
            elif self._exiting():
                pass
            elif phase == state_store.PENDING_SETTLE:
                self._manage_day(now)
            elif phase == state_store.HELD:
                self._manage_held(self.book, now)

        if self._finished():
            self.done = True
            self.stop()

    def _books(self) -> list[_Book]:
        return self.held_books + ([self.book] if self.book is not None else [])

    def _exiting(self) -> bool:
        return any(book.batches for book in self._books())

    def _finished(self) -> bool:
        today_done = self.state is None or self.state["run_phase"] in (
            state_store.SETTLED, state_store.SKIPPED
        )
        held_done = all(book.pos["run_phase"] == state_store.SETTLED for book in self.held_books)
        return today_done and held_done

    # ------------------------------------------------------------------
    def _manage_day(self, now: datetime) -> None:
        """Today's position until SETTLE_TIME: a unit's TP / SL exits every
        lot of that unit; at SETTLE_TIME the sameday units still open
        (dteN_lots - dteN_hold, every lot on DTE 0) exit and the hold lots
        become HELD."""
        book = self.book
        entered = book.open_lots(state_store.USER_ENTERED)
        if not entered:
            self._flag_entry_failures()
            held = book.open_lots(state_store.USER_HELD)
            self.state["run_phase"] = state_store.HELD if held else state_store.SETTLED
            state_store.save_state(self.state)
            print(
                f"[quiet_day_harvest] today's position -> {self.state['run_phase']}"
                + (f", holding overnight {held} (lots)" if held else "")
            )
            return

        # Hold units of accounts whose sameday units already closed (HELD)
        # still take today's TP / SL.
        open_by_unit = {unit: book.open_lots(state_store.USER_ENTERED, unit=unit) for unit in _SAMEDAY_UNITS}
        open_by_unit.update({
            unit: book.open_lots(state_store.USER_ENTERED, state_store.USER_HELD, unit=unit)
            for unit in _HOLD_UNITS
        })
        hit = book.tp_sl_hit(now, [unit for unit, lots in open_by_unit.items() if lots])
        if hit:
            unit, kind = hit
            self._flag_entry_failures()
            book.exit(phase=state_store.EXIT, status=f"closed_{kind}", unit=unit,
                      lots_by_uid=open_by_unit[unit])
            return

        if now.time() >= self._settle_time:
            self._flag_entry_failures()
            holding = {uid for unit in _HOLD_UNITS for uid in open_by_unit[unit]}
            for unit in _SAMEDAY_UNITS:
                book.exit(
                    phase=state_store.EXIT, status="closed_settle", unit=unit,
                    lots_by_uid={uid: n for uid, n in open_by_unit[unit].items() if uid not in holding},
                )
                book.exit(
                    phase=state_store.EXIT_PARTIAL, status="closed_settle_partial", unit=unit,
                    lots_by_uid={uid: n for uid, n in open_by_unit[unit].items() if uid in holding},
                )

    def _manage_held(self, book: _Book, now: datetime) -> None:
        """Held lots: a hold unit's TP / SL exits it any time the market is
        open; on the position's expiry day (DTE 0) whatever is still open
        exits at SETTLE_TIME, alongside that day's own position."""
        pos = book.pos
        # ENTERED too: a legacy multi-day carry-forward is exited like held lots.
        held = {
            unit: book.open_lots(state_store.USER_HELD, state_store.USER_ENTERED, unit=unit)
            for unit in _HOLD_UNITS
        }
        if not any(held.values()):
            if pos["run_phase"] != state_store.SETTLED:
                pos["run_phase"] = state_store.SETTLED
                book.save(pos)
                print(f"[quiet_day_harvest] {pos['trading_date']} held lots all closed")
            return

        next_day = date.today().isoformat() > pos["trading_date"]
        if next_day and now.time() < self._opening_start:
            return  # market not open yet -- quotes are last night's

        expiry_day = date.today().isoformat() >= pos["expiry"]
        hit = book.tp_sl_hit(now, [unit for unit, lots in held.items() if lots])
        if hit:
            unit, kind = hit
            book.exit(phase=state_store.EXIT_HOLD, status=f"closed_{kind}_held", unit=unit, lots_by_uid=held[unit])
        elif expiry_day and now.time() >= self._settle_time:
            for unit, lots_by_uid in held.items():
                book.exit(phase=state_store.EXIT_HOLD, status="closed_dte0", unit=unit, lots_by_uid=lots_by_uid)

    def _flag_entry_failures(self) -> None:
        """Once, at the day's first exit decision: a result row for every
        account whose entry never completed (MANUAL_REVIEW) -- we don't know
        what it holds, so it gets no auto-exit; a human squares it off."""
        if self.state.get("entry_failures_flagged"):
            return
        self.state["entry_failures_flagged"] = True
        for uid, us in self.state["users"].items():
            if us["phase"] == state_store.USER_MANUAL_REVIEW:
                print(f"[quiet_day_harvest] {uid}: MANUAL_REVIEW -- skipping auto-exit, flagging row")
                write_result_row(_result_row(self.state, uid, "manual_review"))
        state_store.save_state(self.state)

    # ------------------------------------------------------------------
    def _leg_symbol(self, strike: float, opt_type: str) -> Optional[str]:
        return self.strike_map.get((strike, opt_type))

    def _try_entry(self) -> None:
        sig = self.state["signal"]

        if not sig.get("decision"):
            if not self._compute_signal():
                return  # not enough data yet -- retry next tick

        if sig.get("decision") == "skip":
            self._finish_skip()
            return

        # decision == "trade": place (or resume placing) per-user orders,
        # then manage the position (TP / SL / SETTLE_TIME) in this same run.
        place_entry_all_users(self, self.state, self.roster, self.router)
        self.state["run_phase"] = state_store.PENDING_SETTLE
        state_store.save_state(self.state)
        self.book = _Book(self, self.state, self.router, state_store.save_state)

    def _compute_signal(self) -> bool:
        """Fill state['signal'] once. Returns False while still waiting for
        ticks; True once a trade/skip decision has been recorded."""
        sig = self.state["signal"]
        # Recover a range captured before a crash/relaunch.
        if self.opening_high is None and sig.get("opening_high") is not None:
            self.opening_high = float(sig["opening_high"])
            self.opening_low = float(sig["opening_low"])
        spot = self.get_ltp(self.index_symbol)
        if spot is None or self.opening_high is None or self.opening_low is None:
            print(
                f"[quiet_day_harvest] waiting for entry data: spot_ltp={spot} "
                f"(symbol={self.index_symbol}) opening_high={self.opening_high} "
                f"opening_low={self.opening_low}"
            )
            return False

        opening_range = self.opening_high - self.opening_low
        atm = _round_strike(spot)
        atm_call_sym = self._leg_symbol(atm, "CE")
        atm_put_sym = self._leg_symbol(atm, "PE")
        atm_call_ltp = self.get_ltp(atm_call_sym) if atm_call_sym else None
        atm_put_ltp = self.get_ltp(atm_put_sym) if atm_put_sym else None
        if atm_call_ltp is None or atm_put_ltp is None:
            print(f"[quiet_day_harvest] waiting for ATM({atm}) CE/PE quotes...")
            return False

        atm_straddle = atm_call_ltp + atm_put_ltp
        dte_eff = max(self.dte, 0.3)
        gr_n = (opening_range * dte_eff ** 0.5) / atm_straddle if atm_straddle > 0 else 999.0

        sig.update(
            date=date.today().isoformat(),
            expiry=self.expiry,
            dte=self.dte,
            index_symbol=self.index_symbol,
            spot_at_entry=spot,
            atm_strike=atm,
            opening_range=opening_range,
            atm_straddle=atm_straddle,
            dte_eff=dte_eff,
            gr_n=gr_n,
        )
        print(
            f"[quiet_day_harvest] spot={spot} opening_range={opening_range:.2f} "
            f"atm_straddle={atm_straddle:.2f} gr_n={gr_n:.3f}"
        )
        # Posted once a day: every path below records a decision, so a
        # relaunch never recomputes gr_n.
        gate = "TRADE" if gr_n <= config.GR_THRESHOLD else "STAND ASIDE"
        fill_check.send_gchat(
            f"\U0001F4CA GR {date.today():%Y-%m-%d} DTE {self.dte}: gr_n={gr_n:.3f} "
            f"(threshold {config.GR_THRESHOLD}) -> {gate} | spot={spot} "
            f"opening_range={opening_range:.2f} atm_straddle={atm_straddle:.2f}"
        )

        if gr_n > config.GR_THRESHOLD:
            return self._mark_skip(f"long_gamma_gr_n={gr_n:.3f}")

        sp_K = _round_strike(atm * (1 - config.SHORT_OFFSET))
        sc_K = _round_strike(atm * (1 + config.SHORT_OFFSET))
        lp_K = sp_K - config.WING_OFFSET  # wings: fixed points beyond the shorts
        lc_K = sc_K + config.WING_OFFSET
        lps_K = sp_K - config.WING_OFFSET_SAMEDAY  # sameday lots' wider wings
        lcs_K = sc_K + config.WING_OFFSET_SAMEDAY

        sp_sym, lp_sym = self._leg_symbol(sp_K, "PE"), self._leg_symbol(lp_K, "PE")
        sc_sym, lc_sym = self._leg_symbol(sc_K, "CE"), self._leg_symbol(lc_K, "CE")
        lps_sym, lcs_sym = self._leg_symbol(lps_K, "PE"), self._leg_symbol(lcs_K, "CE")
        if not all([sp_sym, lp_sym, sc_sym, lc_sym, lps_sym, lcs_sym]):
            return self._mark_skip("missing_leg_symbol")

        p_sp, p_lp = self.get_ltp(sp_sym), self.get_ltp(lp_sym)
        p_sc, p_lc = self.get_ltp(sc_sym), self.get_ltp(lc_sym)
        p_lps, p_lcs = self.get_ltp(lps_sym), self.get_ltp(lcs_sym)
        if any(p is None for p in (p_sp, p_lp, p_sc, p_lc, p_lps, p_lcs)):
            return self._mark_skip("missing_leg_premium_at_entry")

        credit = (p_sp - p_lp) + (p_sc - p_lc)
        credit_sameday = (p_sp - p_lps) + (p_sc - p_lcs)
        if credit <= 0 or credit_sameday <= 0:
            return self._mark_skip(f"non_positive_credit={credit:.2f}/sameday={credit_sameday:.2f}")
        if p_sp < config.MIN_SHORT_PREMIUM or p_sc < config.MIN_SHORT_PREMIUM:
            return self._mark_skip(f"short_leg_premium_too_low(sp={p_sp},sc={p_sc})")

        lot_size = int(self.state["lot_size"])
        entry_cost_pts = costs.iron_condor_cost(p_sp, p_lp, p_sc, p_lc, lot_size)
        entry_cost_sameday_pts = costs.iron_condor_cost(p_sp, p_lps, p_sc, p_lcs, lot_size)
        sig.update(
            decision="trade",
            short_put_K=sp_K, long_put_K=lp_K, short_call_K=sc_K, long_call_K=lc_K,
            short_put_sym=sp_sym, long_put_sym=lp_sym, short_call_sym=sc_sym, long_call_sym=lc_sym,
            p_sp=p_sp, p_lp=p_lp, p_sc=p_sc, p_lc=p_lc,
            credit_pts=credit, entry_cost_pts=entry_cost_pts, lot_size=lot_size,
            long_put_sameday_K=lps_K, long_call_sameday_K=lcs_K,
            long_put_sameday_sym=lps_sym, long_call_sameday_sym=lcs_sym,
            p_lp_sameday=p_lps, p_lc_sameday=p_lcs,
            credit_sameday_pts=credit_sameday, entry_cost_sameday_pts=entry_cost_sameday_pts,
        )
        state_store.save_state(self.state)
        print(
            f"[quiet_day_harvest] SIGNAL: sell condor SP={sp_K}({p_sp}) SC={sc_K}({p_sc}) | "
            f"hold wings LP={lp_K}({p_lp}) LC={lc_K}({p_lc}) credit={credit:.2f}pts | "
            f"sameday wings LP={lps_K}({p_lps}) LC={lcs_K}({p_lcs}) credit={credit_sameday:.2f}pts"
        )
        return True

    def _mark_skip(self, reason: str) -> bool:
        sig = self.state["signal"]
        sig["decision"] = "skip"
        sig["reason_skip"] = reason
        state_store.save_state(self.state)
        print(f"[quiet_day_harvest] STAND ASIDE: {reason}")
        return True

    def _finish_skip(self) -> None:
        for uid, us in self.state["users"].items():
            us["phase"] = state_store.USER_SKIPPED
        self.state["run_phase"] = state_store.SKIPPED
        state_store.save_state(self.state)
        for uid in self.state["users"]:
            write_result_row(_result_row(self.state, uid, "skipped"))


# ======================================================================
# Entry point
# ======================================================================
def _make_router() -> order_router.OrderRouter:
    r = order_router.OrderRouter(
        config.HOST, config.PORT,
        live_enabled=config.LIVE_TRADING_ENABLED,
        confirmation=config.LIVE_TRADING_CONFIRMATION,
        timeout=config.ORDER_SEND_TIMEOUT_SEC,
        retries=config.ORDER_MAX_RETRIES,
        expect_reply=getattr(config, "ORDER_EXPECT_REPLY", True),
    )
    print(r.arming_banner())
    return r


def _front_future() -> str:
    [(index_symbol, _)] = get_latest_future(config.UNDERLYING, exchange=config.OPTION_EXCHANGE)
    print(f"[quiet_day_harvest] using {index_symbol} as live spot proxy")
    return index_symbol


def _adopt_held(state: Optional[dict], today_iso: str) -> bool:
    """If `state` is an earlier trading day's run still holding lots, add it
    to harvest_held.json -- kept open alongside each later day's own run
    until exited (TP / SL, or SETTLE_TIME on its expiry day) -- and
    archive harvest_state.json. True if it did.

    A finished (SETTLED) run is added too when an exit of its held lots
    failed after SETTLE_TIME, so today's entry sees that failure (see
    _held_exit_failed_users()); it stays SETTLED -- nothing left to exit."""
    if state is None or state.get("trading_date", "") >= today_iso:
        return False
    still_open = state.get("run_phase") in (state_store.ENTERED, state_store.PENDING_SETTLE, state_store.HELD)
    hold_exit_failed = state.get("run_phase") == state_store.SETTLED and any(
        us["phase"] == state_store.USER_MANUAL_REVIEW and us.get("failed_exit_phase") == state_store.EXIT_HOLD
        for us in state["users"].values()
    )
    if not (still_open or hold_exit_failed):
        return False

    positions = state_store.load_held()
    # Same trading_date already there = a relaunch after a crash between the
    # two writes below; keep that copy (it may carry exit progress).
    if not any(pos["trading_date"] == state["trading_date"] for pos in positions):
        if still_open:
            state["run_phase"] = state_store.HELD
        state["adopted_on"] = today_iso
        positions.append(state)
        state_store.save_held(positions)
    if still_open:
        print(
            f"[quiet_day_harvest] {state['trading_date']} position still open -> "
            f"{state_store.HELD_FILE}, exiting on TP/SL or at SETTLE_TIME on {state['expiry']}"
        )
    else:
        print(
            f"[quiet_day_harvest] {state['trading_date']} held-lot exit failed after SETTLE_TIME -> "
            f"{state_store.HELD_FILE}, gating today's entry"
        )
    state_store.clear_state()
    return True


def _prune_held(today_iso: str) -> list[dict]:
    """Drop held positions whose expiry has passed (archiving a copy) and
    return the rest. One still holding lots past expiry was never exited --
    the exchange has cash-settled it -- so flag it and alert."""
    positions = state_store.load_held()
    keep = []
    for pos in positions:
        if pos["expiry"] >= today_iso:
            keep.append(pos)
            continue
        if pos["run_phase"] != state_store.SETTLED:
            for uid, us in pos["users"].items():
                if us["phase"] in (state_store.USER_HELD, state_store.USER_ENTERED,
                                   state_store.USER_PENDING_SETTLE):
                    us["phase"] = state_store.USER_MANUAL_REVIEW
                    us["last_error"] = "expired while held"
                    write_result_row(_result_row(pos, uid, "manual_review"))
            pos["run_phase"] = state_store.SETTLED
            msg = (
                f"⚠️ Quiet-Day Harvest: held lots from {pos['trading_date']} were still open past "
                f"expiry {pos['expiry']} -- check those accounts manually."
            )
            print(f"[quiet_day_harvest] {msg}")
            fill_check.send_gchat(msg)
        state_store.archive_held_position(pos)
    if len(keep) != len(positions):
        state_store.save_held(keep)
    return keep


def _open_held(today_iso: str) -> list[dict]:
    """harvest_held.json after pruning, or [] if none of it is still open."""
    held = _prune_held(today_iso)
    return held if any(pos["run_phase"] != state_store.SETTLED for pos in held) else []


def _run() -> None:
    today = date.today()
    today_iso = today.isoformat()
    if not any(d.startswith(f"{today.year}-") for d in config.NSE_HOLIDAYS):
        print(f"[quiet_day_harvest] WARNING: config.NSE_HOLIDAYS lists no dates for {today.year}")
    if not _is_trading_day(today):
        print(f"[quiet_day_harvest] {today_iso} is not an NSE trading day -- doing nothing.")
        return
    roster = users.load_roster()
    router = _make_router()
    try:
        state = state_store.load_state()
        if _adopt_held(state, today_iso):
            state = None
        held = _open_held(today_iso)
        try:
            ran = _run_today(state, held, roster, router)
        except Exception as exc:
            if not held:
                raise
            # Today's run couldn't even start (e.g. an S3 read failed) --
            # the held lots must still be managed.
            msg = f"⚠️ Quiet-Day Harvest: today's run failed ({exc!r}) -- still managing held lots"
            print(f"[quiet_day_harvest] {msg}")
            fill_check.send_gchat(msg)
            ran = False
            held = _open_held(today_iso)
        if not ran and held:
            # Today has no run of its own -- still manage the held lots.
            print(f"[quiet_day_harvest] managing held lots from {[p['trading_date'] for p in held]} only")
            runner = QuietDayHarvestLive(None, roster, router, held=held)
            runner.set_manage_universe(_front_future())
            runner.run()
    finally:
        router.close()


def _run_today(state: Optional[dict], held: list[dict], roster, router) -> bool:
    """Today's own run (managing `held` in the same process). False if there
    is none -- already finished, or standing aside before any strategy loop."""
    today = date.today()
    today_iso = today.isoformat()

    # ---- resume paths -------------------------------------------------
    if state is not None:
        sd = state.get("trading_date")
        phase = state.get("run_phase")

        if phase in (state_store.SETTLED, state_store.SKIPPED):
            if sd == today_iso:
                print(f"[quiet_day_harvest] today's run already {phase}.")
                return False
            state_store.clear_state()  # stale finished run from a previous day
            state = None

        elif phase in (state_store.ENTERED, state_store.PENDING_SETTLE, state_store.HELD):
            # Opened today (an older one was moved to the held file already).
            if phase == state_store.ENTERED:  # legacy carry-forward phase
                state["run_phase"] = state_store.PENDING_SETTLE
            print(f"[quiet_day_harvest] resuming today's open position: phase={state['run_phase']}")
            _reconcile_roster(state, roster)
            runner = QuietDayHarvestLive(state, roster, router, held=held)
            runner.set_manage_universe(_front_future())
            runner.run()
            return True

        elif phase == state_store.PENDING_ENTRY and sd == today_iso:
            print("[quiet_day_harvest] resuming a fresh run that had not entered yet")
            if not state["signal"].get("decision"):
                _seed_missing_active_users(state, roster)
            config.LOT_SIZE = int(state["lot_size"])
            _resume_entry(state, roster, router, held)
            return True

        else:  # PENDING_ENTRY from a previous day that never resolved
            state_store.clear_state()
            state = None

    # ---- fresh run --------------------------------------------------
    dte_candidates = list(config.DTE) if isinstance(config.DTE, (list, tuple)) else [config.DTE]
    matches = []
    for dte in dte_candidates:
        candidate_expiry = resolve_expiry_for_dte(config.UNDERLYING, config.OPTION_EXCHANGE, today, dte)
        if candidate_expiry is not None:
            matches.append((dte, candidate_expiry))

    if not matches:
        print(
            f"[quiet_day_harvest] no {config.UNDERLYING} expiry matches DTE={dte_candidates} "
            f"from today ({today_iso}). Standing aside."
        )
        st = state_store.new_state(today_iso, "", 0, 0, users.active_users(roster) or roster)
        st["signal"] = {
            "date": today_iso, "decision": "skip",
            "reason_skip": f"no_matching_expiry_for_dte_candidates={dte_candidates}",
        }
        st["run_phase"] = state_store.SKIPPED
        for us in st["users"].values():
            us["phase"] = state_store.USER_SKIPPED
        state_store.save_state(st)
        for uid in st["users"]:
            write_result_row(_result_row(st, uid, "skipped"))
        return False

    if len(matches) > 1:
        print(
            f"[quiet_day_harvest] WARNING: more than one DTE candidate matched ({matches}) -- "
            f"trading only the first ({matches[0][0]})."
        )
    dte, expiry = matches[0]
    print(f"[quiet_day_harvest] resolved expiry={expiry} (DTE={dte}) for run_date={today_iso}")

    lot_size = int(config.LOT_SIZE) if config.LOT_SIZE else _lookup_lot_size(
        config.UNDERLYING, config.OPTION_EXCHANGE
    )
    config.LOT_SIZE = lot_size
    print(f"[quiet_day_harvest] using LOT_SIZE={lot_size} for {config.UNDERLYING}")

    active = users.active_users(roster)
    if not active:
        # Covers both: users.csv absent (roster == []) and users.csv present
        # but with zero active rows. Never falls back to a synthetic account
        # -- just alert and stand aside for the day.
        msg = (
            f"⚠️ Quiet-Day Harvest: no active accounts to trade today ({today_iso}) -- "
            f"check {config.USERS_FILE} (missing, empty, or all inactive). Standing aside."
        )
        print(f"[quiet_day_harvest] {msg}")
        fill_check.send_gchat(msg)
        return False

    state = state_store.new_state(today_iso, expiry, dte, lot_size, active)
    state_store.save_state(state)
    _resume_entry(state, roster, router, held)
    return True


def _resume_entry(state: dict, roster, router, held: Optional[list[dict]] = None) -> None:
    """Build the option universe and run the day's strategy for `state`
    (used by both a fresh run and a same-day pre-entry relaunch), also
    managing the `held` lots."""
    spot_ref = _spot_reference()
    strike_from = spot_ref * (1 - config.STRIKE_RANGE_PCT)
    strike_to = spot_ref * (1 + config.STRIKE_RANGE_PCT)
    print(f"[quiet_day_harvest] pre-subscribing strikes [{strike_from:.0f}, {strike_to:.0f}]")

    strike_map, option_subs = build_strike_map(
        underlying=config.UNDERLYING, expiry=state["expiry"],
        strike_from=strike_from, strike_to=strike_to, exchange=config.OPTION_EXCHANGE,
    )
    strategy = QuietDayHarvestLive(state, roster, router, held=held)
    strategy.set_universe(strike_map, option_subs, index_symbol=_front_future())
    strategy.run()


def main() -> None:
    # Pull state back from S3 if this box has none locally (fresh / replaced
    # instance) so we resume the open position instead of starting fresh.
    state_store.restore_from_s3()
    state_store.acquire_lock()
    try:
        _run()
    finally:
        state_store.release_lock()
        state_store.sync_all()


if __name__ == "__main__":
    main()
