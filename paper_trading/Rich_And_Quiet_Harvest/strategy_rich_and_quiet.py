"""
Strategy B -- "Rich & Quiet" (gamma-filtered vol-gated credit spread), live
paper trading on config.UNDERLYING (NIFTY). Ported from the validated
Rich_and_Quiet backtest (config.py/cpr.py/vol_features.py/trade_manager.py in
that repo's git history) onto the same live execution/quotes plumbing
Option_Quiet_Day_Harvest uses.

Prerequisite: run bootstrap_history.py once before the first live run -- this
strategy needs ~120 trading days of daily bars + ATM IV to make the Q1
(vega)/Q2 (gamma)/Q3 (CPR) gates meaningful; see history_store.py.

Decision flow (one process run per trading day, invoked fresh e.g. by cron;
a signal computed today is entered tomorrow, and a position can be held for
several days, so both a pending signal and an open position are persisted
across runs -- see PENDING_SIGNAL_FILE/POSITION_STATE_FILE in config.py):

  0. On startup: load the persisted daily bar history (required), any
     pending signal from yesterday's EOD calc, and any open position.
     Pre-subscribe (must happen before run() -- see TICK_DATA_FLOW.md in
     Option_Quiet_Day_Harvest): the front-month future (spot proxy + today's
     OHLC), the option legs for today's entry (if a pending signal targets
     today), the option legs of any already-open position (for management),
     and a strike band around the nearest upcoming expiry (for computing
     today's own ATM IV -- see bs_iv.py).
  1. At config.OPEN_TIME: if a pending signal targets today and no position
     is open, look up live entry premiums and sell the credit spread (2 legs
     for a directional bull-put/bear-call, 4 for a neutral iron condor).
     Standing aside (non-positive credit, missing quotes by
     ENTRY_CUTOFF_TIME) consumes the pending signal without opening anything.
  2. At config.EOD_TIME, if a position is open (including one entered
     today): expiry day -> settle intrinsically off the future's LTP; else
     check the price-based stop (spot through the short strike), then the
     premium take-profit/stop-loss (spread value vs TP_CAPTURE_FRACTION /
     SL_LOSS_MULT of credit). Never closed on a fixed calendar day otherwise
     -- only these three triggers, matching the backtest exactly.
  3. At config.EOD_TIME, only if the day ends flat: compute today's ATM IV
     (Black-Scholes inversion of live CE/PE LTPs -- the quotes server has no
     IV field), append today's OHLC+IV bar to the persisted daily history,
     and run Q1 (vega)/Q2 (gamma)/Q3 (CPR bias + strikes) off the updated
     history. If both gates pass, resolve the entry expiry (2-5 DTE,
     calendar days) and persist it as tomorrow's pending signal.
  4. Log every entry/exit/signal row and push the day's CSVs to S3.

Run:
    python strategy_rich_and_quiet.py
"""

from __future__ import annotations

import csv
import json
import os
import sys
from datetime import date, datetime, timedelta
from typing import Optional

import numpy as np
import pandas as pd

import bs_iv
import config
import costs
import cpr as cpr_mod
import history_store
import s3_utils
import vol_features as vf

if config.SAMPLE_STRATEGY_PATH:
    sys.path.insert(0, os.path.expanduser(config.SAMPLE_STRATEGY_PATH))

from sample_strategy import config_sample  # noqa: E402
from sample_strategy.strategy_framework import SampleStrategy  # noqa: E402

config_sample.INSTRUMENTS_S3_URI = config.INSTRUMENTS_S3_URI
config_sample.MAX_SYMBOLS = config.MAX_SYMBOLS

from sample_strategy.symbol_utils import get_latest_future, load_instruments  # noqa: E402


_TRADE_FIELDS = [
    "date", "event", "status", "reason",
    "signal_date", "entry_date", "expiry_date", "spread_type",
    "short_strike", "hedge_strike", "call_short_strike", "call_hedge_strike", "width",
    "p_short", "p_hedge", "p_call_short", "p_call_hedge", "lot_size",
    "credit_pts", "credit_rs", "tp_trigger", "sl_trigger",
    "spot_at_entry", "spot_at_exit", "exit_date", "exit_reason", "exit_spread_val",
    "entry_cost_pts", "cost_pts", "pnl_pts", "pnl_rs",
]

_SIGNAL_FIELDS = [
    "signal_date", "entry_date", "expiry_date", "spot",
    "atm_iv_pct", "rv20_pct", "rv5_pct", "vrp_pct", "iv_rank",
    "q1_pass", "q2_pass", "trade_signal",
    "pw_high", "pw_low", "pw_close", "PP", "TC", "BC", "S1", "R1", "bias",
    "spread_type", "short_strike", "hedge_strike", "call_short_strike", "call_hedge_strike", "width",
]


