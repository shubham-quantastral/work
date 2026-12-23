"""
Command-line interface for running the backtest
Usage: python run_backtest.py
"""

import argparse
import sys
import glob
import os
from backtest import DataLoader, Backtester
from config import config as base_config
import logging

logger = logging.getLogger(__name__)


def validate_config(config: dict) -> bool:
    """Validate configuration parameters"""
    required_fields = [
        's3_bucket', 'S3_SOURCE_FILE_PATH',
        'initial_capital', 'n_index', 'rebalance_days',
        'stop_loss_pct', 'start_date'
    ]

    for field in required_fields:
        if field not in config:
            logger.error(f"Missing required configuration field: {field}")
            return False

    if config['initial_capital'] <= 0:
        logger.error("initial_capital must be positive")
        return False

    if config['n_index'] <= 0:
        logger.error("n_index must be positive")
        return False

    if not (0 < config['stop_loss_pct'] < 1):
        logger.error("stop_loss_pct must be between 0 and 1")
        return False

    if 'slippage_pct' in config and not (0 <= config['slippage_pct'] < 1):
        logger.error("slippage_pct must be between 0 and 1")
        return False

    return True


def clear_logs():
    logs_dir = os.path.join(os.path.dirname(__file__), '..', 'logs')
    for f in glob.glob(os.path.join(logs_dir, '*')):
        os.remove(f)


