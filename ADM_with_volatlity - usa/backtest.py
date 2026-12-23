"""
Stock Backtesting System
ETF/Stock Selection Strategy with Gradual Entry and Stop Loss
"""

import pandas as pd
import numpy as np
from datetime import datetime, timedelta
from pathlib import Path
import logging
from typing import Dict, List, Tuple
import json
import os

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('backtest.log'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)


class DataLoader:
    """Load and manage stock data"""

    REQUIRED_COLS = ['date', 'open', 'high', 'low', 'close',
                     'final_ranking', 'zscore_final_ranking',
                     'volatility_30', 'traded_value_90d']

    def __init__(self, etf_folder: str, s3_bucket: str = None,
                 s3_prefix: str = None, cache_dir: str = '.cache'):
        self.etf_folder = Path(etf_folder)
        self.s3_bucket = s3_bucket
        self.s3_prefix = s3_prefix.rstrip('/') if s3_prefix else None
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(exist_ok=True)
        self.etf_data = {}

    def load_data(self):
        """Load from S3 if configured, otherwise load local files"""
        if self.s3_bucket and self.s3_prefix:
            self._load_from_s3()
        else:
            logger.info("Loading stock data from local files...")
            self._load_local_files()
        logger.info(f"Loaded {len(self.etf_data)} stocks")

    def _get_s3_client(self):
        """Create S3 client using .env credentials"""
        from dotenv import load_dotenv
        import boto3
        load_dotenv()
        return boto3.client(
            's3',
            aws_access_key_id=os.getenv('AWS_ACCESS_KEY_ID'),
            aws_secret_access_key=os.getenv('AWS_SECRET_ACCESS_KEY'),
            region_name=os.getenv('AWS_DEFAULT_REGION', 'ap-south-1')
        )

    def _get_valid_symbols(self):
        """Get set of 1x leverage symbols from us_etf_list.csv"""
        etf_list_path = Path('us_etf_list.csv')
        if not etf_list_path.exists():
            logger.warning("us_etf_list.csv not found, loading all symbols")
            return None

        df = pd.read_csv(etf_list_path)
        df_1x = df[df['leverage'] == '1x']
        symbols = set(df_1x['all_symbols'].dropna().unique())
        logger.info(f"Filtered to {len(symbols)} symbols with 1x leverage")
        return symbols

    def _load_from_s3(self):
        """Load CSV files directly from S3 into memory (with parquet cache)"""
        import io
        s3 = self._get_s3_client()
        valid_symbols = self._get_valid_symbols()

        logger.info(f"Loading from s3://{self.s3_bucket}/{self.s3_prefix}/")

        # Collect all valid S3 keys
        paginator = s3.get_paginator('list_objects_v2')
        s3_files = []
        skipped = 0

        for page in paginator.paginate(Bucket=self.s3_bucket, Prefix=self.s3_prefix + '/'):
            for obj in page.get('Contents', []):
                key = obj['Key']
                if not key.endswith('.csv'):
                    continue
                symbol = key.split('/')[-1].replace('.csv', '')
                if valid_symbols and symbol not in valid_symbols:
                    skipped += 1
                    continue
                s3_files.append((symbol, key, obj['LastModified']))

        total = len(s3_files)
        logger.info(f"Found {total} valid files on S3, {skipped} skipped (non-1x leverage)")

        loaded = 0
        failed = 0
        for symbol, key, s3_mtime in s3_files:
            try:
                cache_file = self.cache_dir / f"s3_{symbol}.parquet"

                # Use parquet cache if fresh
                if cache_file.exists():
                    cache_mtime = datetime.fromtimestamp(cache_file.stat().st_mtime)
                    if cache_mtime >= s3_mtime.replace(tzinfo=None):
                        self.etf_data[symbol] = pd.read_parquet(cache_file)
                        loaded += 1
                        if loaded % 100 == 0:
                            logger.info(f"Loaded {loaded}/{total} files...")
                        continue

                # Read CSV from S3 directly into memory
                obj = s3.get_object(Bucket=self.s3_bucket, Key=key)
                df = pd.read_csv(io.BytesIO(obj['Body'].read()), usecols=self.REQUIRED_COLS)
                df['date'] = pd.to_datetime(df['date'])
                df = df.sort_values('date')

                # Cache as parquet
                df.to_parquet(cache_file, index=False)

                self.etf_data[symbol] = df
                loaded += 1
                if loaded % 100 == 0:
                    logger.info(f"Loaded {loaded}/{total} files...")
            except Exception as e:
                failed += 1
                logger.error(f"Error loading {symbol} from S3: {e}")

        logger.info(f"S3 loading complete: {loaded} loaded, {failed} failed, {total} total")

    def _load_cached_or_file(self, file_path: Path) -> pd.DataFrame:
        """Load from parquet cache if fresh, otherwise load csv/xlsx and cache it"""
        cache_file = self.cache_dir / f"{file_path.parent.name}_{file_path.stem}.parquet"

        if cache_file.exists() and cache_file.stat().st_mtime >= file_path.stat().st_mtime:
            return pd.read_parquet(cache_file)

        if file_path.suffix == '.csv':
            df = pd.read_csv(file_path, usecols=self.REQUIRED_COLS)
        else:
            df = pd.read_excel(file_path, usecols=self.REQUIRED_COLS)

        df['date'] = pd.to_datetime(df['date'])
        df = df.sort_values('date')
        df.to_parquet(cache_file, index=False)
        return df

    def _load_local_files(self):
        """Load all stock data files from local folder (csv or xlsx)"""
        all_files = sorted(self.etf_folder.glob("*.csv")) + sorted(self.etf_folder.glob("*.xlsx"))
        total = len(all_files)
        loaded = 0
        failed = 0
        for file in all_files:
            try:
                stock_name = file.stem
                if stock_name in self.etf_data:
                    continue
                self.etf_data[stock_name] = self._load_cached_or_file(file)
                loaded += 1
                if loaded % 100 == 0:
                    logger.info(f"Loaded {loaded}/{total} files...")
            except Exception as e:
                failed += 1
                logger.error(f"Error loading file {file}: {e}")
        logger.info(f"Loading complete: {loaded} loaded, {failed} failed, {total} total files")

    def get_data_for_date(self, stock_name: str, date: pd.Timestamp, stock_type: str = 'etf'):
        """Get stock data for a specific date"""
        if stock_name not in self.etf_data:
            return None

        df = self.etf_data[stock_name]
        mask = df['date'] == date

        if mask.any():
            return df[mask].iloc[0]
        return None

    def get_available_dates(self):
        """Get all unique trading dates across all stocks"""
        all_dates = set()

        for df in self.etf_data.values():
            all_dates.update(df['date'].unique())

        return sorted(list(all_dates))