# ----------------------------------------------------------------------------
# Small path/IO helpers (mirrors Option_Quiet_Day_Harvest's conventions)
# ----------------------------------------------------------------------------

def _trades_path() -> str:
    return os.path.join(config.LOG_DIR, f"{date.today():%Y%m%d}_rich_and_quiet_results.csv")


def _common_trades_path() -> str:
    return os.path.join(config.LOG_DIR, config.COMMON_RESULTS_FILE)


def _signals_path() -> str:
    return os.path.join(config.LOG_DIR, f"{date.today():%Y%m%d}_rich_and_quiet_signals.csv")


def _common_signals_path() -> str:
    return os.path.join(config.LOG_DIR, "rich_and_quiet_signals_all.csv")


def _append_row(path: str, fields: list[str], row: dict) -> None:
    is_new = not (os.path.isfile(path) and os.path.getsize(path) > 0)
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "a", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        if is_new:
            writer.writeheader()
        writer.writerow(row)


def write_trade_row(row: dict) -> None:
    os.makedirs(config.LOG_DIR, exist_ok=True)
    _append_row(_trades_path(), _TRADE_FIELDS, row)
    _append_row(_common_trades_path(), _TRADE_FIELDS, row)
    s3_utils.sync_paper_trade_files(config.LOG_DIR, f"{date.today():%Y%m%d}")
    s3_utils.upload_file(_common_trades_path(), f"paper_trades/{config.COMMON_RESULTS_FILE}")


def write_signal_row(row: dict) -> None:
    os.makedirs(config.LOG_DIR, exist_ok=True)
    _append_row(_signals_path(), _SIGNAL_FIELDS, row)
    _append_row(_common_signals_path(), _SIGNAL_FIELDS, row)
    s3_utils.upload_file(_common_signals_path(), "paper_trades/rich_and_quiet_signals_all.csv")


def _pending_signal_path() -> str:
    return os.path.join(config.LOG_DIR, config.PENDING_SIGNAL_FILE)


def load_pending_signal() -> Optional[dict]:
    path = _pending_signal_path()
    if not os.path.isfile(path):
        return None
    with open(path) as fh:
        return json.load(fh)


def save_pending_signal(signal: dict) -> None:
    os.makedirs(config.LOG_DIR, exist_ok=True)
    with open(_pending_signal_path(), "w") as fh:
        json.dump(signal, fh, indent=2, default=str)


def clear_pending_signal() -> None:
    path = _pending_signal_path()
    if os.path.isfile(path):
        os.remove(path)


def _position_state_path() -> str:
    return os.path.join(config.LOG_DIR, config.POSITION_STATE_FILE)


def load_open_position() -> Optional[dict]:
    path = _position_state_path()
    if not os.path.isfile(path):
        return None
    with open(path) as fh:
        return json.load(fh)


def save_open_position(position: dict) -> None:
    os.makedirs(config.LOG_DIR, exist_ok=True)
    with open(_position_state_path(), "w") as fh:
        json.dump(position, fh, indent=2, default=str)


def clear_open_position() -> None:
    path = _position_state_path()
    if os.path.isfile(path):
        os.remove(path)


# ----------------------------------------------------------------------------
# Instruments-universe helpers (same pattern as Option_Quiet_Day_Harvest)
# ----------------------------------------------------------------------------

def _round_strike(x: float) -> int:
    return int(round(x / config.STRIKE_STEP) * config.STRIKE_STEP)


def _next_business_day(d: date) -> date:
    """Next Mon-Fri day after d -- NSE holidays aren't excluded (same
    documented limitation as Option_Quiet_Day_Harvest's _trading_days_between)."""
    nd = d + timedelta(days=1)
    while nd.weekday() >= 5:
        nd += timedelta(days=1)
    return nd


def _find_column(df: pd.DataFrame, *candidates: str) -> str:
    lookup = {c.lower(): c for c in df.columns}
    for candidate in candidates:
        if candidate.lower() in lookup:
            return lookup[candidate.lower()]
    raise ValueError(f"None of {candidates} found in columns: {list(df.columns)}")


