"""
Rich & Quiet — Strategy B Backtest Orchestrator

Run:
    python main.py                    # uses dates from config.py
    python main.py 2024-01-01 2024-06-30   # override start/end

Outputs (all saved to S3 under S3_PATH_PREFIX/<run_timestamp>/):
    signals.csv    — Q1/Q2/Q3 calculations for every trading day
    trade_log.csv  — one row per executed trade with P&L
    report.pdf     — performance charts and metrics
"""

import os
import sys
from datetime import datetime

import pandas as pd
from dotenv import load_dotenv

load_dotenv()

import config
import data as D
import signals as SIG
import trade_manager as TM
import report as RPT


# ── CLI date override ─────────────────────────────────────────────────────────

if len(sys.argv) == 3:
    config.START_DATE = sys.argv[1]
    config.END_DATE   = sys.argv[2]


def main():
    run_ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_prefix = f"{config.S3_PATH_PREFIX}/{run_ts}"

    _banner(run_ts)

    # ── Step 1: Load daily futures data ──────────────────────────────────────
    _step(1, "Loading daily futures data from S3")
    start_year = int(config.START_DATE[:4]) - 1   # one extra year for RV lookback
    end_year   = int(config.END_DATE[:4])
    daily_df   = D.load_daily_futures(start_year, end_year)
    print(f"  {len(daily_df)} daily bars  "
          f"({daily_df.index[0].date()} → {daily_df.index[-1].date()})")

    # ── Step 2: List chain expiry files ──────────────────────────────────────
    _step(2, "Listing option chain files from S3")
    all_expiries = D.list_chain_expiries()
    # Keep only files that could be relevant (signal lookback + full period)
    lb_start   = pd.Timestamp(config.START_DATE) - pd.Timedelta(days=200)
    expiries   = [e for e in all_expiries if pd.Timestamp(e) >= lb_start]
    print(f"  {len(expiries)} chain files in scope "
          f"({expiries[0].date()} → {expiries[-1].date()})")

    # ── Step 3: Build ATM IV history (needed for IV rank) ────────────────────
    _step(3, "Building ATM IV history (one-time load of all chains)")
    iv_history = SIG.build_atm_iv_history(expiries, lb_start)
    print(f"  {len(iv_history)} daily ATM-IV data points")

    # ── Step 4: Generate signals ──────────────────────────────────────────────
    _step(4, "Generating daily signals (Q1 + Q2 + Q3)")
    signals_df = SIG.build_signals(daily_df, expiries, iv_history)
    total_sigs   = len(signals_df)
    tradeable    = int(signals_df["trade_signal"].sum())
    q1_rate      = signals_df["q1_pass"].mean() * 100
    q2_rate      = signals_df["q2_pass"].mean() * 100
    print(f"  {total_sigs} signal dates | Q1 pass {q1_rate:.1f}% | "
          f"Q2 pass {q2_rate:.1f}% | {tradeable} tradeable")

    sig_key = f"{out_prefix}/signals.csv"
    D.upload_s3(signals_df.to_csv(index=False).encode(), sig_key, "text/csv")

    if tradeable == 0:
        print("\n  No tradeable signals in the period. Check gate thresholds.")
        return

    # ── Step 5: Simulate trades ───────────────────────────────────────────────
    _step(5, f"Simulating {tradeable} trades")
    trade_log = TM.run_trades(signals_df, daily_df)
    closed    = trade_log[trade_log["pnl_rs"].notna()]
    wins      = int((closed["pnl_rs"] > 0).sum())
    total_pnl = closed["pnl_rs"].sum()
    print(f"  {len(closed)} completed | win rate {wins}/{len(closed)} "
          f"({wins/len(closed)*100:.1f}%) | total P&L ₹{total_pnl:,.0f}")

    tl_key = f"{out_prefix}/trade_log.csv"
    D.upload_s3(trade_log.to_csv(index=False).encode(), tl_key, "text/csv")

    # ── Step 6: Build PDF report ──────────────────────────────────────────────
    _step(6, "Building PDF report")
    pdf_bytes = RPT.build_report(trade_log, signals_df)
    rpt_key   = f"{out_prefix}/report.pdf"
    D.upload_s3(pdf_bytes, rpt_key, "application/pdf")

    # ── Done ──────────────────────────────────────────────────────────────────
    print(f"\n{'─'*60}")
    print(f"  Results at  s3://{config.S3_BUCKET}/{out_prefix}/")
    print(f"{'─'*60}\n")


def _banner(run_ts: str):
    print(f"\n{'═'*60}")
    print(f"  Rich & Quiet — Strategy B Backtest")
    print(f"  Run   : {run_ts}")
    print(f"  Period: {config.START_DATE}  →  {config.END_DATE}")
    print(f"  Lot   : {config.LOT_SIZE}  |  DTE: {config.DTE_TARGET}")
    print(f"{'═'*60}\n")


def _step(n: int, desc: str):
    print(f"\n[{n}/6] {desc}...")


if __name__ == "__main__":
    main()