class Position:
    """Represents a stock position"""
    _next_trade_id = 1

    def __init__(self, stock_name: str, entry_date: pd.Timestamp,
                 entry_price: float, quantity: float, stage: int,
                 source_etfs: str = ''):
        self.trade_id = Position._next_trade_id
        Position._next_trade_id += 1
        self.stock_name = stock_name
        self.entry_date = entry_date
        self.entry_price = entry_price
        self.quantity = quantity
        self.stage = stage  # 1, 2, or 3 for the three buying stages
        self.total_invested = entry_price * quantity
        self.source_etfs = source_etfs
        self.exit_date = None
        self.exit_price = None
        self.pnl = 0
        self.close_reason = None
        # Trailing stop loss tracking
        self.highest_price = entry_price
        self.trailing_stop_price = None

    def update_pnl(self, current_price: float):
        """Update unrealized PnL and track highest price for trailing stop"""
        self.pnl = (current_price - self.entry_price) * self.quantity
        # Update highest price seen
        if current_price > self.highest_price:
            self.highest_price = current_price

    def close_position(self, exit_date: pd.Timestamp, exit_price: float, reason: str = ''):
        """Close the position"""
        self.exit_date = exit_date
        self.exit_price = exit_price
        self.pnl = (exit_price - self.entry_price) * self.quantity
        self.close_reason = reason