def _options_mask(df: pd.DataFrame, underlying: str, exchange: str) -> pd.Series:
    name_col = _find_column(df, "name", "underlying", "underlying_symbol")
    mask = df[name_col].astype(str).str.strip().str.upper().eq(underlying.upper())
    try:
        segment_col = _find_column(df, "segment")
        mask &= df[segment_col].astype(str).str.strip().str.upper().eq(f"{exchange.upper()}-OPT")
    except ValueError:
        exch_col = _find_column(df, "exchange")
        type_col = _find_column(df, "instrument_type", "instrumenttype")
        mask &= df[exch_col].astype(str).str.upper().eq(exchange.upper())
        mask &= df[type_col].astype(str).str.upper().isin(["CE", "PE"])
    return mask


def resolve_expiry_by_calendar_dte(
    underlying: str, exchange: str, entry_date: date, dte_min: int, dte_max: int, dte_target: int,
) -> Optional[str]:
    """
    Best upcoming expiry with (expiry - entry_date).days in [dte_min, dte_max],
    closest to dte_target -- calendar days, exactly matching the backtest's
    data.find_chain_expiry (NOT trading days, unlike Option_Quiet_Day_Harvest's
    resolve_expiry_for_dte).
    """
    df = load_instruments()
    mask = _options_mask(df, underlying, exchange)
    expiry_col = _find_column(df, "expiry", "expiry_date")
    expiry_dates = pd.to_datetime(df.loc[mask, expiry_col], errors="coerce").dt.date
    upcoming = sorted({d for d in expiry_dates.dropna() if d >= entry_date})

    candidates = []
    for exp in upcoming:
        dte = (exp - entry_date).days
        if dte_min <= dte <= dte_max:
            candidates.append((abs(dte - dte_target), exp))
    if not candidates:
        return None
    return min(candidates)[1].isoformat()


def resolve_nearest_expiry(underlying: str, exchange: str, after_date: date, min_days: int = 1) -> Optional[str]:
    """Nearest upcoming expiry with (expiry - after_date).days >= min_days --
    used only to pick which chain to track for today's own ATM IV, separate
    from the entry-expiry selection above."""
    df = load_instruments()
    mask = _options_mask(df, underlying, exchange)
    expiry_col = _find_column(df, "expiry", "expiry_date")
    expiry_dates = pd.to_datetime(df.loc[mask, expiry_col], errors="coerce").dt.date
    upcoming = sorted({d for d in expiry_dates.dropna() if (d - after_date).days >= min_days})
    return upcoming[0].isoformat() if upcoming else None


def _lookup_lot_size(underlying: str, exchange: str) -> int:
    df = load_instruments()
    mask = _options_mask(df, underlying, exchange)
    lot_col = _find_column(df, "lot_size")
    lot_sizes = sorted(pd.to_numeric(df.loc[mask, lot_col], errors="coerce").dropna().unique())
    if not lot_sizes:
        raise ValueError(f"No lot_size found for {underlying} options in {config.INSTRUMENTS_S3_URI}")
    if len(lot_sizes) > 1:
        print(f"[rich_and_quiet] WARNING: multiple lot sizes found ({lot_sizes}) -- using {int(lot_sizes[0])}")
    return int(lot_sizes[0])


def build_strike_map(
    underlying: str, expiry: str, strike_from: float, strike_to: float, exchange: str
) -> tuple[dict[tuple[float, str], str], list[tuple[str, str]]]:
    """Return ({(strike, 'CE'/'PE'): tradingsymbol}, [(tradingsymbol, type), ...])."""
    df = load_instruments()
    sym_col = _find_column(df, "tradingsymbol", "trading_symbol", "symbol")
    type_col = _find_column(df, "instrument_type", "instrumenttype")
    strike_col = _find_column(df, "strike")
    expiry_col = _find_column(df, "expiry", "expiry_date")

    low, high = sorted((float(strike_from), float(strike_to)))
    mask = _options_mask(df, underlying, exchange)
    mask &= pd.to_numeric(df[strike_col], errors="coerce").between(low, high)
    mask &= (
        pd.to_datetime(df[expiry_col], errors="coerce").dt.strftime("%Y-%m-%d")
        .eq(pd.to_datetime(expiry).strftime("%Y-%m-%d"))
    )

    strike_map: dict[tuple[float, str], str] = {}
    subs: list[tuple[str, str]] = []
    for _, row in df.loc[mask].iterrows():
        strike = float(row[strike_col])
        opt_type = str(row[type_col]).strip().upper()
        symbol = str(row[sym_col]).strip().upper()
        strike_map[(strike, opt_type)] = symbol
        subs.append((symbol, opt_type))

    if not strike_map:
        raise ValueError(f"No {underlying} options found for expiry={expiry}, strikes=[{low},{high}]")
    return strike_map, subs


