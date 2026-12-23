"""
NSE premium-based F&O cost model (post-2024 rates).

For one option leg, 1 lot = LOT_SIZE units, premium P (in points):
  turnover  = P × LOT_SIZE
  brokerage = min(Rs20, 0.03% × turnover)
  STT       = 0.10% × turnover  on SELL leg only
  exchange  = 0.03503% × turnover
  SEBI      = 0.0001% × turnover
  stamp     = 0.003% × turnover  on BUY leg only
  GST       = 18% × (brokerage + exchange + SEBI)
  total_leg = brokerage + STT + exchange + SEBI + stamp + GST

Worked example — sell 1 lot @ P=60 (turnover 4,500):
  brokerage 20 + STT 4.50 + exchange 1.58 + SEBI 0.005 + GST ~3.88 ≈ Rs30
"""

import config


def leg_cost_rs(premium: float, side: str) -> float:
    """
    Cost in Rs for one option leg (1 lot).

    premium : option LTP in NIFTY index points
    side    : 'buy' or 'sell'
    """
    turnover  = premium * config.LOT_SIZE
    brokerage = min(config.BROKERAGE_FLAT, config.BROKERAGE_PCT * turnover)
    stt       = config.STT_PCT * turnover if side == "sell" else 0.0
    exchange  = config.EXCHANGE_PCT * turnover
    sebi      = config.SEBI_PCT * turnover
    stamp     = config.STAMP_PCT * turnover if side == "buy" else 0.0
    gst       = config.GST_PCT * (brokerage + exchange + sebi)
    return brokerage + stt + exchange + sebi + stamp + gst


def spread_round_trip_rs(p_short: float, p_hedge: float) -> float:
    """
    Full round-trip cost (entry + exit) for a 2-leg credit spread.

    Entry : sell short @ p_short  +  buy hedge @ p_hedge
    Exit  : buy back short        +  sell hedge
    Exit premiums are approximated as entry premiums (conservative).
    """
    entry = leg_cost_rs(p_short, "sell") + leg_cost_rs(p_hedge, "buy")
    exit_ = leg_cost_rs(p_short, "buy")  + leg_cost_rs(p_hedge, "sell")
    return entry + exit_


def iron_condor_round_trip_rs(p_put_short: float, p_put_hedge: float,
                               p_call_short: float, p_call_hedge: float) -> float:
    """Full round-trip cost for a 4-leg iron condor."""
    put_leg  = spread_round_trip_rs(p_put_short, p_put_hedge)
    call_leg = spread_round_trip_rs(p_call_short, p_call_hedge)
    return put_leg + call_leg


def cost_in_points(cost_rs: float) -> float:
    """Convert Rs cost to NIFTY index points (divide by lot size)."""
    return cost_rs / config.LOT_SIZE
