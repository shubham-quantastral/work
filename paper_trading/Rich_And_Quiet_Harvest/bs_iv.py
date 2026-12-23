"""
Black-Scholes implied-volatility inversion for index options.

The live quotes server has no Greeks/IV field (only ltp/bid/ask -- see
TICK_DATA_FLOW.md in Option_Quiet_Day_Harvest), so today's ATM IV -- needed
for the Q1 vega gate -- is backed out from the live CE/PE premiums here.
This is a simplification (constant risk-free rate, no dividend/borrow term
structure); it only affects the gate's admission decision, not any P&L
calculation, so the precision bar is low. stdlib-only (no scipy dependency):
the normal CDF/PDF are implemented via math.erf.
"""

import math

_SQRT_2PI = math.sqrt(2.0 * math.pi)


def _norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _norm_pdf(x: float) -> float:
    return math.exp(-0.5 * x * x) / _SQRT_2PI


def bs_price(S: float, K: float, T: float, r: float, sigma: float, option_type: str) -> float:
    """European option price (index option, no dividend yield)."""
    if T <= 0 or sigma <= 0:
        intrinsic = (S - K) if option_type == "call" else (K - S)
        return max(intrinsic, 0.0)

    d1 = (math.log(S / K) + (r + 0.5 * sigma * sigma) * T) / (sigma * math.sqrt(T))
    d2 = d1 - sigma * math.sqrt(T)

    if option_type == "call":
        return S * _norm_cdf(d1) - K * math.exp(-r * T) * _norm_cdf(d2)
    return K * math.exp(-r * T) * _norm_cdf(-d2) - S * _norm_cdf(-d1)


def _vega(S: float, K: float, T: float, r: float, sigma: float) -> float:
    d1 = (math.log(S / K) + (r + 0.5 * sigma * sigma) * T) / (sigma * math.sqrt(T))
    return S * math.sqrt(T) * _norm_pdf(d1)


def implied_vol(
    price: float, S: float, K: float, T: float, r: float, option_type: str,
    tol: float = 1e-4, max_iter: int = 100,
) -> float | None:
    """
    Solve for sigma such that bs_price(S, K, T, r, sigma, option_type) == price.

    Returns None if inputs are invalid, price violates the no-arbitrage
    intrinsic-value bound, or the solver fails to converge.
    """
    if price is None or S is None or K is None or T is None:
        return None
    if T <= 0 or price <= 0 or S <= 0 or K <= 0:
        return None

    intrinsic = max((S - K) if option_type == "call" else (K - S), 0.0)
    if price < intrinsic - 1e-6:
        return None  # bad quote (violates no-arbitrage lower bound)

    sigma = 0.3
    for _ in range(max_iter):
        model_price = bs_price(S, K, T, r, sigma, option_type)
        diff = model_price - price
        if abs(diff) < tol:
            return sigma
        vega = _vega(S, K, T, r, sigma)
        if vega < 1e-8:
            break
        sigma -= diff / vega
        if sigma <= 0 or sigma > 5.0:
            break  # Newton stepped out of bounds -- fall back to bisection

    # Bisection fallback -- robust but slower, only reached if Newton
    # diverged (deep ITM/OTM quotes where vega is near zero).
    lo, hi = 1e-4, 5.0
    f_lo = bs_price(S, K, T, r, lo, option_type) - price
    f_hi = bs_price(S, K, T, r, hi, option_type) - price
    if f_lo * f_hi > 0:
        return None  # no sign change in [lo, hi] -- can't bracket a root

    for _ in range(200):
        mid = (lo + hi) / 2.0
        f_mid = bs_price(S, K, T, r, mid, option_type) - price
        if abs(f_mid) < tol:
            return mid
        if f_lo * f_mid <= 0:
            hi = mid
        else:
            lo, f_lo = mid, f_mid
    return (lo + hi) / 2.0


def atm_iv_from_quotes(
    spot: float, strike: float, call_ltp: float, put_ltp: float,
    T_years: float, r: float,
) -> float | None:
    """
    Average of call and put implied vol at one strike, from live LTPs.
    Returns None if either leg fails to invert (bad/stale quote).
    """
    call_iv = implied_vol(call_ltp, spot, strike, T_years, r, "call")
    put_iv = implied_vol(put_ltp, spot, strike, T_years, r, "put")
    if call_iv is None or put_iv is None:
        return None
    return (call_iv + put_iv) / 2.0