class PositionManager:
    """Manage all open and closed positions"""

    def __init__(self, initial_capital: float, slippage_pct: float = 0.001):
        self.initial_capital = initial_capital
        self.available_cash = initial_capital
        self.open_positions: Dict[str, List[Position]] = {}
        self.closed_positions: List[Position] = []
        self.pending_buys = []  # Stocks to buy in stages
        self.slippage_pct = slippage_pct  # Slippage percentage (default 0.1%)

    def add_pending_buy(self, stock_name: str, date: pd.Timestamp,
                        weight: int = 1, source_etfs: str = ''):
        """Add stock to pending buy list for staged entry"""
        self.pending_buys.append({
            'stock_name': stock_name,
            'date_added': date,
            'stages_completed': 0,
            'weight': weight,
            'last_buy_date': None,
            'source_etfs': source_etfs
        })

    def execute_buy(self, stock_name: str, date: pd.Timestamp,
                    price: float, allocation_pct: float):
        """Execute a buy order with slippage"""
        investment = self.available_cash * allocation_pct

        if investment <= 0:
            logger.warning(f"Insufficient cash to buy {stock_name}")
            return False

        # Apply slippage - buyer pays more
        execution_price = price * (1 + self.slippage_pct)
        quantity = investment / execution_price
        stage = self._get_current_stage(stock_name)

        position = Position(stock_name, date, execution_price, quantity, stage)

        if stock_name not in self.open_positions:
            self.open_positions[stock_name] = []

        self.open_positions[stock_name].append(position)
        self.available_cash -= investment

        logger.info(f"BUY: {stock_name} | Stage {stage} | Qty: {quantity:.2f} | "
                   f"Price: {price:.2f} | Execution: {execution_price:.2f} | "
                   f"Slippage: {self.slippage_pct*100:.3f}% | Investment: {investment:.2f}")

        return True

    def execute_buy_amount(self, stock_name: str, date: pd.Timestamp,
                           price: float, amount: float, source_etfs: str = ''):
        """Execute a buy order for a fixed dollar amount with slippage"""
        amount = min(amount, self.available_cash)
        if amount <= 0:
            logger.warning(f"Insufficient cash to buy {stock_name}")
            return False

        execution_price = price * (1 + self.slippage_pct)
        quantity = amount / execution_price
        stage = self._get_current_stage(stock_name)

        position = Position(stock_name, date, execution_price, quantity, stage, source_etfs)

        if stock_name not in self.open_positions:
            self.open_positions[stock_name] = []

        self.open_positions[stock_name].append(position)
        self.available_cash -= amount

        logger.info(f"BUY: {stock_name} | Stage {stage} | Qty: {quantity:.2f} | "
                   f"Price: {price:.2f} | Execution: {execution_price:.2f} | "
                   f"Slippage: {self.slippage_pct*100:.3f}% | Amount: {amount:.2f}")

        return True

    def _get_current_stage(self, stock_name: str) -> int:
        """Get current buying stage for a stock"""
        for pending in self.pending_buys:
            if pending['stock_name'] == stock_name:
                return pending['stages_completed'] + 1
        return 1

    def update_pending_stage(self, stock_name: str):
        """Update stage after successful buy"""
        for pending in self.pending_buys:
            if pending['stock_name'] == stock_name:
                pending['stages_completed'] += 1
                if pending['stages_completed'] >= 3:
                    self.pending_buys.remove(pending)
                break

    def check_stop_loss(self, stock_name: str, current_price: float,
                       stop_loss_pct: float = 0.10) -> bool:
        """Check if stop loss is hit based on weighted avg entry price"""
        if stock_name not in self.open_positions:
            return False

        positions = self.open_positions[stock_name]
        total_qty = sum(pos.quantity for pos in positions)
        if total_qty <= 0:
            return False

        avg_entry = sum(pos.entry_price * pos.quantity for pos in positions) / total_qty
        drawdown = (avg_entry - current_price) / avg_entry
        return drawdown >= stop_loss_pct

    def check_trailing_stop_loss(self, stock_name: str, current_price: float,
                                 trailing_stop_pct: float = 0.10) -> bool:
        """Check if trailing stop loss is hit.

        Trailing stop tracks the highest price reached and triggers when price
        falls by trailing_stop_pct from that high.

        Args:
            stock_name: Name of the stock
            current_price: Current market price
            trailing_stop_pct: Percentage drop from highest price to trigger (e.g., 0.10 for 10%)

        Returns:
            True if trailing stop is hit, False otherwise
        """
        if stock_name not in self.open_positions:
            return False

        positions = self.open_positions[stock_name]
        if not positions:
            return False

        # Calculate weighted average highest price across all positions
        total_qty = sum(pos.quantity for pos in positions)
        if total_qty <= 0:
            return False

        avg_highest_price = sum(pos.highest_price * pos.quantity for pos in positions) / total_qty

        # Calculate trailing stop price
        trailing_stop_price = avg_highest_price * (1 - trailing_stop_pct)

        # Update trailing stop price for all positions (for logging/tracking)
        for pos in positions:
            pos.trailing_stop_price = trailing_stop_price

        # Check if current price has fallen below trailing stop
        if current_price <= trailing_stop_price:
            logger.info(f"TRAILING STOP TRIGGERED: {stock_name} | "
                       f"Current: {current_price:.2f} | "
                       f"Highest: {avg_highest_price:.2f} | "
                       f"Trailing Stop: {trailing_stop_price:.2f} | "
                       f"Drop: {((avg_highest_price - current_price) / avg_highest_price * 100):.2f}%")
            return True

        return False

    def close_all_positions(self, stock_name: str, exit_date: pd.Timestamp,
                           exit_price: float, reason: str = ''):
        """Close all positions for a stock with slippage"""
        if stock_name not in self.open_positions:
            return

        positions = self.open_positions[stock_name]

        # Apply slippage - seller receives less
        execution_price = exit_price * (1 - self.slippage_pct)

        for pos in positions:
            pos.close_position(exit_date, execution_price, reason)
            self.available_cash += pos.quantity * execution_price
            self.closed_positions.append(pos)

            logger.info(f"SELL: {stock_name} | Stage {pos.stage} | Qty: {pos.quantity:.2f} | "
                       f"Entry: {pos.entry_price:.2f} | Exit: {exit_price:.2f} | "
                       f"Execution: {execution_price:.2f} | Slippage: {self.slippage_pct*100:.3f}% | "
                       f"PnL: {pos.pnl:.2f}")

        del self.open_positions[stock_name]

        # Remove from pending buys if exists
        self.pending_buys = [p for p in self.pending_buys
                            if p['stock_name'] != stock_name]

    def get_total_quantity(self, stock_name: str) -> float:
        """Get total quantity held for a stock"""
        if stock_name not in self.open_positions:
            return 0.0
        return sum(pos.quantity for pos in self.open_positions[stock_name])

    def close_partial_position(self, stock_name: str, quantity_to_sell: float,
                               exit_date: pd.Timestamp, exit_price: float, reason: str = ''):
        """Close partial position (sell specific quantity) with slippage"""
        if stock_name not in self.open_positions:
            return

        positions = self.open_positions[stock_name]
        remaining_to_sell = quantity_to_sell

        # Apply slippage - seller receives less
        execution_price = exit_price * (1 - self.slippage_pct)

        # Sell positions in FIFO order
        positions_to_remove = []

        for i, pos in enumerate(positions):
            if remaining_to_sell <= 0:
                break

            if pos.quantity <= remaining_to_sell:
                # Close entire position
                pos.close_position(exit_date, execution_price, reason)
                self.available_cash += pos.quantity * execution_price
                self.closed_positions.append(pos)
                remaining_to_sell -= pos.quantity
                positions_to_remove.append(i)

                logger.info(f"SELL (Partial Rebalance): {stock_name} | Stage {pos.stage} | "
                           f"Qty: {pos.quantity:.2f} | Entry: {pos.entry_price:.2f} | "
                           f"Exit: {exit_price:.2f} | Execution: {execution_price:.2f} | "
                           f"Slippage: {self.slippage_pct*100:.3f}% | PnL: {pos.pnl:.2f}")
            else:
                # Partially close this position
                sell_qty = remaining_to_sell
                keep_qty = pos.quantity - sell_qty

                # Create a new position for the sold part
                sold_pos = Position(pos.stock_name, pos.entry_date, pos.entry_price,
                                   sell_qty, pos.stage)
                sold_pos.close_position(exit_date, execution_price, reason)
                self.available_cash += sell_qty * execution_price
                self.closed_positions.append(sold_pos)

                # Update original position to keep only remaining quantity
                pos.quantity = keep_qty
                pos.total_invested = pos.entry_price * keep_qty
                remaining_to_sell = 0

                logger.info(f"SELL (Partial Rebalance): {stock_name} | Stage {pos.stage} | "
                           f"Qty: {sell_qty:.2f}/{sell_qty+keep_qty:.2f} | "
                           f"Entry: {pos.entry_price:.2f} | Exit: {exit_price:.2f} | "
                           f"Execution: {execution_price:.2f} | Slippage: {self.slippage_pct*100:.3f}% | "
                           f"PnL: {sold_pos.pnl:.2f}")

        # Remove fully closed positions
        for i in reversed(positions_to_remove):
            positions.pop(i)

        # If no positions left, remove the stock from open_positions
        if not positions:
            del self.open_positions[stock_name]

    def get_portfolio_value(self, data_loader: DataLoader, date: pd.Timestamp) -> float:
        """Calculate total portfolio value"""
        total_value = self.available_cash

        for stock_name, positions in self.open_positions.items():
            stock_data = data_loader.get_data_for_date(stock_name, date, 'eq')

            if stock_data is not None:
                current_price = stock_data['close']
                for pos in positions:
                    pos.update_pnl(current_price)
                    total_value += pos.quantity * current_price
            else:
                # Use entry price if no data available
                for pos in positions:
                    total_value += pos.quantity * pos.entry_price

        return total_value

    def get_holdings_summary(self, date: pd.Timestamp = None) -> pd.DataFrame:
        """Get current holdings summary"""
        holdings = []

        for stock_name, positions in self.open_positions.items():
            total_qty = sum(p.quantity for p in positions)
            avg_entry = sum(p.entry_price * p.quantity for p in positions) / total_qty
            total_invested = sum(p.total_invested for p in positions)
            total_pnl = sum(p.pnl for p in positions)
            source_etfs = positions[0].source_etfs if positions else ''

            holdings.append({
                'date': date,
                'stock': stock_name,
                'quantity': total_qty,
                'avg_entry_price': avg_entry,
                'invested': total_invested,
                'unrealized_pnl': total_pnl,
                'source_etfs': source_etfs
            })

        return pd.DataFrame(holdings)


