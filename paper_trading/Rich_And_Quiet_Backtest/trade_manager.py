"""
Trade execution and management for Rich & Quiet Strategy B.

Flow for each signal row with trade_signal == True:
  1. Enter on entry_date open — get actual premiums from chain
  2. Each day at EOD:
     a. If expiry day → settle intrinsically from spot
     b. Price stop: bull_put if spot < short_k; bear_call if spot > short_k
     c. Premium TP: spread value <= (1 - TP_CAPTURE) × credit
     d. Premium SL: spread value >= (1 + SL_LOSS_MULT) × credit
  3. Compute P&L net of round-trip costs

Trade log columns:
  signal_date, entry_date, expiry_date, spread_type,
  short_strike, hedge_strike, call_short_strike, call_hedge_strike, width,
  p_short, p_hedge, p_call_short, p_call_hedge,
  credit_pts, credit_rs, tp_trigger, sl_trigger,
  status, exit_date, exit_reason, exit_spread_val,
  pnl_pts, cost_rs, pnl_rs
"""

import numpy as np
import pandas as pd

import config
import costs
import data as D
from logger import log


# ── LTP lookup ────────────────────────────────────────────────────────────────

def _ltp(snap: pd.DataFrame, strike: float, opt: str) -> float | None:
    """
    Get LTP for a strike from a snapshot. Falls back to nearest available.
    opt: 'call' or 'put'
    """
    col = "CALL_LTP" if opt == "call" else "PUT_LTP"
    row = snap[snap["STRIKE_PRICE"] == strike]
    if row.empty:
        snap = snap.copy()
        snap["_d"] = (snap["STRIKE_PRICE"] - strike).abs()
        nearest = snap["_d"].idxmin()
        actual_strike = snap.loc[nearest, "STRIKE_PRICE"]
        log.debug("LTP_FALLBACK  requested=%s  used=%s  opt=%s  diff=%.0f",
                  strike, actual_strike, opt, abs(actual_strike - strike))
        row = snap.loc[[nearest]]
    if row.empty:
        log.warning("LTP_MISSING  strike=%s  opt=%s  snap_rows=%d", strike, opt, len(snap))
        return None
    val = float(row[col].iloc[0])
    if val <= 0:
        log.debug("LTP_ZERO  strike=%s  opt=%s  val=%s", strike, opt, val)
    return val if val > 0 else None


# ── Trade entry ───────────────────────────────────────────────────────────────

def enter_trade(signal: dict, chain: pd.DataFrame) -> dict | None:
    """
    Look up entry premiums from the chain's open snapshot on entry_date.
    Returns a trade dict or None if premiums are unavailable / credit <= 0.
    """
    snap = D.open_snapshot(chain, signal["entry_date"])
    if snap.empty:
        return None

    stype   = signal["spread_type"]
    short_k = signal["short_strike"]
    hedge_k = signal["hedge_strike"]

    if stype == "bull_put":
        p_s = _ltp(snap, short_k, "put")
        p_h = _ltp(snap, hedge_k, "put")
        p_cs = p_ch = None
    elif stype == "bear_call":
        p_s = _ltp(snap, short_k, "call")
        p_h = _ltp(snap, hedge_k, "call")
        p_cs = p_ch = None
    else:  # iron_condor
        p_s  = _ltp(snap, short_k, "put")
        p_h  = _ltp(snap, hedge_k, "put")
        p_cs = _ltp(snap, signal["call_short_strike"], "call") if signal.get("call_short_strike") else None
        p_ch = _ltp(snap, signal["call_hedge_strike"], "call") if signal.get("call_hedge_strike") else None

    if p_s is None or p_h is None:
        return None

    credit = (p_s - p_h)
    if stype == "iron_condor" and p_cs is not None and p_ch is not None:
        credit += p_cs - p_ch

    if credit <= 0:
        return None

    return {
        **signal,
        "p_short":          p_s,
        "p_hedge":          p_h,
        "p_call_short":     p_cs,
        "p_call_hedge":     p_ch,
        "credit_pts":       round(credit, 2),
        "credit_rs":        round(credit * config.LOT_SIZE, 2),
        "tp_trigger":       round(credit * (1 - config.TP_CAPTURE), 2),
        "sl_trigger":       round(credit * (1 + config.SL_LOSS_MULT), 2),
        "status":           "open",
        "exit_date":        None,
        "exit_reason":      None,
        "exit_spread_val":  None,
        "pnl_pts":          None,
        "cost_rs":          None,
        "pnl_rs":           None,
    }


