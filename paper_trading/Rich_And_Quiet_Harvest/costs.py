"""NSE premium-based F&O cost model (post-2024 rates), in points.

Ported from Option_Quiet_Day_Harvest/costs.py, generalized to 2-leg credit
spreads (bull-put / bear-call) as well as 4-leg iron condors, and split into
entry/exit so a live exit can be costed off the REAL exit premiums (unlike
the backtest's Rich_and_Quiet/costs.py, which approximates exit cost with
entry premiums since it has no live fills to read).

For one option leg, 1 lot = lot_size units, premium P (in points):
  turnover  = P x lot_size
  brokerage = min(Rs20, 0.03% x turnover)
  STT       = 0.10% x turnover   on SELL leg only (post-2024)
  exchange  = 0.03503% x turnover
  SEBI      = 0.0001% x turnover
  stamp     = 0.003% x turnover  on BUY leg only
  GST       = 18% x (brokerage + exchange + SEBI)
"""


def _leg_cost_rs(premium: float, lot_size: int, is_sell: bool) -> float:
    """Cost in rupees for one option leg (1 lot)."""
    turnover = premium * lot_size
    brokerage = min(20.0, 0.0003 * turnover)
    stt = 0.001 * turnover if is_sell else 0.0
    exchange = 0.0003503 * turnover
    sebi = 0.000001 * turnover
    stamp = 0.00003 * turnover if not is_sell else 0.0
    gst = 0.18 * (brokerage + exchange + sebi)
    return brokerage + stt + exchange + sebi + stamp + gst


def _leg_cost_pts(premium: float, lot_size: int, is_sell: bool) -> float:
    return _leg_cost_rs(premium, lot_size, is_sell) / lot_size


def spread_entry_cost_pts(p_short: float, p_hedge: float, lot_size: int) -> float:
    """Entry cost (points) for a 2-leg credit spread: sell short, buy hedge."""
    return _leg_cost_pts(p_short, lot_size, is_sell=True) + _leg_cost_pts(p_hedge, lot_size, is_sell=False)


def spread_exit_cost_pts(p_short: float, p_hedge: float, lot_size: int) -> float:
    """Exit cost (points) for a 2-leg credit spread: buy back short, sell hedge."""
    return _leg_cost_pts(p_short, lot_size, is_sell=False) + _leg_cost_pts(p_hedge, lot_size, is_sell=True)


def iron_condor_entry_cost_pts(
    p_put_short: float, p_put_hedge: float, p_call_short: float, p_call_hedge: float, lot_size: int
) -> float:
    """Entry cost (points) for a 4-leg iron condor."""
    return spread_entry_cost_pts(p_put_short, p_put_hedge, lot_size) + spread_entry_cost_pts(
        p_call_short, p_call_hedge, lot_size
    )


def iron_condor_exit_cost_pts(
    p_put_short: float, p_put_hedge: float, p_call_short: float, p_call_hedge: float, lot_size: int
) -> float:
    """Exit cost (points) for a 4-leg iron condor."""
    return spread_exit_cost_pts(p_put_short, p_put_hedge, lot_size) + spread_exit_cost_pts(
        p_call_short, p_call_hedge, lot_size
    )