class Backtester:
    """Main backtesting engine"""

    def __init__(self, data_loader: DataLoader, initial_capital: float,
                 n_etf: int, rebalance_days: int = 30,
                 stop_loss_pct: float = 0.10, slippage_pct: float = 0.001,
                 trailing_stop_pct: float = None, use_trailing_stop: bool = False,
                 min_traded_value: float = 30000000):
        self.data_loader = data_loader
        self.position_manager = PositionManager(initial_capital, slippage_pct)
        self.n_etf = n_etf
        self.min_traded_value = min_traded_value
        self.rebalance_days = rebalance_days
        self.stop_loss_pct = stop_loss_pct
        self.slippage_pct = slippage_pct
        self.use_trailing_stop = use_trailing_stop
        # If trailing stop is enabled but no percentage specified, use same as fixed stop loss
        self.trailing_stop_pct = trailing_stop_pct if trailing_stop_pct is not None else stop_loss_pct

        self.daily_pnl = []
        self.last_rebalance_date = None
        self.current_selections = []

    def select_stocks(self, date: pd.Timestamp) -> Dict[str, int]:
        """Select top N stocks based on rankings. Returns {stock_name: weight}."""
        logger.info(f"Selecting stocks for {date.date()}")

        # Select top N stocks by final_ranking
        stock_rankings = []

        for stock_name, stock_df in self.data_loader.etf_data.items():
            stock_data = stock_df[stock_df['date'].dt.date == date.date()]

            if not stock_data.empty:
                row = stock_data.iloc[0]
                traded_val = row.get('traded_value_90d', 0) or 0
                if traded_val < self.min_traded_value:
                    continue
                ranking = row['final_ranking']
                stock_rankings.append((stock_name, ranking))

        stock_rankings.sort(key=lambda x: x[1], reverse=True)
        top_stocks = stock_rankings[:self.n_etf]

        stock_weights: Dict[str, int] = {}
        stock_sources: Dict[str, List[str]] = {}

        for stock_name, _ in top_stocks:
            stock_weights[stock_name] = 1
            stock_sources[stock_name] = [stock_name]

        logger.info(f"Selected top {self.n_etf} stocks: {list(stock_weights.keys())}")

        # Store sources for use by rebalance
        self._last_stock_sources = stock_sources

        return stock_weights

    def compute_volatility_weights(self, stocks: list, date: pd.Timestamp) -> Dict[str, float]:
        """Compute inverse-volatility-adjusted allocation weights.

        Stocks with lower volatility_30 get higher allocation,
        stocks with higher volatility_30 get lower allocation.
        The ETF-based weight is also factored in (combined weight = etf_weight / volatility).

        Args:
            stocks: list of (pending_dict, stock_name, open_price) tuples
            date: current trading date

        Returns:
            Dict mapping stock_name -> fraction of pool to allocate (sums to 1.0)
        """
        vol_data = {}
        for pending, stock_name, _ in stocks:
            stock_row = self.data_loader.get_data_for_date(stock_name, date, 'eq')
            if stock_row is not None and 'volatility_30' in stock_row.index:
                vol = stock_row['volatility_30']
                if pd.notna(vol) and vol > 0:
                    vol_data[stock_name] = {
                        'volatility': vol,
                        'etf_weight': pending['weight']
                    }
                else:
                    # Fallback: use ETF weight only (treat as median volatility)
                    vol_data[stock_name] = {
                        'volatility': None,
                        'etf_weight': pending['weight']
                    }
            else:
                vol_data[stock_name] = {
                    'volatility': None,
                    'etf_weight': pending['weight']
                }

        # Collect valid volatilities to compute median for fallback
        valid_vols = [v['volatility'] for v in vol_data.values() if v['volatility'] is not None]

        if not valid_vols:
            # No volatility data at all — fall back to pure ETF weight
            total_w = sum(v['etf_weight'] for v in vol_data.values())
            return {name: v['etf_weight'] / total_w for name, v in vol_data.items()}

        median_vol = np.median(valid_vols)

        # Assign median volatility to stocks missing data
        for name, v in vol_data.items():
            if v['volatility'] is None:
                v['volatility'] = median_vol

        # Combined weight = etf_weight * (1 / volatility)
        raw_weights = {}
        for name, v in vol_data.items():
            raw_weights[name] = v['etf_weight'] / v['volatility']

        total_raw = sum(raw_weights.values())
        normalized = {name: w / total_raw for name, w in raw_weights.items()}

        logger.info(f"Volatility-adjusted weights for {date.date()}: " +
                    ", ".join(f"{name}={w:.4f} (vol={vol_data[name]['volatility']:.4f})"
                             for name, w in normalized.items()))

        return normalized

    def execute_entry_stages(self, date: pd.Timestamp):
        """Execute staged entries for pending buys.
        Each trading day, 33.33% of available cash is split across all pending stocks
        using inverse-volatility-adjusted allocation (low vol -> more capital)."""
        # Collect stocks ready to buy today
        stocks_today = []
        for pending in self.position_manager.pending_buys[:]:
            if pending['stages_completed'] >= 3:
                continue
            if date < pending['date_added']:
                continue
            # Only one buy per trading day per stock
            if pending.get('last_buy_date') == date:
                continue

            stock_name = pending['stock_name']
            stock_data = self.data_loader.get_data_for_date(stock_name, date, 'eq')
            if stock_data is not None:
                stocks_today.append((pending, stock_name, stock_data['open']))

        if not stocks_today:
            return

        # Calculate: 33.33% of available cash, split by inverse-volatility weights
        stages_left = 3 - stocks_today[0][0]['stages_completed']
        stage_pool = self.position_manager.available_cash / stages_left

        # Get volatility-adjusted weights (low vol -> higher weight)
        vol_weights = self.compute_volatility_weights(stocks_today, date)

        for pending, stock_name, open_price in stocks_today:
            amount = stage_pool * vol_weights.get(stock_name, 1.0 / len(stocks_today))
            success = self.position_manager.execute_buy_amount(
                stock_name, date, open_price, amount, pending.get('source_etfs', '')
            )
            if success:
                pending['last_buy_date'] = date
                self.position_manager.update_pending_stage(stock_name)

    def check_stop_losses(self, date: pd.Timestamp, next_date: pd.Timestamp):
        """Check stop losses (fixed and/or trailing) on current day close.
        Only for stocks that completed all 3 entry stages. Exit at next day's open."""
        # Stocks still in entry phase (haven't completed 3 stages)
        pending_stocks = {p['stock_name'] for p in self.position_manager.pending_buys}

        stocks_to_close = {}  # {stock_name: reason}
        for stock_name in list(self.position_manager.open_positions.keys()):
            if stock_name in pending_stocks:
                continue  # Skip — still buying in stages

            stock_data = self.data_loader.get_data_for_date(stock_name, date, 'eq')
            if stock_data is not None:
                close_price = stock_data['close']

                # Check trailing stop loss first (if enabled)
                if self.use_trailing_stop:
                    if self.position_manager.check_trailing_stop_loss(
                        stock_name, close_price, self.trailing_stop_pct
                    ):
                        stocks_to_close[stock_name] = 'trailing_stop_loss'
                        continue  # Don't check fixed stop if trailing stop hit

                # Check fixed stop loss (only if trailing stop not hit)
                if self.position_manager.check_stop_loss(
                    stock_name, close_price, self.stop_loss_pct
                ):
                    stocks_to_close[stock_name] = 'fixed_stop_loss'

        # Exit at next day's open
        for stock_name, reason in stocks_to_close.items():
            next_data = self.data_loader.get_data_for_date(stock_name, next_date, 'eq')
            if next_data is not None:
                open_price = next_data['open']
                self.position_manager.close_all_positions(stock_name, next_date, open_price, reason)
                reason_text = "TRAILING STOP LOSS" if reason == 'trailing_stop_loss' else "FIXED STOP LOSS"
                logger.info(f"{reason_text} HIT: {stock_name} | Checked on {date.date()} close | "
                           f"Exit at {next_date.date()} open: {open_price:.2f}")

    def rebalance(self, date: pd.Timestamp, next_date: pd.Timestamp):
        """Smart rebalance: only trade the difference between current and target holdings"""
        logger.info(f"Smart rebalancing portfolio on {date.date()}")

        # Get current holdings
        current_stocks = set(self.position_manager.open_positions.keys())
        current_holdings = {
            stock: self.position_manager.get_total_quantity(stock)
            for stock in current_stocks
        }

        logger.info(f"Current holdings: {len(current_holdings)} stocks")

        # Select new target stocks (now returns {stock: weight})
        new_selections = self.select_stocks(date)
        target_stocks = set(new_selections.keys())

        logger.info(f"Target holdings: {len(target_stocks)} stocks")

        # Categorize stocks
        stocks_to_keep = current_stocks & target_stocks
        stocks_to_sell = current_stocks - target_stocks
        stocks_to_buy = target_stocks - current_stocks

        logger.info(f"Rebalance plan: Keep {len(stocks_to_keep)}, "
                   f"Sell {len(stocks_to_sell)}, Buy {len(stocks_to_buy)}")

        # Step 1: Sell stocks no longer selected
        for stock_name in stocks_to_sell:
            next_data = self.data_loader.get_data_for_date(stock_name, next_date, 'eq')
            if next_data is not None:
                open_price = next_data['open']
                self.position_manager.close_all_positions(stock_name, next_date, open_price, 'rebalance')
                logger.info(f"REBALANCE SELL: {stock_name} - no longer in selection")

        # Step 2: Keep stocks in both current and target
        for stock_name in stocks_to_keep:
            logger.info(f"REBALANCE KEEP: {stock_name} - "
                       f"maintaining {current_holdings[stock_name]:.2f} shares")
            self.position_manager.pending_buys = [
                p for p in self.position_manager.pending_buys
                if p['stock_name'] != stock_name
            ]

        # Step 3: Add new stocks to pending buys with their weights and source ETFs
        for stock_name in stocks_to_buy:
            weight = new_selections[stock_name]
            sources = ', '.join(self._last_stock_sources.get(stock_name, []))
            self.position_manager.add_pending_buy(stock_name, next_date, weight, sources)
            logger.info(f"REBALANCE BUY: {stock_name} (weight={weight}, from={sources}) - adding to staged entry queue")

        self.current_selections = new_selections
        self.last_rebalance_date = date

        logger.info(f"Rebalance complete. Cash available: {self.position_manager.available_cash:.2f}")

    def run(self, start_date: str, end_date: str = None):
        """Run backtest"""
        start_date = pd.to_datetime(start_date)
        end_date = pd.to_datetime(end_date) if end_date else pd.Timestamp.now()

        logger.info(f"Starting backtest from {start_date.date()} to {end_date.date()}")
        logger.info(f"Initial capital: {self.position_manager.initial_capital}")
        trailing_info = f", trailing_stop={self.trailing_stop_pct*100}% (enabled)" if self.use_trailing_stop else ""
        logger.info(f"Parameters: n_etf={self.n_etf}, "
                   f"rebalance_days={self.rebalance_days}, fixed_stop_loss={self.stop_loss_pct*100}%"
                   f"{trailing_info}, slippage={self.slippage_pct*100:.3f}%")

        # Get all trading dates
        all_dates = self.data_loader.get_available_dates()
        
        trading_dates = [d for d in all_dates if start_date <= d <= end_date]

        if not trading_dates:
            logger.error("No trading dates found in the specified range")
            return

        # Initial rebalance
        self.rebalance(trading_dates[0], trading_dates[1] if len(trading_dates) > 1 else trading_dates[0])

        # Main backtest loop
        for i, date in enumerate(trading_dates):
            next_date = trading_dates[i+1] if i+1 < len(trading_dates) else date

            # Execute staged entries
            self.execute_entry_stages(date)

            # Check stop losses
            self.check_stop_losses(date, next_date)

            # Check if rebalance needed
            if self.last_rebalance_date is not None:
                days_since_rebalance = (date - self.last_rebalance_date).days

                if days_since_rebalance >= self.rebalance_days:
                    self.rebalance(date, next_date)

            # Calculate daily PnL
            portfolio_value = self.position_manager.get_portfolio_value(
                self.data_loader, date
            )

            daily_return = (portfolio_value / self.position_manager.initial_capital - 1) * 100

            self.daily_pnl.append({
                'date': date,
                'portfolio_value': portfolio_value,
                'cash': self.position_manager.available_cash,
                'invested': portfolio_value - self.position_manager.available_cash,
                'return_pct': daily_return
            })

            if i % 10 == 0:  # Log every 10 days
                logger.info(f"Date: {date.date()} | Portfolio Value: {portfolio_value:.2f} | "
                           f"Return: {daily_return:.2f}%")

        logger.info("Backtest completed")
        self.generate_reports()

    def generate_reports(self):
        """Generate backtest reports"""
        # Daily PnL report
        pnl_df = pd.DataFrame(self.daily_pnl)
        pnl_df.to_csv('daily_pnl.csv', index=False)
        logger.info("Daily PnL saved to daily_pnl.csv")

        # Holdings report
        last_date = pnl_df.iloc[-1]['date'] if not pnl_df.empty else None
        holdings_df = self.position_manager.get_holdings_summary(last_date)
        holdings_df.to_csv('current_holdings.csv', index=False)
        logger.info("Current holdings saved to current_holdings.csv")

        # Closed trades report
        closed_trades = []
        for pos in self.position_manager.closed_positions:
            closed_trades.append({
                'trade_id': pos.trade_id,
                'stock': pos.stock_name,
                'source_etfs': pos.source_etfs,
                'entry_date': pos.entry_date,
                'exit_date': pos.exit_date,
                'entry_price': pos.entry_price,
                'exit_price': pos.exit_price,
                'quantity': pos.quantity,
                'stage': pos.stage,
                'pnl': pos.pnl,
                'return_pct': (pos.exit_price / pos.entry_price - 1) * 100,
                'close_reason': pos.close_reason
            })

        trades_df = pd.DataFrame(closed_trades)
        trades_df.to_csv('closed_trades.csv', index=False)
        logger.info("Closed trades saved to closed_trades.csv")

        # Summary statistics
        if not pnl_df.empty:
            final_value = pnl_df.iloc[-1]['portfolio_value']
            total_return = (final_value / self.position_manager.initial_capital - 1) * 100

            logger.info("\n" + "="*50)
            logger.info("BACKTEST SUMMARY")
            logger.info("="*50)
            logger.info(f"Initial Capital: {self.position_manager.initial_capital:.2f}")
            logger.info(f"Final Portfolio Value: {final_value:.2f}")
            logger.info(f"Total Return: {total_return:.2f}%")
            logger.info(f"Total Trades: {len(closed_trades)}")

            if trades_df is not None and not trades_df.empty:
                winning_trades = len(trades_df[trades_df['pnl'] > 0])
                losing_trades = len(trades_df[trades_df['pnl'] < 0])
                win_rate = winning_trades / len(trades_df) * 100 if len(trades_df) > 0 else 0

                logger.info(f"Winning Trades: {winning_trades}")
                logger.info(f"Losing Trades: {losing_trades}")
                logger.info(f"Win Rate: {win_rate:.2f}%")
                logger.info(f"Avg Profit per Trade: {trades_df['pnl'].mean():.2f}")
                logger.info(f"Max Profit: {trades_df['pnl'].max():.2f}")
                logger.info(f"Max Loss: {trades_df['pnl'].min():.2f}")

            logger.info("="*50)


