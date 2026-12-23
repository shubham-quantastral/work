"""Run the VAH breakout backtest end-to-end and publish results to S3.

Results are written to a temporary directory and uploaded to S3 only —
nothing is kept on the local filesystem after the run.

Usage: python3 main.py
"""
import os
import sys
import tempfile
from urllib.parse import urlparse

import boto3
import pandas as pd

import config
from src import backtest, data_loader, report


def _parse_s3_path(s3_path: str):
    parsed = urlparse(s3_path)
    return parsed.netloc, parsed.path.lstrip("/")


def upload_to_s3(local_path: str, s3_dir: str):
    bucket, prefix = _parse_s3_path(s3_dir)
    key = f"{prefix}/{os.path.basename(local_path)}"
    boto3.client("s3").upload_file(local_path, bucket, key)
    print(f"  uploaded -> s3://{bucket}/{key}")


def main():
    symbols_df = pd.read_csv(os.path.join(os.path.dirname(__file__), "symbols.csv"))
    print(f"Universe: {len(symbols_df)} symbols")

    print("Running backtest (downloading S3 data, building profiles, simulating)...")
    equity_curve, trade_log, holdings, universe = backtest.run_backtest(symbols_df)
    print(f"  {len(trade_log)} closed trades, {len(holdings)} open positions, "
          f"{len(equity_curve)} trading days simulated")

    spy_daily = data_loader.load_daily("SPY")["close"]
    stats = report.compute_stats(equity_curve, trade_log, holdings, spy_daily)
    print(f"  CAGR {stats['cagr_pct']:.1f}% | Sharpe {stats['sharpe']:.2f} | "
          f"Max DD {stats['max_drawdown_pct']:.1f}% | Trades {stats['n_trades']}")

    result_dir = f"{config.S3_FEATURE_PATH.rstrip('/')}/result"
    print(f"Building outputs and uploading to {result_dir}/ ...")
    with tempfile.TemporaryDirectory() as tmp_dir:
        equity_curve_path = os.path.join(tmp_dir, "equity_curve.csv")
        trade_log_path = os.path.join(tmp_dir, "trade_log.csv")
        holdings_path = os.path.join(tmp_dir, "current_holdings.csv")
        report_path = os.path.join(tmp_dir, "report.pdf")

        equity_curve.to_csv(equity_curve_path)
        trade_log.to_csv(trade_log_path, index=False)
        holdings.to_csv(holdings_path, index=False)
        report.build_pdf_report(report_path, equity_curve, trade_log, holdings, stats, symbols_df)

        for path in [equity_curve_path, trade_log_path, holdings_path, report_path]:
            upload_to_s3(path, result_dir)

    print("Done.")


if __name__ == "__main__":
    sys.exit(main())
