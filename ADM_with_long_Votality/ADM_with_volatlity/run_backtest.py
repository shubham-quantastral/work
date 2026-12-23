"""
Command-line interface for running the backtest
Usage: python run_backtest.py --config config.json
"""

import argparse
import json
import sys
from backtest import DataLoader, Backtester
import logging

logger = logging.getLogger(__name__)


def load_config(config_file: str) -> dict:
    """Load configuration from JSON file"""
    try:
        with open(config_file, 'r') as f:
            config = json.load(f)
        return config
    except FileNotFoundError:
        logger.error(f"Configuration file not found: {config_file}")
        sys.exit(1)
    except json.JSONDecodeError:
        logger.error(f"Invalid JSON in configuration file: {config_file}")
        sys.exit(1)


def validate_config(config: dict) -> bool:
    """Validate configuration parameters"""
    required_fields = [
        's3_bucket', 's3_etf_prefix', 's3_eq_prefix', 's3_constituent_prefix',
        'initial_capital', 'n_etf', 'n_eq_per_etf', 'rebalance_days',
        'stop_loss_pct', 'start_date'
    ]

    for field in required_fields:
        if field not in config:
            logger.error(f"Missing required configuration field: {field}")
            return False

    if config['initial_capital'] <= 0:
        logger.error("initial_capital must be positive")
        return False

    if config['n_etf'] <= 0 or config['n_eq_per_etf'] <= 0:
        logger.error("n_etf and n_eq_per_etf must be positive")
        return False

    if not (0 < config['stop_loss_pct'] < 1):
        logger.error("stop_loss_pct must be between 0 and 1")
        return False

    if 'slippage_pct' in config and not (0 <= config['slippage_pct'] < 1):
        logger.error("slippage_pct must be between 0 and 1")
        return False

    return True


