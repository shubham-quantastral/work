"""CLI entrypoint: read score/close/turnover pivots + market breadth from
S3 (usa_feature_calc's output), filter the universe to the top
TOP_N_UNIVERSE names by 20MA turnover, run the backtest, and build the
report.

Never touches raw OHLC or per-symbol scratch files -- everything it needs
was already computed by usa_feature_calc/run_feature_calc.py and written to
config.S3_FEATURE_PATH.
"""
import logging
import time

from strategy import config, s3_io
from strategy.backtest_engine import run_backtest_engine
from strategy.report import build_report

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s [%(name)s] %(message)s")
log = logging.getLogger("sentinel.strategy.run")


def _feature_path(filename):
    return s3_io.join_key(config.S3_FEATURE_PATH, config.FEATURE_CALCULATION_FOLDER, filename)


def main():
    t0 = time.time()

    log.info("Reading feature data from %s ...", config.S3_FEATURE_PATH)
    score_pivot = s3_io.read_parquet_from_s3(_feature_path(config.SCORE_PIVOT_FILENAME))
    close_pivot = s3_io.read_parquet_from_s3(_feature_path(config.CLOSE_PIVOT_FILENAME))
    turnover_pivot = s3_io.read_parquet_from_s3(_feature_path(config.TURNOVER_PIVOT_FILENAME))
    mbe_breadth = s3_io.read_parquet_from_s3(_feature_path(config.MBE_BREADTH_FILENAME))
    log.info("Feature data loaded: %d symbols, %d dates (%.1fs)",
              len(score_pivot), score_pivot.shape[1], time.time() - t0)

    log.info("Running backtest engine (top %d by turnover, top %d holdings)...",
              config.TOP_N_UNIVERSE, config.TOP_N_HOLDINGS)
    orders_df, trades_df, equity_df, holdings_df = run_backtest_engine(
        score_pivot, close_pivot, turnover_pivot, mbe_breadth
    )
    log.info(
        "Backtest done: %d orders, %d closed trades, final NAV %.2f (%.1fs)",
        len(orders_df), len(trades_df), equity_df["nav"].iloc[-1], time.time() - t0,
    )

    log.info("Building report...")
    report_uri = build_report(equity_df, trades_df, holdings_df)
    log.info("Report saved to %s", report_uri)

    log.info("Done in %.1fs", time.time() - t0)


if __name__ == "__main__":
    main()
