"""NSE premium-based F&O cost model (post-2024 rates).

Ported from Option_Quiet_Day_Harvest/costs.py so live paper P&L matches the
backtested engine.
"""


def _leg_cost(premium: float, lot_size: int, is_sell: bool) -> float:
    """Cost in rupees for one option leg."""
    turnover  = premium * lot_size
    brokerage = min(20.0, 0.0003 * turnover)
    stt       = 0.001    * turnover if is_sell else 0.0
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


def iron_condor_exit_cost(p_short_put: float, p_long_put: float,
                           p_short_call: float, p_long_call: float,
                           lot_size: int) -> float:
    """Cost in points to close a 4-leg iron condor before expiry -- mirror
    image of iron_condor_cost's entry fills (short legs bought to close,
    long legs sold to close)."""
    rupees = (
        _leg_cost(p_short_put,  lot_size, is_sell=False)  # buy to close short put
        + _leg_cost(p_long_put,   lot_size, is_sell=True)   # sell to close long put
        + _leg_cost(p_short_call, lot_size, is_sell=False)  # buy to close short call
        + _leg_cost(p_long_call,  lot_size, is_sell=True)   # sell to close long call
    )
    return rupees / lot_size  # convert to points


def spread_cost(p_short: float, p_long: float, lot_size: int) -> float:
    """Entry cost in points for one vertical credit spread (one side of the
    condor): sell the short, buy the wing."""
    rupees = (
        _leg_cost(p_short, lot_size, is_sell=True)    # sell short
        + _leg_cost(p_long, lot_size, is_sell=False)  # buy  wing
    )
    return rupees / lot_size  # convert to points


def spread_exit_cost(p_short: float, p_long: float, lot_size: int) -> float:
    """Cost in points to close one vertical credit spread -- short bought to
    close, wing sold to close."""
    rupees = (
        _leg_cost(p_short, lot_size, is_sell=False)  # buy to close short
        + _leg_cost(p_long, lot_size, is_sell=True)  # sell to close wing
    )
    return rupees / lot_size  # convert to points
