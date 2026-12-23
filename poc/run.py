"""Entrypoint: load data -> backtest -> metrics -> report -> save (local + S3).

    python run.py
"""
import datetime as dt
import json
import os
import warnings

import pandas as pd
from dotenv import load_dotenv

import config
from backtest import run_backtest
from data_loader import build_panels, load_ohlcv, load_universe_symbols
from metrics import compute_metrics, yearly_returns
from report import generate_report
from rs import compute_rs_panel
from s3_io import read_symbol_ohlcv, save_df_to_s3, save_text_to_s3

warnings.filterwarnings("ignore")


def _save(df_or_none, filename, is_index=False):
    """Write a DataFrame locally (if enabled) and to S3."""
    if df_or_none is None:
        return
    df = df_or_none.reset_index() if is_index else df_or_none
    if config.SAVE_FILE_LOCALLY:
        os.makedirs(config.LOCAL_OUTPUT_FOLDER, exist_ok=True)
        df.to_csv(os.path.join(config.LOCAL_OUTPUT_FOLDER, filename), index=False)
    save_df_to_s3(df, f"{config.S3_PATH_TO_SAVE.rstrip('/')}/{filename}", index=False)


def main():
    load_dotenv()
    t0 = dt.datetime.now()

    symbols = load_universe_symbols()
    ohlcv, missing = load_ohlcv(symbols)
    if not ohlcv:
        raise SystemExit("no OHLCV data loaded for any universe symbol")

    bench_df = read_symbol_ohlcv(config.BENCHMARK_SYMBOL, config.S3_SOURCE_FILE_PATH)
    if bench_df is None:
        raise SystemExit(f"benchmark {config.BENCHMARK_SYMBOL} not found in {config.S3_SOURCE_FILE_PATH}")
    bench_df = bench_df[bench_df["date"] >= pd.Timestamp(config.CALCULATION_START_DATE)]
    benchmark_close = bench_df.set_index("date")["close"]

    panels, all_dates = build_panels(ohlcv)
    rs_panel = compute_rs_panel(panels["close"].ffill(), benchmark_close)

    print(f"[run] backtesting {len(ohlcv)} symbols over "
          f"{config.BACKTEST_START_DATE} -> {config.BACKTEST_END_DATE or all_dates.max().date()}")
    res = run_backtest(ohlcv, panels, all_dates, rs_panel, benchmark_close)

    equity_df = res["equity_df"]
    metrics = compute_metrics(equity_df, res["trades_df"], res["bench_equity"])
    print(f"[run] CAGR={metrics['cagr']:.1%}  Sharpe={metrics['sharpe']:.2f}  "
          f"MaxDD={metrics['max_drawdown']:.1%}  Trades={metrics['num_trades']}  "
          f"WinRate={metrics['win_rate']:.1%}")

    # -------- outputs --------
    _save(equity_df, config.EQUITY_CURVE_FILENAME, is_index=True)
    _save(res["trades_df"], config.TRADE_LOG_FILENAME)
    _save(res["orders_df"], config.ORDERS_LOG_FILENAME)
    _save(res["signals_df"], config.SIGNALS_LOG_FILENAME)
    _save(res["levels_long"], config.LEVELS_FILENAME)
    _save(res["current_holdings"], config.CURRENT_HOLDINGS_FILENAME)
    _save(yearly_returns(equity_df["equity"].astype(float)), "yearly_returns.csv")

    bench_out = None
    if res["bench_equity"] is not None:
        bench_out = res["bench_equity"].rename("benchmark_equity").to_frame()
    _save(bench_out, "benchmark_equity.csv", is_index=True)

    os.makedirs(config.LOCAL_OUTPUT_FOLDER, exist_ok=True)
    report_path = os.path.join(config.LOCAL_OUTPUT_FOLDER, config.REPORT_FILENAME)
    generate_report(report_path, equity_df, res["trades_df"], metrics,
                    bench_equity=res["bench_equity"], signals_df=res["signals_df"])
    with open(report_path, "rb") as fh:
        from s3_io import save_bytes_to_s3
        save_bytes_to_s3(fh.read(), f"{config.S3_PATH_TO_SAVE.rstrip('/')}/{config.REPORT_FILENAME}")

    manifest = {
        "run_at": t0.isoformat(timespec="seconds"),
        "elapsed_sec": round((dt.datetime.now() - t0).total_seconds(), 1),
        "config": {k: getattr(config, k) for k in dir(config)
                   if k.isupper() and isinstance(getattr(config, k), (int, float, str, bool, type(None)))},
        "universe_requested": symbols,
        "universe_loaded": sorted(ohlcv.keys()),
        "universe_missing": missing,
        "metrics": metrics,
    }
    manifest_json = json.dumps(manifest, indent=2, default=str)
    if config.SAVE_FILE_LOCALLY:
        with open(os.path.join(config.LOCAL_OUTPUT_FOLDER, config.RUN_MANIFEST_FILENAME), "w") as fh:
            fh.write(manifest_json)
        with open(os.path.join(config.LOCAL_OUTPUT_FOLDER, config.METRICS_FILENAME), "w") as fh:
            fh.write(json.dumps(metrics, indent=2, default=str))
    save_text_to_s3(manifest_json, f"{config.S3_PATH_TO_SAVE.rstrip('/')}/{config.RUN_MANIFEST_FILENAME}")
    save_text_to_s3(json.dumps(metrics, indent=2, default=str),
                    f"{config.S3_PATH_TO_SAVE.rstrip('/')}/{config.METRICS_FILENAME}")

    print(f"[run] done in {manifest['elapsed_sec']}s. outputs -> {config.S3_PATH_TO_SAVE}")


if __name__ == "__main__":
    main()