# ── Spread value (mark-to-market) ─────────────────────────────────────────────

def spread_value(snap: pd.DataFrame, trade: dict) -> float | None:
    """Current spread value from live LTPs (not intrinsic)."""
    stype   = trade["spread_type"]
    short_k = trade["short_strike"]
    hedge_k = trade["hedge_strike"]

    if stype == "bull_put":
        vs = _ltp(snap, short_k, "put") or 0
        vh = _ltp(snap, hedge_k, "put") or 0
        return max(vs - vh, 0)

    if stype == "bear_call":
        vs = _ltp(snap, short_k, "call") or 0
        vh = _ltp(snap, hedge_k, "call") or 0
        return max(vs - vh, 0)

    # iron_condor
    vs  = _ltp(snap, short_k, "put") or 0
    vh  = _ltp(snap, hedge_k, "put") or 0
    put_v = max(vs - vh, 0)
    cs_k = trade.get("call_short_strike")
    ch_k = trade.get("call_hedge_strike")
    call_v = 0.0
    if cs_k and ch_k:
        vcs = _ltp(snap, cs_k, "call") or 0
        vch = _ltp(snap, ch_k, "call") or 0
        call_v = max(vcs - vch, 0)
    return put_v + call_v


# ── Intrinsic value at expiry ─────────────────────────────────────────────────

def intrinsic_value(spot: float, trade: dict) -> float:
    """Spread payoff at expiry given settlement spot price."""
    stype   = trade["spread_type"]
    short_k = trade["short_strike"]
    hedge_k = trade["hedge_strike"]
    w       = trade["width"]

    if stype == "bull_put":
        v = np.clip(short_k - spot, 0, w) - np.clip(hedge_k - spot, 0, w)

    elif stype == "bear_call":
        v = np.clip(spot - short_k, 0, w) - np.clip(spot - hedge_k, 0, w)

    else:  # iron_condor
        put_v  = np.clip(short_k - spot, 0, w) - np.clip(hedge_k - spot, 0, w)
        cs_k = trade.get("call_short_strike") or short_k
        ch_k = trade.get("call_hedge_strike") or hedge_k
        call_v = np.clip(spot - cs_k, 0, w) - np.clip(spot - ch_k, 0, w)
        v = put_v + call_v

    return max(float(v), 0)


# ── Price-based stop check ────────────────────────────────────────────────────

def _price_stop(trade: dict, spot: float) -> bool:
    """True if spot has breached the short strike (price-based SL)."""
    stype = trade["spread_type"]
    if stype == "bull_put":
        return spot < trade["short_strike"]
    if stype == "bear_call":
        return spot > trade["short_strike"]
    # iron_condor: either side
    cs_k = trade.get("call_short_strike")
    put_breach  = spot < trade["short_strike"]
    call_breach = (spot > cs_k) if cs_k else False
    return put_breach or call_breach


# ── P&L computation ───────────────────────────────────────────────────────────

