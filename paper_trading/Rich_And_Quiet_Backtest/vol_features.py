"""
Q1 — Vega gate : is implied vol rich?
Q2 — Gamma gate: is the tape quiet?

All RV values are annualised (×√252).
All IV values are in decimal (e.g. 0.14 = 14%).
"""

import numpy as np
import pandas as pd

import config


# ── Realised volatility ───────────────────────────────────────────────────────

def compute_rv(daily_close: pd.Series, window: int) -> pd.Series:
    """
    Annualised realised volatility from daily log returns.

    daily_close : pd.Series indexed by date, values = closing price
    window      : rolling window in trading days
    returns     : pd.Series of annualised RV (decimal, e.g. 0.105 = 10.5%)
    """
    log_ret = np.log(daily_close / daily_close.shift(1))
    return log_ret.rolling(window).std() * np.sqrt(252)


# ── ATM implied volatility from chain snapshot ────────────────────────────────

def atm_iv(snapshot: pd.DataFrame, spot: float) -> float | None:
    """
    Average CALL_IV and PUT_IV at the strike nearest to spot.

    snapshot : rows from chain for a single timestamp (all strikes)
    spot     : current NIFTY price (UNDERLYING_PRICE)
    returns  : average ATM IV (decimal) or None if data missing / zero
    """
    if snapshot.empty:
        return None
    if not spot or np.isnan(spot) or spot <= 0:
        return None
    snap = snapshot.dropna(subset=["STRIKE_PRICE", "CALL_IV", "PUT_IV"]).copy()
    if snap.empty:
        return None
    snap["_dist"] = (snap["STRIKE_PRICE"] - spot).abs()
    if snap["_dist"].isna().all():
        return None
    atm = snap.loc[snap["_dist"].idxmin()]
    c_iv = float(atm["CALL_IV"])
    p_iv = float(atm["PUT_IV"])
    if c_iv <= 0 or p_iv <= 0:
        return None
    # Chain stores IV as a decimal (e.g. 0.14), not percentage
    return (c_iv + p_iv) / 2.0


# ── IV rank ───────────────────────────────────────────────────────────────────

def iv_rank(today_iv: float, iv_history: pd.Series) -> float:
    """
    Percentile rank of today_iv against the trailing lookback window.

    today_iv   : today's ATM IV (decimal)
    iv_history : pd.Series of past ATM IV values (most recent LAST)
    returns    : percentile (0–100); NaN if insufficient history
    """
    tail = iv_history.dropna().tail(config.IV_RANK_LOOKBACK)
    if len(tail) < 20:
        return np.nan
    return float((tail < today_iv).mean() * 100)


# ── Gate checks ───────────────────────────────────────────────────────────────

def vega_gate(vrp: float, rank: float) -> bool:
    """Q1: IV is expensive enough to sell premium."""
    if np.isnan(vrp) or np.isnan(rank):
        return False
    return vrp > config.VRP_MIN and rank >= config.IV_RANK_MIN


def gamma_gate(rv5: float, rv20: float) -> bool:
    """Q2: Short-term vol is below long-term vol — tape is quieting."""
    if np.isnan(rv5) or np.isnan(rv20):
        return False
    return rv5 < rv20
