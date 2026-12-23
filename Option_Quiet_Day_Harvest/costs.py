"""NSE premium-based F&O cost model (post-2024 rates)."""


def _leg_cost(premium: float, lot_size: int, is_sell: bool) -> float:
    """Cost in rupees for one option leg."""
    turnover  = premium * lot_size
    brokerage = min(20.0, 0.0003 * turnover)
    stt       = 0.001  * turnover if is_sell else 0.0
    exchange  = 0.0003503 * turnover
    sebi      = 0.000001  * turnover
    stamp     = 0.00003   * turnover if not is_sell else 0.0
    gst       = 0.18 * (brokerage + exchange + sebi)
    return brokerage + stt + exchange + sebi + stamp + gst


def iron_condor_cost(p_short_put: float, p_long_put: float,
                     p_short_call: float, p_long_call: float,
                     lot_size: int) -> float:
    """Total round-trip cost in points for a 4-leg iron condor."""
    rupees = (
        _leg_cost(p_short_put,  lot_size, is_sell=True)   # sell short put
        + _leg_cost(p_long_put,   lot_size, is_sell=False)  # buy  long  put
        + _leg_cost(p_short_call, lot_size, is_sell=True)   # sell short call
        + _leg_cost(p_long_call,  lot_size, is_sell=False)  # buy  long  call
    )
    return rupees / lot_size  # convert to points