# ----------------------------------------------------------------------------
# Trade math (mirrors Rich_and_Quiet/trade_manager.py, adapted for live LTPs)
# ----------------------------------------------------------------------------

def _price_stop(pos: dict, spot: float) -> bool:
    stype = pos["spread_type"]
    if stype == "bull_put":
        return spot < pos["short_strike"]
    if stype == "bear_call":
        return spot > pos["short_strike"]
    cs_k = pos.get("call_short_strike")
    put_breach = spot < pos["short_strike"]
    call_breach = (spot > cs_k) if cs_k else False
    return put_breach or call_breach


def _intrinsic_value(pos: dict, spot: float) -> float:
    stype = pos["spread_type"]
    short_k, hedge_k, w = pos["short_strike"], pos["hedge_strike"], pos["width"]

    if stype == "bull_put":
        v = np.clip(short_k - spot, 0, w) - np.clip(hedge_k - spot, 0, w)
    elif stype == "bear_call":
        v = np.clip(spot - short_k, 0, w) - np.clip(spot - hedge_k, 0, w)
    else:
        put_v = np.clip(short_k - spot, 0, w) - np.clip(hedge_k - spot, 0, w)
        cs_k, ch_k = pos["call_short_strike"], pos["call_hedge_strike"]
        call_v = np.clip(spot - cs_k, 0, w) - np.clip(spot - ch_k, 0, w)
        v = put_v + call_v
    return max(float(v), 0.0)


