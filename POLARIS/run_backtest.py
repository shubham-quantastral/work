import os
import warnings

from dotenv import load_dotenv

import config
from backtest import run_backtest
from dataset import load_dataset, universe_tag
from metrics import compute_benchmark_stats, compute_fees, compute_metrics, compute_turnover
from report import generate_report
from s3_utils import export_file_to_s3, export_to_s3_csv, get_s3_client, split_s3_uri

warnings.filterwarnings("ignore")


def save_backtest_outputs(equity_df, trade_log_df, orders_log_df, current_holdings_df,
                          rebalance_holdings_df, rebalance_universe_df, metrics: dict) -> None:
    tag = universe_tag()
    equity_filename = f"{tag}_{config.EQUITY_CURVE_FILENAME}"
    trade_filename = f"{tag}_{config.TRADE_LOG_FILENAME}"
    orders_filename = f"{tag}_{config.ORDERS_LOG_FILENAME}"
    holdings_filename = f"{tag}_{config.CURRENT_HOLDINGS_FILENAME}"
    rebal_holdings_filename = f"{tag}_{config.REBALANCE_HOLDINGS_FILENAME}"
    rebal_universe_filename = f"{tag}_{config.REBALANCE_UNIVERSE_FILENAME}"
    report_filename = f"{tag}_{config.REPORT_FILENAME}"

    local_dir = config.BACKTEST_OUTPUT_FOLDER
    # Report generation needs a real file path regardless of SAVE_FILE_LOCALLY (S3 upload reads it back).
    os.makedirs(local_dir, exist_ok=True)

    equity_path = os.path.join(local_dir, equity_filename)
    trade_path = os.path.join(local_dir, trade_filename)
    orders_path = os.path.join(local_dir, orders_filename)
    holdings_path = os.path.join(local_dir, holdings_filename)
    rebal_holdings_path = os.path.join(local_dir, rebal_holdings_filename)
    rebal_universe_path = os.path.join(local_dir, rebal_universe_filename)
    report_path = os.path.join(local_dir, report_filename)

    equity_df.to_csv(equity_path)
    trade_log_df.to_csv(trade_path, index=False)
    orders_log_df.to_csv(orders_path, index=False)
    current_holdings_df.to_csv(holdings_path, index=False)
    rebalance_holdings_df.to_csv(rebal_holdings_path, index=False)
    rebalance_universe_df.to_csv(rebal_universe_path, index=False)
    generate_report(report_path, equity_df, trade_log_df, metrics)

    if config.SAVE_FILE_LOCALLY:
        print(f"[run_backtest] Saved locally: {equity_path}")
        print(f"[run_backtest] Saved locally: {trade_path}")
        print(f"[run_backtest] Saved locally: {orders_path}")
        print(f"[run_backtest] Saved locally: {holdings_path}")
        print(f"[run_backtest] Saved locally: {rebal_holdings_path}")
        print(f"[run_backtest] Saved locally: {rebal_universe_path}")
        print(f"[run_backtest] Saved locally: {report_path}")

    s3_client = get_s3_client()
    bucket, prefix = split_s3_uri(config.S3_PATH_TO_SAVE)
    backtest_prefix = f"{prefix.rstrip('/')}/backtest"

    export_to_s3_csv(s3_client, bucket, equity_df.reset_index(), f"{backtest_prefix}/{equity_filename}")
    export_to_s3_csv(s3_client, bucket, trade_log_df, f"{backtest_prefix}/{trade_filename}")
    export_to_s3_csv(s3_client, bucket, orders_log_df, f"{backtest_prefix}/{orders_filename}")
    export_to_s3_csv(s3_client, bucket, current_holdings_df, f"{backtest_prefix}/{holdings_filename}")
    export_to_s3_csv(s3_client, bucket, rebalance_holdings_df, f"{backtest_prefix}/{rebal_holdings_filename}")
    export_to_s3_csv(s3_client, bucket, rebalance_universe_df, f"{backtest_prefix}/{rebal_universe_filename}")
    export_file_to_s3(s3_client, bucket, report_path, f"{backtest_prefix}/{report_filename}")

    if not config.SAVE_FILE_LOCALLY:
        for path in (equity_path, trade_path, orders_path, holdings_path, rebal_holdings_path,
                     rebal_universe_path, report_path):
            os.remove(path)
        if not os.listdir(local_dir):
            os.rmdir(local_dir)


def main():
    load_dotenv()

    print("[run_backtest] Loading dataset (universe, OHLC, RS_ratio, RS_score) ...")
    dataset = load_dataset()

    print("[run_backtest] Running backtest ...")
    (equity_df, trade_log_df, orders_log_df, current_holdings_df,
     rebalance_holdings_df, rebalance_universe_df) = run_backtest(dataset)

    metrics = compute_metrics(equity_df, trade_log_df)
    metrics["total_fees_paid"] = compute_fees(orders_log_df)
    metrics.update(compute_benchmark_stats(equity_df, config.OOS_START_DATE))
    metrics.update(compute_turnover(orders_log_df, equity_df, config.HEDGE_SYMBOL))

    print(
        f"[run_backtest] CAGR={metrics['cagr']:.1%}  Sharpe={metrics['sharpe']:.2f}  "
        f"MaxDD={metrics['max_drawdown_pct']:.1%}  Trades={metrics['total_trades']}  "
        f"WinRate={metrics['win_rate']:.1%}  Fees={metrics['total_fees_paid']:,.0f}"
    )
    print(
        f"[run_backtest] DownBeta={metrics['down_beta']:.2f}  IS Sharpe={metrics['is_sharpe']:.2f}  "
        f"OOS Sharpe (>= {config.OOS_START_DATE})={metrics['oos_sharpe']:.2f}  "
        f"Turnover/rebalance={metrics['turnover_per_rebalance']:.2f}x  "
        f"CostDrag={metrics['annual_cost_drag']:.2%}/yr  "
        f"GateSwitches={metrics['gate_switches']} ({metrics['gate_switches_per_year']:.1f}/yr)"
    )

    stocks = current_holdings_df[current_holdings_df["sleeve"] != "hedge"]
    total_allocation = stocks["allocation"].sum() if not stocks.empty else 0.0
    by_sleeve = stocks.groupby("sleeve")["allocation"].agg(["count", "sum"]).round(2).to_dict("index")
    last = equity_df.iloc[-1]
    print(f"[run_backtest] Current holdings: {len(stocks)} stocks {by_sleeve}, "
          f"total stock allocation={total_allocation:.2f}%  |  MBE score={last['mbe_score']:.2f} "
          f"gate={last['exposure']:.1f}x  hedge notional={last['hedge_notional']:,.0f}  "
          f"net exposure={last['net_exposure']:.1%}")
    if total_allocation > 100.0:
        print(f"[run_backtest] WARNING: total allocation exceeds 100% ({total_allocation:.2f}%) "
              f"-- implies negative cash at the final date, check equity_curve 'cash' column")

    save_backtest_outputs(equity_df, trade_log_df, orders_log_df, current_holdings_df,
                          rebalance_holdings_df, rebalance_universe_df, metrics)
    print("[run_backtest] Done.")


if __name__ == "__main__":
    main()