def _compute_pnl(trade: dict) -> dict:
    """Fill pnl_pts, cost_rs, pnl_rs into the trade dict."""
    v      = trade["exit_spread_val"]
    credit = trade["credit_pts"]
    stype  = trade["spread_type"]

    lots   = config.LOTS
    units  = config.LOT_SIZE * lots   # total units = 75 × LOTS

    if stype == "iron_condor":
        p_cs = trade.get("p_call_short") or 0
        p_ch = trade.get("p_call_hedge") or 0
        cost_per_lot = costs.iron_condor_round_trip_rs(
            trade["p_short"], trade["p_hedge"], p_cs, p_ch
        )
    else:
        cost_per_lot = costs.spread_round_trip_rs(trade["p_short"], trade["p_hedge"])

    cost_rs = round(cost_per_lot * lots, 2)
    pnl_pts = credit - v
    pnl_rs  = round(pnl_pts * units - cost_rs, 2)

    trade["lots"]     = lots
    trade["pnl_pts"]  = round(pnl_pts, 2)
    trade["cost_rs"]  = cost_rs
    trade["pnl_rs"]   = pnl_rs
    return trade


# ── Main simulation loop ──────────────────────────────────────────────────────

def run_trades(signals_df: pd.DataFrame, daily_df: pd.DataFrame) -> pd.DataFrame:
    """
    Iterate tradeable signals, simulate entry → daily management → exit.
    Returns trade log DataFrame.
    """
    tradeable = signals_df[signals_df["trade_signal"] == True].copy()
    records = []
    total = len(tradeable)

    for idx, (_, sig) in enumerate(tradeable.iterrows(), 1):
        sig = sig.to_dict()
        exp = pd.Timestamp(sig["expiry_date"])
        print(f"  Trade [{idx}/{total}] {sig['signal_date']} → {sig['spread_type']}", end="\r")

        try:
            chain = D.load_chain(exp)
        except Exception as e:
            log.warning("TRADE_CHAIN_FAIL  signal=%s  expiry=%s  file=Chain_%s.parquet  reason=%s",
                        sig["signal_date"], exp.date(), exp.strftime("%Y%m%d"), e)
            continue

        trade = enter_trade(sig, chain)
        if trade is None:
            snap = D.open_snapshot(chain, sig["entry_date"])
            log.warning("ENTRY_SKIP  signal=%s  entry=%s  expiry=%s  spread=%s  "
                        "short_k=%s  hedge_k=%s  snap_rows=%d",
                        sig["signal_date"], sig["entry_date"], exp.date(),
                        sig["spread_type"], sig["short_strike"], sig["hedge_strike"],
                        len(snap))
            continue

        # ── daily management ─────────────────────────────────────────────────
        trade_dates = daily_df.loc[
            str(sig["entry_date"]) : str(sig["expiry_date"])
        ].index
        exited = False

        for day in trade_dates:
            snap = D.eod_snapshot(chain, day)
            if snap.empty:
                continue

            spot = float(snap["UNDERLYING_PRICE"].iloc[0])

            # Expiry: settle intrinsically
            if day.date() == exp.date():
                v = intrinsic_value(spot, trade)
                trade.update(status="expired", exit_date=day.date(),
                             exit_reason="expiry", exit_spread_val=round(v, 2))
                exited = True
                break

            # Price-based stop
            if _price_stop(trade, spot):
                v = spread_value(snap, trade) or 0
                trade.update(status="stopped", exit_date=day.date(),
                             exit_reason="price_stop", exit_spread_val=round(v, 2))
                exited = True
                break

            # Premium-based TP / SL
            v = spread_value(snap, trade)
            if v is None:
                continue
            if v <= trade["tp_trigger"]:
                trade.update(status="tp_hit", exit_date=day.date(),
                             exit_reason="take_profit", exit_spread_val=round(v, 2))
                exited = True
                break
            if v >= trade["sl_trigger"]:
                trade.update(status="sl_hit", exit_date=day.date(),
                             exit_reason="premium_stop", exit_spread_val=round(v, 2))
                exited = True
                break

        if not exited:
            trade.update(status="unknown", exit_date=None,
                         exit_reason="no_exit_found", exit_spread_val=None)

        if trade["exit_spread_val"] is not None:
            _compute_pnl(trade)

        records.append(trade)

    print()
    return pd.DataFrame(records)
