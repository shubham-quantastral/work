"""Strategy A — Quiet-Day Harvest (gamma-gated 0-DTE iron condor)."""

from dataclasses import dataclass
from datetime import date
from typing import Optional

import numpy as np
import pandas as pd

import config
from costs import iron_condor_cost


def _round_strike(x: float) -> float:
    return round(x / config.STRIKE_STEP) * config.STRIKE_STEP


def _nearest_strike(spot: float, available: np.ndarray) -> float:
    idx = np.argmin(np.abs(available - spot))
    return float(available[idx])


def _get_ltp(chain_snap: pd.DataFrame, strike: float, col: str) -> Optional[float]:
    row = chain_snap[chain_snap["STRIKE_PRICE"] == strike]
    if row.empty:
        return None
    val = float(row.iloc[0][col])
    return val if val > 0 else None


@dataclass
class TradeResult:
    expiry:         date
    traded:         bool
    reason_skip:    str      = ""   # why we skipped
    spot_at_entry:  float    = 0.0
    atm_strike:     float    = 0.0
    opening_range:  float    = 0.0
    atm_straddle:   float    = 0.0
    gr:             float    = 0.0
    short_put_K:    float    = 0.0
    long_put_K:     float    = 0.0
    short_call_K:   float    = 0.0
    long_call_K:    float    = 0.0
    credit_pts:     float    = 0.0
    settle_val_pts: float    = 0.0
    cost_pts:       float    = 0.0
    pnl_pts:        float    = 0.0
    pnl_rs:         float    = 0.0


def run_strategy_a(expiry: date,
                   chain_day: pd.DataFrame,
                   futures_day: pd.DataFrame) -> TradeResult:
    """
    Evaluate Strategy A for one expiry day.
    chain_day  : chain rows filtered to the expiry date
    futures_day: futures rows filtered to the expiry date
    """
    result = TradeResult(expiry=expiry, traded=False)

    # ── 1. Opening range from futures (09:15–09:44) ──────────────────────────
    open_fut = futures_day[
        (futures_day["datetime"].dt.time >= pd.Timestamp(config.OPENING_START).time()) &
        (futures_day["datetime"].dt.time <= pd.Timestamp(config.OPENING_END).time())
    ]
    if open_fut.empty:
        result.reason_skip = "no_futures_opening_data"
        return result

    opening_range = float(open_fut["high"].max() - open_fut["low"].min())
    result.opening_range = opening_range

    # ── 2. ATM straddle at 09:45 ─────────────────────────────────────────────
    entry_ts = pd.Timestamp(expiry.strftime(f"%Y-%m-%d {config.ENTRY_TIME}"))
    chain_entry = chain_day[chain_day["DATETIME"] == entry_ts]
    if chain_entry.empty:
        result.reason_skip = "no_chain_at_entry"
        return result

    spot = float(chain_entry["UNDERLYING_PRICE"].iloc[0])
    result.spot_at_entry = spot

    strikes = chain_entry["STRIKE_PRICE"].values
    atm = _nearest_strike(spot, strikes)
    result.atm_strike = atm

    atm_call = _get_ltp(chain_entry, atm, "CALL_LTP")
    atm_put  = _get_ltp(chain_entry, atm, "PUT_LTP")
    if atm_call is None or atm_put is None:
        result.reason_skip = "zero_atm_ltp"
        return result

    atm_straddle = atm_call + atm_put
    result.atm_straddle = atm_straddle

    # ── 3. Gamma-ratio gate ──────────────────────────────────────────────────
    gr = opening_range / atm_straddle if atm_straddle > 0 else 999
    result.gr = gr
    if gr > config.GR_THRESHOLD:
        result.reason_skip = f"long_gamma_gr={gr:.3f}"
        return result

    # ── 4. Strike selection ──────────────────────────────────────────────────
    sp_K  = _round_strike(atm * (1 - config.SHORT_OFFSET))
    lp_K  = _round_strike(atm * (1 - config.WING_OFFSET))
    sc_K  = _round_strike(atm * (1 + config.SHORT_OFFSET))
    lc_K  = _round_strike(atm * (1 + config.WING_OFFSET))

    result.short_put_K  = sp_K
    result.long_put_K   = lp_K
    result.short_call_K = sc_K
    result.long_call_K  = lc_K

    # ── 5. Entry premiums ────────────────────────────────────────────────────
    p_sp = _get_ltp(chain_entry, sp_K, "PUT_LTP")
    p_lp = _get_ltp(chain_entry, lp_K, "PUT_LTP")
    p_sc = _get_ltp(chain_entry, sc_K, "CALL_LTP")
    p_lc = _get_ltp(chain_entry, lc_K, "CALL_LTP")

    if any(p is None for p in [p_sp, p_lp, p_sc, p_lc]):
        result.reason_skip = "missing_leg_premium_at_entry"
        return result

    credit = (p_sp - p_lp) + (p_sc - p_lc)
    result.credit_pts = credit

    # ── 6. Settlement at 15:20 ───────────────────────────────────────────────
    settle_ts = pd.Timestamp(expiry.strftime(f"%Y-%m-%d {config.SETTLE_TIME}"))
    chain_settle = chain_day[chain_day["DATETIME"] == settle_ts]

    # fallback: use last available bar if 15:20 is missing
    if chain_settle.empty:
        last_ts = chain_day["DATETIME"].max()
        chain_settle = chain_day[chain_day["DATETIME"] == last_ts]

    if chain_settle.empty:
        result.reason_skip = "no_chain_at_settle"
        return result

    S = float(chain_settle["UNDERLYING_PRICE"].iloc[0])
    w = sc_K - sp_K  # wing width (same on both sides by construction)

    put_spread_val  = (np.clip(sp_K - S, 0, w) - np.clip(lp_K - S, 0, w))
    call_spread_val = (np.clip(S - sc_K, 0, w) - np.clip(S - lc_K, 0, w))
    V = put_spread_val + call_spread_val
    result.settle_val_pts = V

    # ── 7. Costs & P&L ───────────────────────────────────────────────────────
    cost_pts = iron_condor_cost(p_sp, p_lp, p_sc, p_lc, config.LOT_SIZE)
    result.cost_pts = cost_pts

    pnl_pts = credit - V - cost_pts
    result.pnl_pts = pnl_pts
    result.pnl_rs  = pnl_pts * config.LOT_SIZE
    result.traded  = True

    return result
