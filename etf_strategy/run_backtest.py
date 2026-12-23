"""Entry point: runs the ETF strategy backtest (full strategy + rotation-only), computes metrics,
generates the PDF report and saves everything locally under result/backtest/ (POLARIS layout).

    python download_data.py     # one-time data cache
    python run_backtest.py                                   # India ETF actual charges (default)
    python run_backtest.py --slippage-bps 5                  # + bid-ask spread / impact
    python run_backtest.py --cost-model flat                 # spec's flat 0.25% per side
"""
import argparse
import os
import warnings

import config
from backtest import BASE, load_inputs, market_regime, run_backtest
from metrics import compute_fees, compute_metrics
from report import generate_report

warnings.filterwarnings("ignore")

VARIANTS = [("etf_full_strategy", "Full Strategy (rotation + reversal)", True),
            ("etf_rotation_only", "Rotation Only", False)]

SPEC_REFERENCE = {
    "etf_full_strategy": "Rs1 -> 3.29 | CAGR 46.7% | MaxDD -28.1% | Sharpe 1.67 / 1.52 | 27 reversal trades | 31% days",
    "etf_rotation_only": "Rs1 -> 3.15 | CAGR 44.6% | MaxDD -37.5% | Sharpe 1.37 / 1.43 | 89 positions",
}


def tag_for(base_tag: str) -> str:
    tag = base_tag
    if config.COST_MODEL == "flat":
        tag += f"_flat{config.TRANSACTION_COST_BPS}bps"
    if config.SLIPPAGE_BPS:
        tag += f"_slip{config.SLIPPAGE_BPS:g}bps"
    if config.REVERSAL_POC_SOURCE != "5min":
        tag += "_reversal_poc_daily"
    return tag


def save_backtest_outputs(tag, title, equity_df, trade_log_df, orders_df, holdings_df, regime_df, metrics):
    out = os.path.join(BASE, config.BACKTEST_OUTPUT_FOLDER)
    os.makedirs(out, exist_ok=True)
    paths = {
        "equity": os.path.join(out, f"{tag}_{config.EQUITY_CURVE_FILENAME}"),
        "trade": os.path.join(out, f"{tag}_{config.TRADE_LOG_FILENAME}"),
        "orders": os.path.join(out, f"{tag}_{config.ORDERS_LOG_FILENAME}"),
        "holdings": os.path.join(out, f"{tag}_{config.CURRENT_HOLDINGS_FILENAME}"),
        "regime": os.path.join(out, f"{tag}_{config.REGIME_FILENAME}"),
        "report": os.path.join(out, f"{tag}_{config.REPORT_FILENAME}"),
    }
    equity_df.to_csv(paths["equity"])
    trade_log_df.to_csv(paths["trade"], index=False)
    orders_df.to_csv(paths["orders"], index=False)
    holdings_df.to_csv(paths["holdings"], index=False)
    regime_df.to_csv(paths["regime"], index_label="date")
    generate_report(paths["report"], equity_df, trade_log_df, metrics, title)
    for p in paths.values():
        print(f"[run_backtest] Saved locally: {p}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cost-model", choices=["india_etf", "flat"], default=config.COST_MODEL)
    ap.add_argument("--slippage-bps", type=float, default=config.SLIPPAGE_BPS)
    ap.add_argument("--reversal-poc", choices=["5min", "daily"], default=config.REVERSAL_POC_SOURCE)
    a = ap.parse_args()
    config.COST_MODEL, config.SLIPPAGE_BPS, config.REVERSAL_POC_SOURCE = a.cost_model, a.slippage_bps, a.reversal_poc
    print(f"[run_backtest] Cost model: {config.COST_MODEL}  slippage: {config.SLIPPAGE_BPS:g}bps")
    print("[run_backtest] Loading data (daily ETF OHLCV, 5-min POC, breadth constituents) ...")
    D = load_inputs(config.REVERSAL_POC_SOURCE)
    regime = market_regime(D)
    regime_out = regime.loc[config.BACKTEST_START_DATE:config.BACKTEST_END_DATE]

    for base_tag, title, with_rev in VARIANTS:
        tag = tag_for(base_tag)
        print(f"[run_backtest] Running backtest: {title} ...")
        equity_df, trade_log_df, orders_df, holdings_df = run_backtest(D, regime, with_reversal=with_rev)
        m = compute_metrics(equity_df, trade_log_df)
        m["total_fees_paid"] = compute_fees(orders_df)
        print(
            f"[run_backtest] {title}: Rs1 -> {m['growth_of_1']:.2f}  CAGR={m['cagr_calendar']:.1%}  "
            f"Sharpe={m['sharpe_oct23_dec24']:.2f} / {m['sharpe_jan25_end']:.2f}  MaxDD={m['max_drawdown_pct']:.1%}  "
            f"RotationPositions={m['rotation_positions']}  ReversalTrades={m['reversal_trades']}  "
            f"ReversalDays={m['pct_days_reversal']:.0%}  Fees={m['total_fees_paid']:,.0f}"
        )
        print(f"[run_backtest]   spec reference: {SPEC_REFERENCE[base_tag]}")
        print(f"[run_backtest]   current holdings: {len(holdings_df)} positions, "
              f"total allocation={holdings_df['allocation'].sum():.2f}%")
        save_backtest_outputs(tag, title, equity_df, trade_log_df, orders_df, holdings_df, regime_out, m)
    print("[run_backtest] Done.")


if __name__ == "__main__":
    main()