class RichAndQuietLive(SampleStrategy):
    def __init__(
        self, daily_df: pd.DataFrame, position: Optional[dict], pending_signal: Optional[dict],
        iv_expiry: Optional[str],
    ):
        super().__init__(config)
        self.daily_df = daily_df
        self.features = history_store.DailyFeatures(daily_df)
        self.position = position
        self.pending_signal = pending_signal
        self.iv_expiry = iv_expiry

        self.index_symbol: Optional[str] = None
        self.strike_maps: dict[str, dict[tuple[float, str], str]] = {}

        self.day_open: Optional[float] = None
        self.day_high: Optional[float] = None
        self.day_low: Optional[float] = None
        self.day_close: Optional[float] = None

        self.entry_done = False
        self.eod_done = False

        self._open_time = datetime.strptime(config.OPEN_TIME, "%H:%M:%S").time()
        self._eod_time = datetime.strptime(config.EOD_TIME, "%H:%M:%S").time()
        self._entry_cutoff_time = datetime.strptime(config.ENTRY_CUTOFF_TIME, "%H:%M:%S").time()

    def set_universe(self, index_symbol: str, strike_maps: dict, option_subs: list) -> None:
        self.index_symbol = index_symbol
        self.strike_maps = strike_maps
        self.subscribe([(index_symbol, "FUT")] + option_subs)

    # ------------------------------------------------------------------
    def on_tick(self, symbol: str, data: dict) -> None:
        if symbol != self.index_symbol:
            return
        ltp = data.get("ltp")
        if ltp is None:
            return
        ltp = float(ltp)
        if self.day_open is None:
            self.day_open = ltp
        self.day_high = ltp if self.day_high is None else max(self.day_high, ltp)
        self.day_low = ltp if self.day_low is None else min(self.day_low, ltp)
        self.day_close = ltp

    def on_timer(self) -> None:
        now = datetime.now().time()
        if not self.entry_done and now >= self._open_time:
            self._try_entry()
        if not self.eod_done and now >= self._eod_time:
            self._eod_routine()

    # ------------------------------------------------------------------
    # Entry (consumes the pending signal, if any, that targets today)
    # ------------------------------------------------------------------

    def _leg_specs(self, ps: dict) -> list[tuple[str, float, str]]:
        stype = ps["spread_type"]
        if stype == "bull_put":
            return [("short", ps["short_strike"], "PE"), ("hedge", ps["hedge_strike"], "PE")]
        if stype == "bear_call":
            return [("short", ps["short_strike"], "CE"), ("hedge", ps["hedge_strike"], "CE")]
        return [
            ("put_short", ps["short_strike"], "PE"), ("put_hedge", ps["hedge_strike"], "PE"),
            ("call_short", ps["call_short_strike"], "CE"), ("call_hedge", ps["call_hedge_strike"], "CE"),
        ]

    def _try_entry(self) -> None:
        ps = self.pending_signal
        if self.position is not None or ps is None or ps.get("entry_date") != date.today().isoformat():
            self.entry_done = True
            return

        smap = self.strike_maps.get(ps["expiry_date"], {})
        legs = self._leg_specs(ps)

        symbols = {}
        for name, strike, opt in legs:
            sym = smap.get((strike, opt))
            if sym is None:
                self._skip_entry(ps, f"missing_leg_symbol({name}={strike}{opt})")
                return
            symbols[name] = sym

        quotes = {name: self.get_ltp(sym) for name, sym in symbols.items()}
        if any(v is None for v in quotes.values()):
            if datetime.now().time() >= self._entry_cutoff_time:
                self._skip_entry(ps, "missing_leg_premium_by_cutoff")
                return
            return  # retry on next timer tick

        stype = ps["spread_type"]
        if stype == "iron_condor":
            credit = (quotes["put_short"] - quotes["put_hedge"]) + (quotes["call_short"] - quotes["call_hedge"])
        else:
            credit = quotes["short"] - quotes["hedge"]

        if credit <= 0:
            self._skip_entry(ps, f"non_positive_credit={credit:.2f}")
            return

        lot_size = int(config.LOT_SIZE)
        if stype == "iron_condor":
            entry_cost_pts = costs.iron_condor_entry_cost_pts(
                quotes["put_short"], quotes["put_hedge"], quotes["call_short"], quotes["call_hedge"], lot_size,
            )
        else:
            entry_cost_pts = costs.spread_entry_cost_pts(quotes["short"], quotes["hedge"], lot_size)

        spot = self.get_ltp(self.index_symbol) or self.day_close

        pos = {
            "signal_date": ps["signal_date"], "entry_date": ps["entry_date"], "expiry_date": ps["expiry_date"],
            "spread_type": stype,
            "short_strike": ps["short_strike"], "hedge_strike": ps["hedge_strike"],
            "call_short_strike": ps.get("call_short_strike"), "call_hedge_strike": ps.get("call_hedge_strike"),
            "width": ps["width"],
            "symbols": symbols,
            "leg_types": {name: opt for name, _, opt in legs},
            "p_short": quotes.get("short", quotes.get("put_short")),
            "p_hedge": quotes.get("hedge", quotes.get("put_hedge")),
            "p_call_short": quotes.get("call_short"), "p_call_hedge": quotes.get("call_hedge"),
            "lot_size": lot_size,
            "credit_pts": round(credit, 2),
            "credit_rs": round(credit * lot_size * config.NUM_LOTS, 2),
            "tp_trigger": round(credit * (1 - config.TP_CAPTURE_FRACTION), 2),
            "sl_trigger": round(credit * (1 + config.SL_LOSS_MULT), 2),
            "entry_cost_pts": round(entry_cost_pts, 4),
            "spot_at_entry": spot,
        }

        for name, strike, opt in legs:
            qty = -config.NUM_LOTS if "short" in name else config.NUM_LOTS
            self.send_order(symbols[name], qty=qty, symbol_type=opt, tag="rich_and_quiet_entry")

        print(
            f"[rich_and_quiet] ENTERED {stype}: "
            + ", ".join(f"{n}={symbols[n]}@{quotes[n]}" for n, _, _ in legs)
            + f" credit={credit:.2f}pts"
        )

        write_trade_row({
            "date": date.today().isoformat(), "event": "entry", "status": "open", "reason": "",
            **{k: pos[k] for k in (
                "signal_date", "entry_date", "expiry_date", "spread_type",
                "short_strike", "hedge_strike", "call_short_strike", "call_hedge_strike", "width",
                "p_short", "p_hedge", "p_call_short", "p_call_hedge", "lot_size",
                "credit_pts", "credit_rs", "tp_trigger", "sl_trigger", "spot_at_entry", "entry_cost_pts",
            )},
        })

        self.position = pos
        save_open_position(pos)
        clear_pending_signal()
        self.pending_signal = None
        self.entry_done = True

    def _skip_entry(self, ps: dict, reason: str) -> None:
        print(f"[rich_and_quiet] ENTRY SKIPPED: {reason}")
        write_trade_row({
            "date": date.today().isoformat(), "event": "entry", "status": "skipped", "reason": reason,
            "signal_date": ps.get("signal_date"), "entry_date": ps.get("entry_date"),
            "expiry_date": ps.get("expiry_date"), "spread_type": ps.get("spread_type"),
            "short_strike": ps.get("short_strike"), "hedge_strike": ps.get("hedge_strike"),
            "call_short_strike": ps.get("call_short_strike"), "call_hedge_strike": ps.get("call_hedge_strike"),
            "width": ps.get("width"),
        })
        clear_pending_signal()
        self.pending_signal = None
        self.entry_done = True

    # ------------------------------------------------------------------
    # Daily EOD management of an open position
    # ------------------------------------------------------------------

    def _live_leg_quotes(self, pos: dict) -> Optional[dict]:
        quotes = {name: self.get_ltp(sym) for name, sym in pos["symbols"].items()}
        if any(v is None for v in quotes.values()):
            return None
        return quotes

    def _live_spread_value(self, pos: dict, quotes: dict) -> float:
        if pos["spread_type"] == "iron_condor":
            put_v = max(quotes["put_short"] - quotes["put_hedge"], 0)
            call_v = max(quotes["call_short"] - quotes["call_hedge"], 0)
            return put_v + call_v
        return max(quotes["short"] - quotes["hedge"], 0)

    def _manage_position(self) -> None:
        pos = self.position
        expiry = date.fromisoformat(pos["expiry_date"])
        today = date.today()
        spot = self.get_ltp(self.index_symbol)
        if spot is None:
            spot = self.day_close if self.day_close is not None else pos["spot_at_entry"]

        if today >= expiry:
            v = _intrinsic_value(pos, spot)
            self._close_position(pos, reason="expiry", spot=spot, v=v, exit_cost_pts=0.0, quotes=None)
            return

        if _price_stop(pos, spot):
            quotes = self._live_leg_quotes(pos)
            if quotes is None:
                print("[rich_and_quiet] price stop breached but live leg quotes unavailable -- holding, retry tomorrow")
                return
            v = self._live_spread_value(pos, quotes)
            exit_cost = self._exit_cost_pts(pos, quotes)
            self._close_position(pos, reason="price_stop", spot=spot, v=v, exit_cost_pts=exit_cost, quotes=quotes)
            return

        quotes = self._live_leg_quotes(pos)
        if quotes is None:
            print("[rich_and_quiet] missing leg quote(s) at EOD check -- holding, will retry tomorrow")
            return

        v = self._live_spread_value(pos, quotes)
        if v <= pos["tp_trigger"]:
            exit_cost = self._exit_cost_pts(pos, quotes)
            self._close_position(pos, reason="take_profit", spot=spot, v=v, exit_cost_pts=exit_cost, quotes=quotes)
            return
        if v >= pos["sl_trigger"]:
            exit_cost = self._exit_cost_pts(pos, quotes)
            self._close_position(pos, reason="premium_stop", spot=spot, v=v, exit_cost_pts=exit_cost, quotes=quotes)
            return

        print(
            f"[rich_and_quiet] HOLDING {pos['spread_type']} "
            f"(spread_val={v:.2f} tp<={pos['tp_trigger']:.2f} sl>={pos['sl_trigger']:.2f})"
        )

    def _exit_cost_pts(self, pos: dict, quotes: dict) -> float:
        if pos["spread_type"] == "iron_condor":
            return costs.iron_condor_exit_cost_pts(
                quotes["put_short"], quotes["put_hedge"], quotes["call_short"], quotes["call_hedge"], pos["lot_size"],
            )
        return costs.spread_exit_cost_pts(quotes["short"], quotes["hedge"], pos["lot_size"])

    def _close_position(
        self, pos: dict, reason: str, spot: float, v: float, exit_cost_pts: float, quotes: Optional[dict],
    ) -> None:
        cost_pts = pos["entry_cost_pts"] + exit_cost_pts
        pnl_pts = pos["credit_pts"] - v - cost_pts
        pnl_rs = pnl_pts * pos["lot_size"] * config.NUM_LOTS

        for name, sym in pos["symbols"].items():
            qty = config.NUM_LOTS if "short" in name else -config.NUM_LOTS
            self.send_order(sym, qty=qty, symbol_type=pos["leg_types"][name], tag="rich_and_quiet_exit")

        print(
            f"[rich_and_quiet] CLOSED ({reason}) at spot={spot}: spread_val={v:.2f}pts "
            f"cost={cost_pts:.2f}pts pnl={pnl_pts:.2f}pts (Rs{pnl_rs:,.0f})"
        )

        write_trade_row({
            "date": date.today().isoformat(), "event": "exit", "status": "closed", "reason": reason,
            "signal_date": pos["signal_date"], "entry_date": pos["entry_date"], "expiry_date": pos["expiry_date"],
            "spread_type": pos["spread_type"],
            "short_strike": pos["short_strike"], "hedge_strike": pos["hedge_strike"],
            "call_short_strike": pos.get("call_short_strike"), "call_hedge_strike": pos.get("call_hedge_strike"),
            "width": pos["width"],
            "p_short": pos["p_short"], "p_hedge": pos["p_hedge"],
            "p_call_short": pos.get("p_call_short"), "p_call_hedge": pos.get("p_call_hedge"),
            "lot_size": pos["lot_size"], "credit_pts": pos["credit_pts"], "credit_rs": pos["credit_rs"],
            "tp_trigger": pos["tp_trigger"], "sl_trigger": pos["sl_trigger"],
            "spot_at_entry": pos["spot_at_entry"], "spot_at_exit": spot,
            "exit_date": date.today().isoformat(), "exit_reason": reason, "exit_spread_val": round(v, 2),
            "entry_cost_pts": pos["entry_cost_pts"], "cost_pts": round(cost_pts, 4),
            "pnl_pts": round(pnl_pts, 2), "pnl_rs": round(pnl_rs, 2),
        })

        clear_open_position()
        self.position = None

    # ------------------------------------------------------------------
    # EOD signal generation for tomorrow (only when flat at day's end)
    # ------------------------------------------------------------------

    def _compute_today_atm_iv(self, spot: float) -> Optional[float]:
        if self.iv_expiry is None:
            return None
        smap = self.strike_maps.get(self.iv_expiry, {})
        atm = _round_strike(spot)
        call_sym, put_sym = smap.get((atm, "CE")), smap.get((atm, "PE"))
        if call_sym is None or put_sym is None:
            return None
        call_ltp, put_ltp = self.get_ltp(call_sym), self.get_ltp(put_sym)
        if call_ltp is None or put_ltp is None:
            return None
        expiry_dt = date.fromisoformat(self.iv_expiry)
        T = max((expiry_dt - date.today()).days, 1) / 365.0
        return bs_iv.atm_iv_from_quotes(spot, atm, call_ltp, put_ltp, T, config.RISK_FREE_RATE)

    def _eod_routine(self) -> None:
        if self.position is not None:
            self._manage_position()

        if self.position is None:
            self._compute_and_save_signal()
        else:
            print("[rich_and_quiet] position still open at EOD -- not evaluating a new entry signal today")

        self.eod_done = True

    def _compute_and_save_signal(self) -> None:
        spot = self.day_close
        if spot is None:
            print("[rich_and_quiet] no future ticks today -- cannot compute EOD signal, skipping")
            return

        today = date.today()
        today_ts = pd.Timestamp(today)
        atm_iv = self._compute_today_atm_iv(spot)

        self.daily_df = history_store.append_daily_bar(
            self.daily_df, today, self.day_open, self.day_high, self.day_low, self.day_close, atm_iv,
        )
        self.features = history_store.DailyFeatures(self.daily_df)
        s3_utils.sync_daily_history(config.LOG_DIR)

        rv20 = self.features.rv20_at(today_ts)
        rv5 = self.features.rv5_at(today_ts)
        vrp = (atm_iv - rv20) if (atm_iv is not None and not np.isnan(rv20)) else np.nan
        iv_hist = self.features.iv_history_through(today_ts)
        rank = vf.iv_rank(atm_iv, iv_hist) if atm_iv is not None else np.nan

        q1 = vf.vega_gate(vrp, rank)
        q2 = vf.gamma_gate(rv5, rv20)

        pw = self.features.prior_week_bar(today_ts)
        entry_date = _next_business_day(today)

        base_row = {
            "signal_date": today.isoformat(), "entry_date": entry_date.isoformat(), "expiry_date": None,
            "spot": round(spot, 2),
            "atm_iv_pct": _pct(atm_iv), "rv20_pct": _pct(rv20), "rv5_pct": _pct(rv5), "vrp_pct": _pct(vrp),
            "iv_rank": _r2(rank), "q1_pass": q1, "q2_pass": q2, "trade_signal": False,
            "pw_high": None, "pw_low": None, "pw_close": None,
            "PP": None, "TC": None, "BC": None, "S1": None, "R1": None, "bias": None,
            "spread_type": None, "short_strike": None, "hedge_strike": None,
            "call_short_strike": None, "call_hedge_strike": None, "width": None,
        }

        if pw is None:
            print("[rich_and_quiet] no completed prior week yet -- standing aside")
            write_signal_row(base_row)
            return

        cpr = cpr_mod.compute_cpr(pw["high"], pw["low"], pw["close"])
        ma50 = self.features.ma50_at(today_ts)
        ma50_slope = self.features.ma50_slope_at(today_ts)
        bias = cpr_mod.directional_bias(spot, cpr["TC"], cpr["BC"], spot, ma50, ma50_slope)
        strikes = cpr_mod.select_strikes(bias, cpr["S1"], cpr["R1"], spot)

        exp = None
        if q1 and q2:
            exp = resolve_expiry_by_calendar_dte(
                config.UNDERLYING, config.OPTION_EXCHANGE, entry_date,
                config.DTE_MIN, config.DTE_MAX, config.DTE_TARGET,
            )
        trade_signal = bool(q1 and q2 and exp is not None)

        row = {
            **base_row,
            "expiry_date": exp,
            "trade_signal": trade_signal,
            "pw_high": round(pw["high"], 2), "pw_low": round(pw["low"], 2), "pw_close": round(pw["close"], 2),
            "PP": _r2(cpr["PP"]), "TC": _r2(cpr["TC"]), "BC": _r2(cpr["BC"]), "S1": _r2(cpr["S1"]), "R1": _r2(cpr["R1"]),
            "bias": bias, "spread_type": strikes["spread_type"],
            "short_strike": strikes["short_strike"], "hedge_strike": strikes["hedge_strike"],
            "call_short_strike": strikes["call_short_strike"], "call_hedge_strike": strikes["call_hedge_strike"],
            "width": strikes["width"],
        }
        write_signal_row(row)

        print(
            f"[rich_and_quiet] SIGNAL {today}: q1={q1} q2={q2} bias={bias} "
            f"spread={strikes['spread_type']} trade_signal={trade_signal}"
            + (f" -> entering {exp} on {entry_date}" if trade_signal else " -> standing aside")
        )

        if not trade_signal:
            return

        pending = {
            "signal_date": today.isoformat(), "entry_date": entry_date.isoformat(), "expiry_date": exp,
            "trade_signal": True,
            "spread_type": strikes["spread_type"],
            "short_strike": strikes["short_strike"], "hedge_strike": strikes["hedge_strike"],
            "call_short_strike": strikes["call_short_strike"], "call_hedge_strike": strikes["call_hedge_strike"],
            "width": strikes["width"],
        }
        save_pending_signal(pending)


