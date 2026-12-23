"""Supertrend version (hourly core Supertrend exit) at 1.0x / 1.3x / 1.5x leverage via MTF, all charges included:
  - trading cost: Rs260 per Rs10L bought + sold (round trip) -> 1.3 bps per side
  - MTF interest: Rs40 per lakh borrowed per calendar day
Writes result/backtest/leverage_comparison.csv and one equity curve per leverage. Local only (no S3 upload).

    python3 run_leverage.py
    python3 run_leverage.py --levels 1.0 1.3 1.5 2.0
"""
import argparse
import os
import warnings

import pandas as pd
from dotenv import load_dotenv

import config
from backtest import load_inputs, run_backtest
from metrics import compute_metrics

warnings.filterwarnings("ignore")

ROUND_TRIP_COST_PER_10L = 260


def main():
    load_dotenv(config.ENV_FILE)
    ap = argparse.ArgumentParser()
    ap.add_argument("--levels", type=float, nargs="+", default=[1.0, 1.3, 1.5])
    a = ap.parse_args()

    config.COST_MODEL = "flat"
    config.TRANSACTION_COST_BPS = ROUND_TRIP_COST_PER_10L / 1_000_000 * 10_000 / 2   # 1.3 bps per side
    config.SLIPPAGE_BPS = 0
    D = load_inputs()
    out = config.BACKTEST_OUTPUT_FOLDER
    os.makedirs(out, exist_ok=True)

    rows = []
    for lev in a.levels:
        config.LEVERAGE = lev
        eq, tr, od, _, _ = run_backtest(D)
        m = compute_metrics(eq, tr, od)
        eq.reset_index().to_csv(os.path.join(out, f"leverage_{lev:g}x_equity_curve.csv"), index=False)
        rows.append({
            "leverage": f"{lev:g}x",
            "position_size_on_10L": f"{lev * 10:g}L",
            "start": eq.index[0].date(), "end": eq.index[-1].date(),
            "final_value": round(eq["portfolio_value"].iat[-1]),
            "net_profit": round(eq["portfolio_value"].iat[-1] - config.CAPITAL),
            "total_return_pct": round(100 * m["total_return"], 1),
            "cagr_pct": round(100 * m["cagr"], 1),
            "sharpe": round(m["sharpe"], 2),
            "max_dd_pct": round(100 * m["max_drawdown_pct"], 1),
            "max_dd_rupees": round(m["max_drawdown_rupees"]),
            "return_over_mdd": round(m["return_over_mdd"], 2),
            "trades": m["total_trades"],
            "trading_cost": round(m["total_fees_paid"]),
            "mtf_interest": round(eq["mtf_interest_cum"].iat[-1]),
            "total_charges": round(m["total_fees_paid"] + eq["mtf_interest_cum"].iat[-1]),
            "avg_borrowed": round(eq["borrowed"].mean()),
            "days_borrowed_pct": round(100 * (eq["borrowed"] > 1000).mean(), 1),
            "max_borrowed": round(eq["borrowed"].max()),
        })
    res = pd.DataFrame(rows)
    res.to_csv(os.path.join(out, "leverage_comparison.csv"), index=False)
    with pd.option_context("display.width", 250, "display.max_columns", 50):
        print(res.set_index("leverage").T.to_string())


if __name__ == "__main__":
    main()