def main():
    """Main function to run backtest"""

    # Configuration
    config = {
        'etf_folder': 'eft',
        'initial_capital': 1000000,
        'n_etf': 5,  # Number of top stocks to select
        'rebalance_days': 30,
        'stop_loss_pct': 0.10,  # 10% fixed stop loss
        'use_trailing_stop': True,  # Enable trailing stop loss
        'trailing_stop_pct': 0.10,  # 10% trailing stop from highest price
        'slippage_pct': 0.001,  # 0.1% slippage
        'start_date': '2024-01-01',
        'end_date': '2024-12-31'
    }

    # Load data
    data_loader = DataLoader(
        config['etf_folder'],
        s3_bucket=config.get('s3_bucket'),
        s3_prefix=config.get('s3_prefix')
    )
    data_loader.load_data()

    # Initialize backtester
    backtester = Backtester(
        data_loader=data_loader,
        initial_capital=config['initial_capital'],
        n_etf=config['n_etf'],
        rebalance_days=config['rebalance_days'],
        stop_loss_pct=config['stop_loss_pct'],
        slippage_pct=config['slippage_pct'],
        use_trailing_stop=config.get('use_trailing_stop', False),
        trailing_stop_pct=config.get('trailing_stop_pct'),
        min_traded_value=config.get('min_traded_value', 30000000)
    )

    # Run backtest
    backtester.run(
        start_date=config['start_date'],
        end_date=config['end_date']
    )


if __name__ == "__main__":
    main()