def _pct(v) -> Optional[float]:
    return round(v * 100, 4) if (v is not None and not np.isnan(v)) else None


def _r2(v) -> Optional[float]:
    return round(v, 2) if (v is not None and not np.isnan(v)) else None


def main() -> None:
    today = date.today()

    daily_df = history_store.load_daily_history()
    position = load_open_position()
    pending_signal = load_pending_signal()

    config.LOT_SIZE = int(config.LOT_SIZE) if config.LOT_SIZE else _lookup_lot_size(
        config.UNDERLYING, config.OPTION_EXCHANGE
    )
    print(f"[rich_and_quiet] using LOT_SIZE={config.LOT_SIZE} for {config.UNDERLYING}")

    spot_ref = float(daily_df["close"].iloc[-1])
    strike_from = spot_ref * (1 - config.STRIKE_RANGE_PCT)
    strike_to = spot_ref * (1 + config.STRIKE_RANGE_PCT)
    print(f"[rich_and_quiet] pre-subscribing strikes [{strike_from:.0f}, {strike_to:.0f}] (spot_ref={spot_ref:.0f})")

    iv_expiry = resolve_nearest_expiry(config.UNDERLYING, config.OPTION_EXCHANGE, today)
    if iv_expiry is None:
        print("[rich_and_quiet] WARNING: no upcoming expiry resolved for IV tracking -- today's ATM IV will be unavailable")

    entering_today = (
        position is None
        and pending_signal is not None
        and pending_signal.get("entry_date") == today.isoformat()
        and pending_signal.get("trade_signal")
    )

    expiries_needed = set()
    if iv_expiry:
        expiries_needed.add(iv_expiry)
    if position is not None:
        expiries_needed.add(position["expiry_date"])
    if entering_today:
        expiries_needed.add(pending_signal["expiry_date"])

    strike_maps: dict[str, dict] = {}
    option_subs: list[tuple[str, str]] = []
    for expiry in expiries_needed:
        try:
            smap, subs = build_strike_map(
                config.UNDERLYING, expiry, strike_from, strike_to, config.OPTION_EXCHANGE
            )
        except ValueError as exc:
            print(f"[rich_and_quiet] WARNING: could not build strike map for expiry={expiry}: {exc}")
            continue
        strike_maps[expiry] = smap
        option_subs += subs

    [(index_symbol, _)] = get_latest_future(config.UNDERLYING, exchange=config.OPTION_EXCHANGE)
    print(f"[rich_and_quiet] using {index_symbol} as live spot proxy")

    strategy = RichAndQuietLive(
        daily_df=daily_df, position=position, pending_signal=pending_signal, iv_expiry=iv_expiry,
    )
    strategy.set_universe(index_symbol, strike_maps, option_subs)
    strategy.run()


if __name__ == "__main__":
    main()
