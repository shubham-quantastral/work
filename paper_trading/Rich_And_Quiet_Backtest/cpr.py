"""
Q3 — Directional bias and strike selection via weekly Central Pivot Range (CPR).

CPR is computed from LAST WEEK's H, L, C of the NIFTY futures/index:
    PP = (H + L + C) / 3          ← Pivot
    TC = (PP + H)  / 2            ← Top of CPR
    BC = (PP + L)  / 2            ← Bottom of CPR
    S1 = 2×PP − H                 ← Support 1  (put spread short strike)
    R1 = 2×PP − L                 ← Resistance 1 (call spread short strike)

Bias rules:
    spot > TC              → BULLISH  → bull-put spread at S1
    spot < BC + downtrend  → BEARISH  → bear-call spread at R1
    else                   → NEUTRAL  → iron condor (S1 put + R1 call)

Bearish confirmation requires: daily close < 50-DMA AND 50-DMA is falling.
"""

import numpy as np
import pandas as pd

import config


# ── Weekly OHLC ───────────────────────────────────────────────────────────────

def weekly_ohlc(daily_df: pd.DataFrame) -> pd.DataFrame:
    """
    Resample daily OHLCV to weekly bars ending on Friday.
    daily_df must have columns: open, high, low, close.
    """
    return daily_df.resample("W-FRI").agg(
        open=("open", "first"),
        high=("high", "max"),
        low=("low", "min"),
        close=("close", "last"),
    ).dropna()


# ── CPR computation ───────────────────────────────────────────────────────────

def compute_cpr(H: float, L: float, C: float) -> dict:
    """
    Compute CPR levels from a single weekly bar's high, low, close.

    Returns dict with keys: PP, TC, BC, S1, R1.
    """
    PP = (H + L + C) / 3
    TC = (PP + H) / 2
    BC = (PP + L) / 2
    S1 = 2 * PP - H
    R1 = 2 * PP - L
    return {"PP": PP, "TC": TC, "BC": BC, "S1": S1, "R1": R1}


# ── Directional bias ──────────────────────────────────────────────────────────

def directional_bias(spot: float, TC: float, BC: float,
                     close: float, ma50: float, ma50_slope: float) -> str:
    """
    Returns 'bullish', 'bearish', or 'neutral'.

    Bearish requires confirmation: close < ma50 AND ma50 slope < 0
    (i.e., 50-DMA is falling). Without confirmation, below-CPR is neutral.
    """
    if spot > TC:
        return "bullish"
    if spot < BC:
        confirmed_downtrend = (not np.isnan(ma50)) and (close < ma50) and (ma50_slope < 0)
        return "bearish" if confirmed_downtrend else "neutral"
    return "neutral"


# ── Strike rounding ───────────────────────────────────────────────────────────

def _round_strike(price: float) -> int:
    """Round to nearest valid NIFTY strike (multiples of STRIKE_STEP)."""
    step = config.STRIKE_STEP
    return int(round(price / step) * step)


# ── Strike selection ──────────────────────────────────────────────────────────

def select_strikes(bias: str, S1: float, R1: float, spot: float) -> dict:
    """
    Return strike details for the spread based on directional bias.

    bull_put    : sell put at S1, buy hedge ~1% below
    bear_call   : sell call at R1, buy hedge ~1% above
    iron_condor : bull-put at S1 + bear-call at R1
    """
    hedge_pct = config.HEDGE_PCT

    if bias == "bullish":
        short_k = _round_strike(S1)
        hedge_k = _round_strike(short_k * (1 - hedge_pct))
        return {
            "spread_type":       "bull_put",
            "short_strike":      short_k,
            "hedge_strike":      hedge_k,
            "call_short_strike": None,
            "call_hedge_strike": None,
            "width":             abs(short_k - hedge_k),
        }

    if bias == "bearish":
        short_k = _round_strike(R1)
        hedge_k = _round_strike(short_k * (1 + hedge_pct))
        return {
            "spread_type":       "bear_call",
            "short_strike":      short_k,
            "hedge_strike":      hedge_k,
            "call_short_strike": None,
            "call_hedge_strike": None,
            "width":             abs(hedge_k - short_k),
        }

    # neutral → iron condor
    put_short  = _round_strike(S1)
    put_hedge  = _round_strike(put_short * (1 - hedge_pct))
    call_short = _round_strike(R1)
    call_hedge = _round_strike(call_short * (1 + hedge_pct))
    return {
        "spread_type":       "iron_condor",
        "short_strike":      put_short,
        "hedge_strike":      put_hedge,
        "call_short_strike": call_short,
        "call_hedge_strike": call_hedge,
        "width":             abs(put_short - put_hedge),
    }