def main():
    clear_logs()
    parser = argparse.ArgumentParser(
        description='Run index backtesting system',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog='''
Examples:
  python run_backtest.py
  python run_backtest.py --start 2024-01-01 --end 2024-12-31
  python run_backtest.py --capital 2000000 --n-index 10
        '''
    )

    parser.add_argument('--start', type=str, help='Backtest start date (YYYY-MM-DD), overrides config')
    parser.add_argument('--end', type=str, help='Backtest end date (YYYY-MM-DD), overrides config')
    parser.add_argument('--capital', type=float, help='Initial capital, overrides config')
    parser.add_argument('--n-index', type=int, help='Number of top indices to select, overrides config')
    parser.add_argument('--rebalance-days', type=int, help='Days between rebalancing, overrides config')
    parser.add_argument('--stop-loss', type=float, help='Stop loss percentage (e.g., 0.10 for 10%%), overrides config')
    parser.add_argument('--slippage', type=float, help='Slippage percentage (e.g., 0.001 for 0.1%%), overrides config')
    parser.add_argument('--trailing-stop', type=float, help='Trailing stop loss percentage, overrides config')
    parser.add_argument('--use-fixed-stop', action='store_true', help='Enable fixed stop loss')
    parser.add_argument('--no-fixed-stop', action='store_true', help='Disable fixed stop loss')
    parser.add_argument('--use-trailing-stop', action='store_true', help='Enable trailing stop loss')
    parser.add_argument('--no-trailing-stop', action='store_true', help='Disable trailing stop loss')
    parser.add_argument('--partial-exit-fixed-stop', action='store_true', help='Enable partial exit on fixed stop loss')
    parser.add_argument('--no-partial-exit-fixed-stop', action='store_true', help='Disable partial exit on fixed stop loss')
    parser.add_argument('--partial-exit-trailing-stop', action='store_true', help='Enable partial exit on trailing stop loss')
    parser.add_argument('--no-partial-exit-trailing-stop', action='store_true', help='Disable partial exit on trailing stop loss')
    parser.add_argument('--fixed-stop-exit-pct', type=float, help='Percentage to exit on fixed stop loss')
    parser.add_argument('--trailing-stop-exit-pct', type=float, help='Percentage to exit on trailing stop loss')
    parser.add_argument('--cash-reserve-pct', type=float, help='Cash reserve percentage to maintain (e.g., 0.30 for 30%%), overrides config')
    parser.add_argument('--use-exhaustion-exit', action='store_true', help='Enable exhaustion-based dynamic stop loss')
    parser.add_argument('--no-exhaustion-exit', action='store_true', help='Disable exhaustion-based dynamic stop loss')
    parser.add_argument('--exhaustion-threshold', type=float, help='Exhaustion score threshold to activate dynamic SL (default 3.0)')
    parser.add_argument('--exhaustion-seg-a-pct', type=float, help='Pct of position to exit at MA10 (default 0.20)')
    parser.add_argument('--exhaustion-seg-b-pct', type=float, help='Pct of position to exit at MA25 (default 0.20)')
    parser.add_argument('--verbose', action='store_true', help='Enable verbose logging')

    args = parser.parse_args()

    if args.verbose:
        logging.getLogger().setLevel(logging.DEBUG)

    config = dict(base_config)

    # Override with command-line arguments
    if args.start:
        config['start_date'] = args.start
    if args.end:
        config['end_date'] = args.end
    if args.capital:
        config['initial_capital'] = args.capital
    if args.n_index:
        config['n_index'] = args.n_index
    if args.rebalance_days:
        config['rebalance_days'] = args.rebalance_days
    if args.stop_loss:
        config['stop_loss_pct'] = args.stop_loss
    if args.slippage:
        config['slippage_pct'] = args.slippage
    if args.trailing_stop:
        config['trailing_stop_pct'] = args.trailing_stop
    if args.use_fixed_stop:
        config['use_fixed_stop'] = True
    if args.no_fixed_stop:
        config['use_fixed_stop'] = False
    if args.use_trailing_stop:
        config['use_trailing_stop'] = True
    if args.no_trailing_stop:
        config['use_trailing_stop'] = False
    if args.partial_exit_fixed_stop:
        config['partial_exit_on_fixed_stop'] = True
    if args.no_partial_exit_fixed_stop:
        config['partial_exit_on_fixed_stop'] = False
    if args.partial_exit_trailing_stop:
        config['partial_exit_on_trailing_stop'] = True
    if args.no_partial_exit_trailing_stop:
        config['partial_exit_on_trailing_stop'] = False
    if args.fixed_stop_exit_pct:
        config['fixed_stop_exit_pct'] = args.fixed_stop_exit_pct
    if args.trailing_stop_exit_pct:
        config['trailing_stop_exit_pct'] = args.trailing_stop_exit_pct
    if args.cash_reserve_pct is not None:
        config['cash_reserve_pct'] = args.cash_reserve_pct
    if args.use_exhaustion_exit:
        config['use_exhaustion_exit'] = True
    if args.no_exhaustion_exit:
        config['use_exhaustion_exit'] = False
    if args.exhaustion_threshold:
        config['exhaustion_threshold'] = args.exhaustion_threshold
    if args.exhaustion_seg_a_pct:
        config['exhaustion_seg_a_pct'] = args.exhaustion_seg_a_pct
    if args.exhaustion_seg_b_pct:
        config['exhaustion_seg_b_pct'] = args.exhaustion_seg_b_pct

    if not validate_config(config):
        sys.exit(1)

    # Display configuration
    print("\n" + "="*60)
    print("BACKTEST CONFIGURATION")
    print("="*60)
    for key, value in config.items():
        print(f"{key:30s}: {value}")
    print("="*60 + "\n")

    try:
        logger.info("Initializing data loader...")
        data_loader = DataLoader(
            s3_bucket=config['s3_bucket'],
            s3_index_prefix=config['S3_SOURCE_FILE_PATH'],
            index_list_path=config.get('SYMBOL_REFERANCE_FILE', 'index_list.csv'),
            s3_pair_corr_path=config.get('S3_PAIR_CORRELATION_FILE_PATH'),
        )
        data_loader.load_data()

        logger.info("Initializing backtester...")
        backtester = Backtester(
            data_loader=data_loader,
            initial_capital=config['initial_capital'],
            n_index=config['n_index'],
            rebalance_days=config['rebalance_days'],
            stop_loss_pct=config['stop_loss_pct'],
            use_fixed_stop=config.get('use_fixed_stop', True),
            slippage_pct=config.get('slippage_pct', 0.001),
            use_trailing_stop=config.get('use_trailing_stop', False),
            trailing_stop_pct=config.get('trailing_stop_pct'),
            partial_exit_on_fixed_stop=config.get('partial_exit_on_fixed_stop', False),
            partial_exit_on_trailing_stop=config.get('partial_exit_on_trailing_stop', False),
            fixed_stop_exit_pct=config.get('fixed_stop_exit_pct', 0.50),
            trailing_stop_exit_pct=config.get('trailing_stop_exit_pct', 0.50),
            cash_reserve_pct=config.get('cash_reserve_pct', 0.0),
            n_realloc_targets=config.get('n_realloc_targets', 5),
            min_realloc_candidates=config.get('min_realloc_candidates', 3),
            max_realloc_weight=config.get('max_realloc_weight', 0.25),
            portfolio_trailing_stop_pct=config.get('portfolio_trailing_stop_pct', 0.10),
            portfolio_stop_sell_pct=config.get('portfolio_stop_sell_pct', 0.50),
            use_exhaustion_exit=config.get('use_exhaustion_exit', True),
            exhaustion_threshold=config.get('exhaustion_threshold', 3.0),
            exhaustion_seg_a_pct=config.get('exhaustion_seg_a_pct', 0.20),
            exhaustion_seg_b_pct=config.get('exhaustion_seg_b_pct', 0.20),
            use_range_filter=config.get('use_range_filter', False),
            range_filter_column=config.get('range_filter_column', 'range_con_31'),
            realloc_corr_threshold=config.get('realloc_corr_threshold', 0.5),
            s3_aux_path=config.get('S3_AUX_FILE_PATH'),
            min_invested_pct=config.get('min_invested_pct', 1.0),
        )

        backtester.run(
            start_date=config['start_date'],
            end_date=config.get('end_date')
        )

        logger.info("\nBacktest completed successfully!")
        logger.info("Check the following output files:")
        logger.info("  - daily_pnl.csv")
        logger.info("  - current_holdings.csv")
        logger.info("  - closed_trades.csv")
        logger.info("  - backtest.log")

    except Exception as e:
        logger.error(f"Backtest failed: {str(e)}", exc_info=True)
        sys.exit(1)


if __name__ == "__main__":
    main()