def main():
    parser = argparse.ArgumentParser(
        description='Run stock backtesting system',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog='''
Examples:
  python run_backtest.py --config config.json
  python run_backtest.py --config config.json --start 2024-01-01 --end 2024-12-31
  python run_backtest.py --config config.json --capital 2000000 --n-etf 10
        '''
    )

    parser.add_argument(
        '--config',
        type=str,
        default='config.json',
        help='Path to configuration JSON file (default: config.json)'
    )

    parser.add_argument(
        '--start',
        type=str,
        help='Backtest start date (YYYY-MM-DD), overrides config'
    )

    parser.add_argument(
        '--end',
        type=str,
        help='Backtest end date (YYYY-MM-DD), overrides config'
    )

    parser.add_argument(
        '--capital',
        type=float,
        help='Initial capital, overrides config'
    )

    parser.add_argument(
        '--n-etf',
        type=int,
        help='Number of top ETFs to select, overrides config'
    )

    parser.add_argument(
        '--n-eq',
        type=int,
        help='Number of EQ stocks per ETF, overrides config'
    )

    parser.add_argument(
        '--rebalance-days',
        type=int,
        help='Days between rebalancing, overrides config'
    )

    parser.add_argument(
        '--stop-loss',
        type=float,
        help='Stop loss percentage (e.g., 0.10 for 10%), overrides config'
    )

    parser.add_argument(
        '--slippage',
        type=float,
        help='Slippage percentage (e.g., 0.001 for 0.1%), overrides config'
    )

    parser.add_argument(
        '--trailing-stop',
        type=float,
        help='Trailing stop loss percentage (e.g., 0.10 for 10%), overrides config'
    )

    parser.add_argument(
        '--use-fixed-stop',
        action='store_true',
        help='Enable fixed stop loss'
    )

    parser.add_argument(
        '--no-fixed-stop',
        action='store_true',
        help='Disable fixed stop loss even if configured'
    )

    parser.add_argument(
        '--use-trailing-stop',
        action='store_true',
        help='Enable trailing stop loss (requires --trailing-stop or config value)'
    )

    parser.add_argument(
        '--no-trailing-stop',
        action='store_true',
        help='Disable trailing stop loss even if configured'
    )

    parser.add_argument(
        '--max-portfolio-drawdown',
        type=float,
        help='Maximum portfolio drawdown before liquidation (e.g., 0.20 for 20%), overrides config'
    )

    parser.add_argument(
        '--partial-exit-fixed-stop',
        action='store_true',
        help='Enable partial exit on fixed stop loss'
    )

    parser.add_argument(
        '--no-partial-exit-fixed-stop',
        action='store_true',
        help='Disable partial exit on fixed stop loss'
    )

    parser.add_argument(
        '--partial-exit-trailing-stop',
        action='store_true',
        help='Enable partial exit on trailing stop loss'
    )

    parser.add_argument(
        '--no-partial-exit-trailing-stop',
        action='store_true',
        help='Disable partial exit on trailing stop loss'
    )

    parser.add_argument(
        '--fixed-stop-exit-pct',
        type=float,
        help='Percentage to exit on fixed stop loss (e.g., 0.50 for 50%), overrides config'
    )

    parser.add_argument(
        '--trailing-stop-exit-pct',
        type=float,
        help='Percentage to exit on trailing stop loss (e.g., 0.50 for 50%), overrides config'
    )

    parser.add_argument(
        '--verbose',
        action='store_true',
        help='Enable verbose logging'
    )

    args = parser.parse_args()

    # Set logging level
    if args.verbose:
        logging.getLogger().setLevel(logging.DEBUG)

    # Load configuration
    config = load_config(args.config)

    # Override with command-line arguments
    if args.start:
        config['start_date'] = args.start
    if args.end:
        config['end_date'] = args.end
    if args.capital:
        config['initial_capital'] = args.capital
    if args.n_etf:
        config['n_etf'] = args.n_etf
    if args.n_eq:
        config['n_eq_per_etf'] = args.n_eq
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
    if args.max_portfolio_drawdown:
        config['max_portfolio_drawdown'] = args.max_portfolio_drawdown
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

    # Validate configuration
    if not validate_config(config):
        sys.exit(1)

    # Display configuration
    print("\n" + "="*60)
    print("BACKTEST CONFIGURATION")
    print("="*60)
    for key, value in config.items():
        print(f"{key:20s}: {value}")
    print("="*60 + "\n")

    try:
        # Load data
        logger.info("Initializing data loader...")
        data_loader = DataLoader(
            s3_bucket=config['s3_bucket'],
            s3_etf_prefix=config['s3_etf_prefix'],
            s3_eq_prefix=config['s3_eq_prefix'],
            s3_constituent_prefix=config['s3_constituent_prefix'],
        )
        data_loader.load_data()

        # Initialize backtester
        logger.info("Initializing backtester...")
        backtester = Backtester(
            data_loader=data_loader,
            initial_capital=config['initial_capital'],
            n_etf=config['n_etf'],
            n_eq_per_etf=config['n_eq_per_etf'],
            rebalance_days=config['rebalance_days'],
            stop_loss_pct=config['stop_loss_pct'],
            use_fixed_stop=config.get('use_fixed_stop', True),
            slippage_pct=config.get('slippage_pct', 0.001),
            use_trailing_stop=config.get('use_trailing_stop', False),
            trailing_stop_pct=config.get('trailing_stop_pct'),
            max_portfolio_drawdown=config.get('max_portfolio_drawdown'),
            partial_exit_on_fixed_stop=config.get('partial_exit_on_fixed_stop', False),
            partial_exit_on_trailing_stop=config.get('partial_exit_on_trailing_stop', False),
            fixed_stop_exit_pct=config.get('fixed_stop_exit_pct', 0.50),
            trailing_stop_exit_pct=config.get('trailing_stop_exit_pct', 0.50),
            low_vol_realloc_count=config.get('low_vol_realloc_count', 2)
        )

        # Run backtest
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
