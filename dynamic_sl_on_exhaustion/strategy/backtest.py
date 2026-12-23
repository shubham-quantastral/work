"""
Index Backtesting System
Index Selection with Supertrend Filter, ER-Weighted Allocation, Profit Taking, and Smart Reallocation
"""

import pandas as pd
import numpy as np
from datetime import datetime, timedelta
from pathlib import Path
import logging
from typing import Dict, List, Tuple, Optional
import io
import boto3
from dotenv import load_dotenv, find_dotenv

load_dotenv(find_dotenv())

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
    """Load and manage index data"""

    def __init__(self, s3_bucket: str, s3_index_prefix: str,
                 index_list_path: str = 'index_list.csv', cache_dir: str = '.cache',
                 s3_pair_corr_path: str = None):
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(exist_ok=True)
        self.s3_bucket = s3_bucket
        self.s3_index_prefix = s3_index_prefix
        self.index_list_path = index_list_path
        self.s3_pair_corr_path = s3_pair_corr_path
        self.s3_client = boto3.client('s3')
        self.index_data = {}
        self.pair_corr_data = None

    def load_data(self):
        """Load all index data files from S3"""
        logger.info("Loading index data from S3...")
        self._load_index_data()
        self._create_cash_stock()
        self._load_pair_correlation()
        logger.info(f"Loaded {len(self.index_data)} index instruments")

    def _load_cached_or_s3(self, s3_key: str, folder_tag: str) -> pd.DataFrame:
        """Load from local parquet cache if fresh, otherwise download CSV from S3 and cache it."""
        stem = s3_key.split('/')[-1].replace('.csv', '')
        cache_file = self.cache_dir / f"{folder_tag}_{stem}_v5.parquet"

        head = self.s3_client.head_object(Bucket=self.s3_bucket, Key=s3_key)
        s3_mtime = head['LastModified'].timestamp()

        if cache_file.exists() and cache_file.stat().st_mtime >= s3_mtime:
            return pd.read_parquet(cache_file)

        obj = self.s3_client.get_object(Bucket=self.s3_bucket, Key=s3_key)
        csv_bytes = obj['Body'].read()

        cols = ['date', 'open', 'high', 'low', 'close', 'final_ranking',
                'supertrend_22_4', 'ER_30', 'ER_60', 'ER_90', 'AbsRet_30',
                'average_of_mean_median_30', 'average_of_mean_median_90',
                'average_of_mean_median_return_30', 'combined_volatility', 'final_allocation',
                'avg_mean_median_return_30_252',
                # New columns for exhaustion-based exits
                'daily_return', 'MA10', 'MA20', 'MA25', 'MA50', 'MA120',
                'supertrend_10_3', 'supertrend_10_3_direction',
                'mean_pos_return_30', 'mean_pos_return_252',
                'median_pos_return_30', 'median_pos_return_252',
                'rolling_30d_return', 'avg_rolling_30d_return_252',
                'median_rolling_30d_return_252',
                'pct_positive_close_30', 'pct_positive_close_252',
                'pct_extreme_strength_30', 'normalized_return',
                'exhaustion_score',
                # Range consolidation columns
                'range_con_31', 'range_con_52']
        # Read only columns that exist in the CSV
        all_csv_cols = pd.read_csv(io.BytesIO(csv_bytes), nrows=0).columns.tolist()
        available_cols = [c for c in cols if c in all_csv_cols]
        csv_bytes_stream = io.BytesIO(csv_bytes)  # re-wrap since first read consumed it
        df = pd.read_csv(io.BytesIO(csv_bytes), usecols=available_cols)

        df['date'] = pd.to_datetime(df['date'])
        df = df.sort_values('date')
        df.to_parquet(cache_file, index=False)
        return df

    def _load_index_data(self):
        """Load index data for all symbols listed in index_list.csv"""
        index_list = pd.read_csv(self.index_list_path)
        symbols = index_list['symbol'].dropna().str.strip()
        symbols = [s for s in symbols if s]

        logger.info(f"Found {len(symbols)} index symbols in {self.index_list_path}")

        for symbol in symbols:
            s3_key = f"{self.s3_index_prefix}{symbol}.csv"
            try:
                self.index_data[symbol] = self._load_cached_or_s3(s3_key, 'index')
            except Exception as e:
                logger.error(f"Error loading index file {s3_key}: {e}")

    def _create_cash_stock(self):
        """Create synthetic CASH instrument with constant OHLC=1000 for all trading dates."""
        all_dates = self.get_available_dates()
        cash_df = pd.DataFrame({
            'date': all_dates,
            'open': 1000.0,
            'high': 1000.0,
            'low': 1000.0,
            'close': 1000.0,
            'final_ranking': 0.0,
            'supertrend_22_4': 0.0,
            'ER_30': 0.0,
            'ER_60': 0.0,
            'ER_90': 0.0,
            'AbsRet_30': 0.0,
            'average_of_mean_median_30': 0.0,
            'average_of_mean_median_90': 0.0,
            'average_of_mean_median_return_30': 0.0,
            'combined_volatility': 0.0,
            'final_allocation': 0.0,
            'avg_mean_median_return_30_252': 0.0,
            'daily_return': 0.0,
            'MA10': 1000.0,
            'MA20': 1000.0,
            'MA25': 1000.0,
            'MA50': 1000.0,
            'MA120': 1000.0,
            'supertrend_10_3': 0.0,
            'supertrend_10_3_direction': 0.0,
            'mean_pos_return_30': 0.0,
            'mean_pos_return_252': 0.0,
            'median_pos_return_30': 0.0,
            'median_pos_return_252': 0.0,
            'rolling_30d_return': 0.0,
            'avg_rolling_30d_return_252': 0.0,
            'median_rolling_30d_return_252': 0.0,
            'pct_positive_close_30': 0.0,
            'pct_positive_close_252': 0.0,
            'pct_extreme_strength_30': 0.0,
            'normalized_return': 0.0,
            'exhaustion_score': 0.0,
        })
        self.index_data['CASH'] = cash_df
        logger.info(f"Created synthetic CASH instrument (OHLC=1000) with {len(all_dates)} dates")

    def _load_pair_correlation(self):
        """Load pairwise correlation data from S3."""
        if not self.s3_pair_corr_path:
            logger.info("No pair correlation path configured — skipping")
            return

        try:
            cache_file = self.cache_dir / "pair_correlation_v1.parquet"
            head = self.s3_client.head_object(Bucket=self.s3_bucket, Key=self.s3_pair_corr_path)
            s3_mtime = head['LastModified'].timestamp()

            if cache_file.exists() and cache_file.stat().st_mtime >= s3_mtime:
                self.pair_corr_data = pd.read_parquet(cache_file)
            else:
                obj = self.s3_client.get_object(Bucket=self.s3_bucket, Key=self.s3_pair_corr_path)
                self.pair_corr_data = pd.read_csv(io.BytesIO(obj['Body'].read()))
                self.pair_corr_data['date'] = pd.to_datetime(self.pair_corr_data['date'])
                self.pair_corr_data.to_parquet(cache_file, index=False)

            logger.info(f"Loaded pair correlation data: {len(self.pair_corr_data)} rows")
        except Exception as e:
            logger.error(f"Error loading pair correlation data: {e}")
            self.pair_corr_data = None

    def get_low_correlation_stocks(self, exited_stocks: set, date: pd.Timestamp,
                                   threshold: float = 0.5) -> set:
        """Return set of stock names whose correlation with ALL exited stocks is < threshold on given date.
        If no pair correlation data is loaded, returns None (meaning no filtering)."""
        if self.pair_corr_data is None or not exited_stocks:
            return None

        date_corr = self.pair_corr_data[self.pair_corr_data['date'].dt.date == date.date()]
        if date_corr.empty:
            logger.info(f"No pair correlation data for {date.date()} — skipping correlation filter")
            return None

        # For each exited stock, find stocks with correlation >= threshold
        high_corr_stocks = set()
        for exited in exited_stocks:
            # Check both symbol_1 and symbol_2 columns since pairs can be in either order
            mask = ((date_corr['symbol_1'] == exited) | (date_corr['symbol_2'] == exited))
            pairs = date_corr[mask]
            for _, row in pairs.iterrows():
                corr = row['correlation']
                if corr is not None and pd.notna(corr) and corr >= threshold:
                    # Add the other stock (not the exited one)
                    other = row['symbol_2'] if row['symbol_1'] == exited else row['symbol_1']
                    high_corr_stocks.add(other)
                    logger.info(f"CORR FILTER: {other} excluded | corr({exited}, {other})={corr:.2f} >= {threshold}")

        # Return all stocks from data that are NOT in high_corr set
        all_stocks = set(self.index_data.keys()) - {'CASH'}
        low_corr_stocks = all_stocks - high_corr_stocks
        return low_corr_stocks

    def get_data_for_date(self, stock_name: str, date: pd.Timestamp):
        """Get index data for a specific date"""
        if stock_name not in self.index_data:
            return None

        df = self.index_data[stock_name]
        mask = df['date'] == date

        if mask.any():
            return df[mask].iloc[0]
        return None

    def get_available_dates(self):
        """Get all unique trading dates across all indices"""
        all_dates = set()
        for df in self.index_data.values():
            all_dates.update(df['date'].unique())
        return sorted(list(all_dates))


class Position:
    """Represents an index position"""
    _next_trade_id = 1

    def __init__(self, stock_name: str, entry_date: pd.Timestamp,
                 entry_price: float, quantity: float, stage: int):
        self.trade_id = Position._next_trade_id
        Position._next_trade_id += 1
        self.stock_name = stock_name
        self.entry_date = entry_date
        self.entry_price = entry_price
        self.quantity = quantity
        self.stage = stage
        self.total_invested = entry_price * quantity
        self.exit_date = None
        self.exit_price = None
        self.pnl = 0
        self.close_reason = None
        self.highest_price = entry_price
        self.trailing_stop_price = None

    def update_pnl(self, current_price: float):
        """Update unrealized PnL and track highest price for trailing stop"""
        self.pnl = (current_price - self.entry_price) * self.quantity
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
        self.pending_buys = []
        self.slippage_pct = slippage_pct

    def add_pending_buy(self, stock_name: str, date: pd.Timestamp,
                        target_fraction: float = 0.0, n_stages: int = 3):
        """Add stock to pending buy list for staged entry."""
        self.pending_buys.append({
            'stock_name': stock_name,
            'date_added': date,
            'stages_completed': 0,
            'target_fraction': target_fraction,
            'last_buy_date': None,
            'n_stages': n_stages,
        })

    def execute_buy_amount(self, stock_name: str, date: pd.Timestamp,
                           price: float, amount: float):
        """Execute a buy order for a fixed dollar amount with slippage"""
        amount = min(amount, self.available_cash)
        if amount <= 0:
            logger.warning(f"Insufficient cash to buy {stock_name}")
            return False

        slippage = 0.0 if stock_name == 'CASH' else self.slippage_pct
        execution_price = price * (1 + slippage)
        quantity = amount / execution_price
        stage = self._get_current_stage(stock_name)

        position = Position(stock_name, date, execution_price, quantity, stage)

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
                if pending['stages_completed'] >= pending.get('n_stages', 3):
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
        """Check if trailing stop loss is hit."""
        if stock_name not in self.open_positions:
            return False

        positions = self.open_positions[stock_name]
        if not positions:
            return False

        total_qty = sum(pos.quantity for pos in positions)
        if total_qty <= 0:
            return False

        avg_highest_price = sum(pos.highest_price * pos.quantity for pos in positions) / total_qty
        trailing_stop_price = avg_highest_price * (1 - trailing_stop_pct)

        for pos in positions:
            pos.trailing_stop_price = trailing_stop_price

        if current_price <= trailing_stop_price:
            logger.info(f"TRAILING STOP TRIGGERED: {stock_name} | "
                       f"Current: {current_price:.2f} | "
                       f"Highest: {avg_highest_price:.2f} | "
                       f"Trailing Stop: {trailing_stop_price:.2f} | "
                       f"Drop: {((avg_highest_price - current_price) / avg_highest_price * 100):.2f}%")
            return True

        return False

    def get_unrealized_gain_pct(self, stock_name: str, current_price: float) -> float:
        """Get unrealized gain % for a stock based on weighted avg entry price."""
        if stock_name not in self.open_positions:
            return 0.0

        positions = self.open_positions[stock_name]
        total_qty = sum(pos.quantity for pos in positions)
        if total_qty <= 0:
            return 0.0

        avg_entry = sum(pos.entry_price * pos.quantity for pos in positions) / total_qty
        return (current_price - avg_entry) / avg_entry

    def close_all_positions(self, stock_name: str, exit_date: pd.Timestamp,
                           exit_price: float, reason: str = ''):
        """Close all positions for a stock with slippage"""
        if stock_name not in self.open_positions:
            return

        positions = self.open_positions[stock_name]
        slippage = 0.0 if stock_name == 'CASH' else self.slippage_pct
        execution_price = exit_price * (1 - slippage)

        for pos in positions:
            pos.close_position(exit_date, execution_price, reason)
            self.available_cash += pos.quantity * execution_price
            self.closed_positions.append(pos)

            logger.info(f"SELL: {stock_name} | Stage {pos.stage} | Qty: {pos.quantity:.2f} | "
                       f"Entry: {pos.entry_price:.2f} | Exit: {exit_price:.2f} | "
                       f"Execution: {execution_price:.2f} | Slippage: {self.slippage_pct*100:.3f}% | "
                       f"PnL: {pos.pnl:.2f}")

        del self.open_positions[stock_name]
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
        slippage = 0.0 if stock_name == 'CASH' else self.slippage_pct
        execution_price = exit_price * (1 - slippage)

        positions_to_remove = []

        for i, pos in enumerate(positions):
            if remaining_to_sell <= 0:
                break

            if pos.quantity <= remaining_to_sell:
                pos.close_position(exit_date, execution_price, reason)
                self.available_cash += pos.quantity * execution_price
                self.closed_positions.append(pos)
                remaining_to_sell -= pos.quantity
                positions_to_remove.append(i)

                logger.info(f"SELL (Partial): {stock_name} | Stage {pos.stage} | "
                           f"Qty: {pos.quantity:.2f} | Entry: {pos.entry_price:.2f} | "
                           f"Exit: {exit_price:.2f} | Execution: {execution_price:.2f} | "
                           f"Slippage: {self.slippage_pct*100:.3f}% | PnL: {pos.pnl:.2f}")
            else:
                sell_qty = remaining_to_sell
                keep_qty = pos.quantity - sell_qty

                sold_pos = Position(pos.stock_name, pos.entry_date, pos.entry_price,
                                   sell_qty, pos.stage)
                sold_pos.close_position(exit_date, execution_price, reason)
                self.available_cash += sell_qty * execution_price
                self.closed_positions.append(sold_pos)

                pos.quantity = keep_qty
                pos.total_invested = pos.entry_price * keep_qty
                remaining_to_sell = 0

                logger.info(f"SELL (Partial): {stock_name} | Stage {pos.stage} | "
                           f"Qty: {sell_qty:.2f}/{sell_qty+keep_qty:.2f} | "
                           f"Entry: {pos.entry_price:.2f} | Exit: {exit_price:.2f} | "
                           f"Execution: {execution_price:.2f} | Slippage: {self.slippage_pct*100:.3f}% | "
                           f"PnL: {sold_pos.pnl:.2f}")

        for i in reversed(positions_to_remove):
            positions.pop(i)

        if not positions:
            del self.open_positions[stock_name]

    def get_portfolio_value(self, data_loader: 'DataLoader', date: pd.Timestamp) -> float:
        """Calculate total portfolio value"""
        total_value = self.available_cash

        for stock_name, positions in self.open_positions.items():
            stock_data = data_loader.get_data_for_date(stock_name, date)

            if stock_data is not None:
                current_price = stock_data['close']
                for pos in positions:
                    pos.update_pnl(current_price)
                    total_value += pos.quantity * current_price
            else:
                for pos in positions:
                    total_value += pos.quantity * pos.entry_price

        return total_value

    def get_holdings_summary(self, date: pd.Timestamp = None) -> pd.DataFrame:
        """Get current holdings summary including cash"""
        holdings = []

        for stock_name, positions in self.open_positions.items():
            total_qty = sum(p.quantity for p in positions)
            avg_entry = sum(p.entry_price * p.quantity for p in positions) / total_qty
            total_invested = sum(p.total_invested for p in positions)
            total_pnl = sum(p.pnl for p in positions)

            holdings.append({
                'date': date,
                'stock': stock_name,
                'quantity': total_qty,
                'avg_entry_price': avg_entry,
                'invested': total_invested,
                'unrealized_pnl': total_pnl,
            })

        # Add CASH as a holding
        if self.available_cash > 0:
            holdings.append({
                'date': date,
                'stock': 'CASH',
                'quantity': self.available_cash,
                'avg_entry_price': 1,
                'invested': self.available_cash,
                'unrealized_pnl': 0,
            })

        return pd.DataFrame(holdings)


class Backtester:
    """Main backtesting engine"""

    def __init__(self, data_loader: DataLoader, initial_capital: float,
                 n_index: int, rebalance_days: int = 30,
                 stop_loss_pct: float = 0.10, use_fixed_stop: bool = True,
                 slippage_pct: float = 0.001,
                 trailing_stop_pct: float = None, use_trailing_stop: bool = False,
                 partial_exit_on_fixed_stop: bool = False,
                 partial_exit_on_trailing_stop: bool = False,
                 fixed_stop_exit_pct: float = 0.50,
                 trailing_stop_exit_pct: float = 0.50,
                 cash_reserve_pct: float = 0.0,
                 n_realloc_targets: int = 5,
                 portfolio_trailing_stop_pct: float = 0.10,
                 portfolio_stop_sell_pct: float = 0.50,
                 min_realloc_candidates: int = 3,
                 max_realloc_weight: float = 0.25,
                 use_exhaustion_exit: bool = True,
                 exhaustion_threshold: float = 3.0,
                 exhaustion_seg_a_pct: float = 0.20,
                 exhaustion_seg_b_pct: float = 0.20,
                 use_range_filter: bool = False,
                 range_filter_column: str = 'range_con_31',
                 realloc_corr_threshold: float = 0.5,
                 s3_aux_path: str = None,
                 min_invested_pct: float = 1.0):
        self.data_loader = data_loader
        self.s3_aux_path = s3_aux_path
        self.min_invested_pct = min_invested_pct
        self.position_manager = PositionManager(initial_capital, slippage_pct)
        self.cash_reserve_pct = cash_reserve_pct
        self.n_realloc_targets = n_realloc_targets
        self.min_realloc_candidates = min_realloc_candidates
        self.max_realloc_weight = max_realloc_weight
        self.portfolio_trailing_stop_pct = portfolio_trailing_stop_pct
        self.portfolio_stop_sell_pct = portfolio_stop_sell_pct
        self.portfolio_peak = initial_capital
        self.portfolio_stop_triggered = False
        self.n_index = n_index
        self.rebalance_days = rebalance_days
        self.stop_loss_pct = stop_loss_pct
        self.use_fixed_stop = use_fixed_stop
        self.slippage_pct = slippage_pct
        self.use_trailing_stop = use_trailing_stop
        self.trailing_stop_pct = trailing_stop_pct if trailing_stop_pct is not None else stop_loss_pct
        self.partial_exit_on_fixed_stop = partial_exit_on_fixed_stop
        self.partial_exit_on_trailing_stop = partial_exit_on_trailing_stop
        self.fixed_stop_exit_pct = fixed_stop_exit_pct
        self.trailing_stop_exit_pct = trailing_stop_exit_pct
        # Exhaustion-based dynamic stop loss
        self.use_exhaustion_exit = use_exhaustion_exit
        self.exhaustion_threshold = exhaustion_threshold
        self.exhaustion_seg_a_pct = exhaustion_seg_a_pct  # % to sell when close < MA10
        self.exhaustion_seg_b_pct = exhaustion_seg_b_pct  # % to sell when close < MA25
        # Remaining position exits when close < supertrend (22,4) — handled by existing supertrend exit
        self.exhaustion_state = {}  # {stock_name: {'activated': bool, 'seg_a_exited': bool, 'seg_b_exited': bool, 'original_qty': float}}
        # Range consolidation filter
        self.use_range_filter = use_range_filter
        self.range_filter_column = range_filter_column
        self.realloc_corr_threshold = realloc_corr_threshold

        self.daily_pnl = []
        self.rebalance_history = []
        self.last_rebalance_date = None
        self.current_selections = {}

    def _determine_entry_params(self, stock_name: str, date: pd.Timestamp) -> Tuple[int, float]:
        """Determine number of entry stages based on
        average_of_mean_median_return_30 vs avg_mean_median_return_30_252 ratio.

        Returns (n_stages, alloc_multiplier):
        - < 2x:   (3, 1.0) — buy in 3 days
        - >= 2x:  (7, 1.0) — buy in 7 days
        """
        stock_data = self.data_loader.get_data_for_date(stock_name, date)
        if stock_data is None:
            return 3, 1.0

        avg_ret_30 = stock_data.get('average_of_mean_median_return_30')
        avg_ret_252 = stock_data.get('avg_mean_median_return_30_252')

        if (avg_ret_30 is None or pd.isna(avg_ret_30) or
                avg_ret_252 is None or pd.isna(avg_ret_252) or avg_ret_252 == 0):
            return 3, 1.0

        if avg_ret_30 > 2.0 * avg_ret_252:
            logger.info(f"ENTRY PARAMS: {stock_name} | avg_ret_30={avg_ret_30:.4f} > 2.0x avg_ret_252={avg_ret_252:.4f} "
                        f"→ 7-day entry")
            return 7, 1.0
        else:
            return 3, 1.0

    def select_stocks(self, date: pd.Timestamp, exclude: set = None,
                       correlation_allowed: set = None) -> Dict[str, float]:
        """Select top N indices, filter by supertrend, allocate by final_allocation.

        0. Correlation filter (if provided): only consider stocks in correlation_allowed set
        1. Range filter (if enabled): keep only close > range_con column
        2. Rank all indices by final_ranking, take top n_index
        3. Supertrend filter: keep only those with close > supertrend
        4. Final allocation weighting

        Args:
            exclude: set of stock names to exclude from selection (e.g. current holdings)
            correlation_allowed: if provided, only consider stocks in this set (low correlation with exited stocks)
        """
        if exclude is None:
            exclude = set()
        # Correlation filter: exclude stocks not in the allowed set
        if correlation_allowed is not None:
            all_stocks = set(self.data_loader.index_data.keys()) - {'CASH'}
            corr_excluded = all_stocks - correlation_allowed
            exclude = exclude | corr_excluded
            logger.info(f"CORR FILTER: {len(correlation_allowed)} stocks passed, "
                        f"{len(corr_excluded)} excluded by correlation")
        logger.info(f"Selecting indices for {date.date()}")

        # Step 0: Range consolidation filter (close > range_con column)
        use_range_filter = self.use_range_filter
        range_col = self.range_filter_column
        range_passed = set()
        if use_range_filter:
            for index_name, index_df in self.data_loader.index_data.items():
                if index_name == 'CASH' or index_name in exclude:
                    continue
                row = index_df[index_df['date'].dt.date == date.date()]
                if not row.empty:
                    r = row.iloc[0]
                    close = r.get('close')
                    range_val = r.get(range_col)
                    if range_val is not None and pd.notna(range_val) and close is not None and pd.notna(close) and close > range_val:
                        range_passed.add(index_name)
                        logger.info(f"RANGE FILTER PASS: {index_name} | close={close:.2f} > {range_col}={range_val:.2f}")
                    else:
                        rv = f"{range_val:.2f}" if range_val is not None and pd.notna(range_val) else "N/A"
                        logger.info(f"RANGE FILTER FAIL: {index_name} | close={close:.2f} <= {range_col}={rv} — excluded")

        # Step 1: Rank by final_ranking (exclude CASH and excluded stocks from ranking)
        index_rankings = []
        for index_name, index_df in self.data_loader.index_data.items():
            if index_name == 'CASH' or index_name in exclude:
                continue
            if use_range_filter and index_name not in range_passed:
                continue
            row = index_df[index_df['date'].dt.date == date.date()]
            if not row.empty:
                index_rankings.append((index_name, row.iloc[0]['final_ranking']))

        index_rankings.sort(key=lambda x: x[1], reverse=True)
        top_indices = [e[0] for e in index_rankings[:self.n_index]]
        logger.info(f"Top {self.n_index} by ranking: {top_indices}")

        if not top_indices:
            return {}

        # Step 2: Supertrend filter — keep only close > supertrend
        filtered_indices = []
        for index_name in top_indices:
            index_df = self.data_loader.index_data[index_name]
            row = index_df[index_df['date'].dt.date == date.date()].iloc[0]

            close = row['close']
            supertrend = row.get('supertrend_22_4')

            if supertrend is not None and pd.notna(supertrend) and close > supertrend:
                filtered_indices.append(index_name)
                logger.info(f"SUPERTREND PASS: {index_name} | close={close:.2f} > supertrend={supertrend:.2f}")
            else:
                st_val = f"{supertrend:.2f}" if supertrend is not None and pd.notna(supertrend) else "N/A"
                logger.info(f"SUPERTREND FAIL: {index_name} | close={close:.2f} <= supertrend={st_val} — excluded")

        if not filtered_indices:
            logger.warning("No indices passed supertrend filter")
            return {}

        # Step 3: Use final_allocation from data for allocation weights
        alloc_scores = {}
        for index_name in filtered_indices:
            index_df = self.data_loader.index_data[index_name]
            row = index_df[index_df['date'].dt.date == date.date()].iloc[0]

            final_alloc = row.get('final_allocation', 0)
            if final_alloc is None or pd.isna(final_alloc) or final_alloc <= 0:
                final_alloc = 0.0

            alloc_scores[index_name] = final_alloc

        total_score = sum(alloc_scores.values())
        if total_score <= 0:
            equal_frac = 1.0 / len(filtered_indices)
            allocations = {name: equal_frac for name in filtered_indices}
            logger.warning("All final_allocation scores invalid — falling back to equal allocation")
        else:
            allocations = {name: score / total_score for name, score in alloc_scores.items()}

        for name, frac in allocations.items():
            logger.info(f"ALLOCATION: {name} | final_allocation={alloc_scores[name]:.4f} | "
                        f"weight={frac:.4f} ({frac*100:.1f}%)")

        return allocations

    def find_best_realloc_targets(self, date: pd.Timestamp, n: int = 5) -> list:
        """Find the top N reallocation targets not in current holdings.
        Filters: average_of_mean_median_return_30 > 0, close > supertrend.
        Ranked by: ER_30 * AbsRet_30 (high to low).
        Returns list of stock names (up to n)."""
        current_holdings = set(self.position_manager.open_positions.keys())
        pending_stocks = {p['stock_name'] for p in self.position_manager.pending_buys}
        exclude = current_holdings | pending_stocks | {'CASH'}

        candidates = []

        for index_name, index_df in self.data_loader.index_data.items():
            if index_name in exclude:
                continue

            row = index_df[index_df['date'].dt.date == date.date()]
            if row.empty:
                continue
            row = row.iloc[0]

            # Filter 1: average_of_mean_median_return_30 > 0
            avg_mm_ret_30 = row.get('average_of_mean_median_return_30')
            if avg_mm_ret_30 is None or pd.isna(avg_mm_ret_30) or avg_mm_ret_30 <= 0:
                continue

            # Filter 2: close > supertrend
            close = row.get('close')
            supertrend = row.get('supertrend_22_4')
            if close is None or supertrend is None or pd.isna(close) or pd.isna(supertrend):
                continue
            if close <= supertrend:
                continue

            # Filter 3 & Score: ER_30 * AbsRet_30 > 0
            er_30 = row.get('ER_30')
            abs_ret_30 = row.get('AbsRet_30')
            if er_30 is None or abs_ret_30 is None or pd.isna(er_30) or pd.isna(abs_ret_30):
                continue

            score = er_30 * abs_ret_30
            if score <= 0:
                continue

            candidates.append((index_name, score, avg_mm_ret_30, close, supertrend))

        if not candidates:
            logger.info("No reallocation target found — all candidates filtered out "
                       "(avg_mm_ret_30 <= 0 or close <= supertrend or ER_30*AbsRet_30 <= 0)")
            return []

        if len(candidates) < self.min_realloc_candidates:
            logger.info(f"Only {len(candidates)} realloc candidates found, "
                       f"below minimum {self.min_realloc_candidates} — keeping cash")
            return []

        # Sort by ER_30 * AbsRet_30 descending, pick top N
        candidates.sort(key=lambda x: x[1], reverse=True)
        top_n = candidates[:n]
        for c in top_n:
            logger.info(f"REALLOC TARGET: {c[0]} | ER_30*AbsRet_30={c[1]:.4f} | "
                       f"avg_mm_ret_30={c[2]:.4f} | close={c[3]:.2f} > supertrend={c[4]:.2f}")

        return [c[0] for c in top_n]

    def allocate_to_best_er(self, amount: float, date: pd.Timestamp, next_date: pd.Timestamp,
                            exited_stocks: set = None):
        """Distribute freed cash using same selection logic as rebalancing
        (correlation filter → range filter → final_ranking → supertrend → final_allocation),
        but excluding stocks already held or pending buy."""
        # Respect cash reserve before deploying freed cash
        portfolio_value = self.position_manager.get_portfolio_value(self.data_loader, date)
        reserve_amount = portfolio_value * self.cash_reserve_pct
        max_deploy = max(0, self.position_manager.available_cash - reserve_amount)
        amount = min(amount, max_deploy)

        if amount <= 0:
            logger.info(f"Cash reserve constraint: keeping freed cash as reserve "
                       f"(available={self.position_manager.available_cash:.2f}, "
                       f"reserve_target={reserve_amount:.2f})")
            return

        # Exclude current holdings and pending buys
        current_holdings = set(self.position_manager.open_positions.keys())
        pending_stocks = {p['stock_name'] for p in self.position_manager.pending_buys}
        exclude = current_holdings | pending_stocks

        # Correlation filter: only allow stocks with low correlation to exited stocks
        correlation_allowed = self.data_loader.get_low_correlation_stocks(
            exited_stocks or set(), date, threshold=self.realloc_corr_threshold
        )

        # Use same selection as rebalancing but exclude held stocks and apply correlation filter
        allocations = self.select_stocks(date, exclude=exclude, correlation_allowed=correlation_allowed)

        if not allocations:
            logger.info(f"No reallocation target found. {amount:.2f} stays as cash.")
            return

        # Cap weights: no single stock gets more than max_realloc_weight
        cap = self.max_realloc_weight
        capped = {}
        excess = 0.0
        uncapped_total = 0.0
        for name, weight in allocations.items():
            if weight > cap:
                excess += weight - cap
                capped[name] = cap
            else:
                capped[name] = weight
                uncapped_total += weight

        # Redistribute excess proportionally among uncapped stocks
        if excess > 0 and uncapped_total > 0:
            for name in capped:
                if capped[name] < cap:
                    capped[name] += excess * (capped[name] / uncapped_total)
        allocations = capped

        logger.info(f"REALLOC: Distributing {amount:.2f} across {len(allocations)} targets "
                   f"(same selection as rebalance, max weight cap={cap*100:.0f}%)")
        for stock_name, weight in allocations.items():
            alloc_amount = amount * weight
            invested_pct = (alloc_amount / portfolio_value * 100) if portfolio_value > 0 else 0
            if invested_pct < self.min_invested_pct:
                logger.info(f"  REALLOC SKIP {stock_name}: invested_pct {invested_pct:.2f}% < "
                            f"min_invested_pct {self.min_invested_pct}% — keeping as cash")
                continue
            next_data = self.data_loader.get_data_for_date(stock_name, next_date)
            if next_data is None:
                logger.warning(f"No data for {stock_name} on {next_date.date()} — skipping")
                continue
            open_price = next_data['open']
            self.position_manager.execute_buy_amount(stock_name, next_date, open_price, alloc_amount)
            logger.info(f"  REALLOC: {stock_name} | weight={weight*100:.1f}% | "
                       f"amount={alloc_amount:.2f} at {next_date.date()} open: {open_price:.2f}")

    def check_portfolio_trailing_stop(self, date: pd.Timestamp, next_date: pd.Timestamp,
                                       portfolio_value: float):
        """Portfolio-level trailing stop: if portfolio drops by portfolio_trailing_stop_pct
        from its peak, sell portfolio_stop_sell_pct of ALL holdings and keep as cash.
        Reallocation only happens at next rebalance."""
        # Update peak
        if portfolio_value > self.portfolio_peak:
            self.portfolio_peak = portfolio_value

        # If already triggered, reset only when portfolio makes a new peak
        if self.portfolio_stop_triggered:
            if portfolio_value >= self.portfolio_peak:
                self.portfolio_stop_triggered = False
                logger.info(f"PORTFOLIO STOP RESET: New peak {portfolio_value:.2f} — re-armed")
            return

        drawdown_from_peak = (self.portfolio_peak - portfolio_value) / self.portfolio_peak

        if drawdown_from_peak >= self.portfolio_trailing_stop_pct:
            logger.info(f"PORTFOLIO TRAILING STOP TRIGGERED: "
                       f"peak={self.portfolio_peak:.2f} | current={portfolio_value:.2f} | "
                       f"drawdown={drawdown_from_peak*100:.1f}% >= {self.portfolio_trailing_stop_pct*100:.0f}%")
            logger.info(f"Selling {self.portfolio_stop_sell_pct*100:.0f}% of ALL holdings — proceeds stay as cash until next rebalance")

            pending_stocks = {p['stock_name'] for p in self.position_manager.pending_buys}

            for stock_name in list(self.position_manager.open_positions.keys()):
                if stock_name == 'CASH':
                    continue
                if stock_name in pending_stocks:
                    continue

                next_data = self.data_loader.get_data_for_date(stock_name, next_date)
                if next_data is None:
                    continue

                open_price = next_data['open']
                total_qty = self.position_manager.get_total_quantity(stock_name)
                qty_to_sell = total_qty * self.portfolio_stop_sell_pct

                if qty_to_sell <= 0:
                    continue

                self.position_manager.close_partial_position(
                    stock_name, qty_to_sell, next_date, open_price,
                    f'portfolio_trailing_stop_{int(self.portfolio_stop_sell_pct*100)}pct'
                )
                logger.info(f"  PORTFOLIO STOP SELL: {stock_name} | "
                           f"sold {qty_to_sell:.2f}/{total_qty:.2f} qty at {next_date.date()} open: {open_price:.2f}")

            # Also clear pending buys — don't deploy new cash
            if self.position_manager.pending_buys:
                logger.info(f"  PORTFOLIO STOP: Clearing {len(self.position_manager.pending_buys)} pending buys")
                self.position_manager.pending_buys.clear()

            self.portfolio_stop_triggered = True

    def check_exhaustion_exits(self, date: pd.Timestamp, next_date: pd.Timestamp):
        """Dynamic stop loss based on exhaustion score.

        When exhaustion_score > threshold (default 3.0), activate tighter stops:
          - Segment A (20%): exit when close < MA10
          - Segment B (20%): exit when close < MA25
          - Segment C (remaining 60%): exit when close < supertrend(22,4)

        Once activated for a stock, stays active until the position is fully closed.
        Freed cash is reallocated to best ER targets.
        """
        if not self.use_exhaustion_exit:
            return

        pending_stocks = {p['stock_name'] for p in self.position_manager.pending_buys}
        total_freed = 0.0
        exited_stocks = set()

        # Clean up exhaustion state for stocks no longer held
        for stock_name in list(self.exhaustion_state.keys()):
            if stock_name not in self.position_manager.open_positions:
                del self.exhaustion_state[stock_name]

        for stock_name in list(self.position_manager.open_positions.keys()):
            if stock_name == 'CASH':
                continue
            if stock_name in pending_stocks:
                continue

            stock_data = self.data_loader.get_data_for_date(stock_name, date)
            if stock_data is None:
                continue

            exhaustion_score = stock_data.get('exhaustion_score')
            if exhaustion_score is None or pd.isna(exhaustion_score):
                continue

            close = stock_data['close']

            # Activate exhaustion mode when score crosses threshold
            if exhaustion_score > self.exhaustion_threshold and stock_name not in self.exhaustion_state:
                original_qty = self.position_manager.get_total_quantity(stock_name)
                self.exhaustion_state[stock_name] = {
                    'activated': True,
                    'seg_a_exited': False,
                    'seg_b_exited': False,
                    'original_qty': original_qty,
                }
                logger.info(f"EXHAUSTION ACTIVATED: {stock_name} | score={exhaustion_score:.2f} > "
                           f"{self.exhaustion_threshold} | qty={original_qty:.2f}")

            # Once activated, exhaustion stays on for the entire holding period
            # (cleaned up only when the stock is fully exited, at the top of this method)

            # Only process stocks with active exhaustion
            if stock_name not in self.exhaustion_state:
                continue

            state = self.exhaustion_state[stock_name]
            ma10 = stock_data.get('MA10')
            ma25 = stock_data.get('MA25')

            next_data = self.data_loader.get_data_for_date(stock_name, next_date)
            if next_data is None:
                continue
            open_price = next_data['open']

            # Segment A: sell exhaustion_seg_a_pct (20%) of original qty when close < MA10
            if (not state['seg_a_exited'] and
                    ma10 is not None and not pd.isna(ma10) and close < ma10):
                qty_to_sell = state['original_qty'] * self.exhaustion_seg_a_pct
                current_qty = self.position_manager.get_total_quantity(stock_name)
                qty_to_sell = min(qty_to_sell, current_qty)

                if qty_to_sell > 0:
                    cash_before = self.position_manager.available_cash
                    self.position_manager.close_partial_position(
                        stock_name, qty_to_sell, next_date, open_price,
                        'exhaustion_exit_MA10'
                    )
                    freed = self.position_manager.available_cash - cash_before
                    if freed > 0:
                        total_freed += freed
                        exited_stocks.add(stock_name)
                    state['seg_a_exited'] = True
                    logger.info(f"EXHAUSTION EXIT SEG A: {stock_name} | close={close:.2f} < MA10={ma10:.2f} | "
                               f"sold {self.exhaustion_seg_a_pct*100:.0f}% ({qty_to_sell:.2f} qty) at "
                               f"{next_date.date()} open: {open_price:.2f}")

            # Segment B: sell exhaustion_seg_b_pct (20%) of original qty when close < MA25
            if (not state['seg_b_exited'] and
                    ma25 is not None and not pd.isna(ma25) and close < ma25):
                qty_to_sell = state['original_qty'] * self.exhaustion_seg_b_pct
                current_qty = self.position_manager.get_total_quantity(stock_name)
                qty_to_sell = min(qty_to_sell, current_qty)

                if qty_to_sell > 0:
                    cash_before = self.position_manager.available_cash
                    self.position_manager.close_partial_position(
                        stock_name, qty_to_sell, next_date, open_price,
                        'exhaustion_exit_MA25'
                    )
                    freed = self.position_manager.available_cash - cash_before
                    if freed > 0:
                        total_freed += freed
                        exited_stocks.add(stock_name)
                    state['seg_b_exited'] = True
                    logger.info(f"EXHAUSTION EXIT SEG B: {stock_name} | close={close:.2f} < MA25={ma25:.2f} | "
                               f"sold {self.exhaustion_seg_b_pct*100:.0f}% ({qty_to_sell:.2f} qty) at "
                               f"{next_date.date()} open: {open_price:.2f}")

            # Segment C: exit remaining position when close < supertrend(22,4)
            if (state['seg_a_exited'] and state['seg_b_exited'] and
                    not state.get('seg_c_exited', False)):
                supertrend = stock_data.get('supertrend_22_4')
                if supertrend is not None and pd.notna(supertrend) and close < supertrend:
                    current_qty = self.position_manager.get_total_quantity(stock_name)
                    if current_qty > 0:
                        cash_before = self.position_manager.available_cash
                        self.position_manager.close_all_positions(
                            stock_name, next_date, open_price,
                            'exhaustion_exit_supertrend'
                        )
                        freed = self.position_manager.available_cash - cash_before
                        if freed > 0:
                            total_freed += freed
                            exited_stocks.add(stock_name)
                        state['seg_c_exited'] = True
                        logger.info(f"EXHAUSTION EXIT SEG C: {stock_name} | close={close:.2f} < supertrend={supertrend:.2f} | "
                                   f"sold remaining {current_qty:.2f} qty at "
                                   f"{next_date.date()} open: {open_price:.2f}")

        if total_freed > 0:
            logger.info(f"EXHAUSTION EXIT REALLOC: Redistributing {total_freed:.2f} freed cash (exited: {exited_stocks})")
            self.allocate_to_best_er(total_freed, date, next_date, exited_stocks=exited_stocks)

    def execute_entry_stages(self, date: pd.Timestamp):
        """Execute staged entries for pending buys.
        Each stock's per-stage amount = portfolio_value * target_fraction / n_stages,
        computed once on the first stage and reused for subsequent stages."""
        portfolio_value = self.position_manager.get_portfolio_value(self.data_loader, date)

        for pending in self.position_manager.pending_buys[:]:
            n_stages = pending.get('n_stages', 3)
            if pending['stages_completed'] >= n_stages:
                continue
            if date < pending['date_added']:
                continue
            if pending.get('last_buy_date') == date:
                continue

            stock_name = pending['stock_name']
            stock_data = self.data_loader.get_data_for_date(stock_name, date)
            if stock_data is None:
                continue

            # Lock per-stage amount on first stage, reuse for subsequent stages
            if 'per_stage_amount' not in pending:
                pending['per_stage_amount'] = portfolio_value * pending['target_fraction'] / n_stages
            per_stage_amount = pending['per_stage_amount']
            reserve_amount = portfolio_value * self.cash_reserve_pct
            max_deploy = max(0, self.position_manager.available_cash - reserve_amount)
            amount = min(per_stage_amount, max_deploy)
            if amount <= 0:
                logger.warning(f"Insufficient cash for {stock_name} "
                               f"stage {pending['stages_completed'] + 1} — removing from queue")
                if pending in self.position_manager.pending_buys:
                    self.position_manager.pending_buys.remove(pending)
                continue

            success = self.position_manager.execute_buy_amount(
                stock_name, date, stock_data['open'], amount
            )
            if success:
                pending['last_buy_date'] = date
                self.position_manager.update_pending_stage(stock_name)

    def check_stop_losses(self, date: pd.Timestamp, next_date: pd.Timestamp):
        """Check stop losses (fixed and/or trailing) on current day close.
        Only for indices that completed all 3 entry stages. Exit at next day's open.
        Freed cash is reallocated to best ER_30*AbsRet_30 target."""
        pending_stocks = {p['stock_name'] for p in self.position_manager.pending_buys}

        stocks_to_close = {}
        for stock_name in list(self.position_manager.open_positions.keys()):
            if stock_name == 'CASH':
                continue
            if stock_name in pending_stocks:
                continue

            stock_data = self.data_loader.get_data_for_date(stock_name, date)
            if stock_data is not None:
                close_price = stock_data['close']

                # Supertrend stop loss for non-exhausted stocks (exhaustion_score <= threshold)
                if self.use_exhaustion_exit and stock_name not in self.exhaustion_state:
                    exhaustion_score = stock_data.get('exhaustion_score')
                    if exhaustion_score is None or pd.isna(exhaustion_score) or exhaustion_score <= self.exhaustion_threshold:
                        supertrend = stock_data.get('supertrend_22_4')
                        if supertrend is not None and pd.notna(supertrend) and close_price < supertrend:
                            stocks_to_close[stock_name] = 'supertrend_stop_loss'
                            logger.info(f"SUPERTREND STOP LOSS: {stock_name} | close={close_price:.2f} < "
                                       f"supertrend_22_4={supertrend:.2f} | exhaustion_score="
                                       f"{exhaustion_score if exhaustion_score is not None and pd.notna(exhaustion_score) else 'N/A'}")
                            continue

                if self.use_trailing_stop:
                    if self.position_manager.check_trailing_stop_loss(
                        stock_name, close_price, self.trailing_stop_pct
                    ):
                        stocks_to_close[stock_name] = 'trailing_stop_loss'
                        continue

                if self.use_fixed_stop and self.position_manager.check_stop_loss(
                    stock_name, close_price, self.stop_loss_pct
                ):
                    stocks_to_close[stock_name] = 'fixed_stop_loss'

        total_freed = 0.0

        for stock_name, reason in stocks_to_close.items():
            next_data = self.data_loader.get_data_for_date(stock_name, next_date)
            if next_data is not None:
                open_price = next_data['open']
                cash_before = self.position_manager.available_cash

                use_partial_exit = False
                exit_pct = 1.0

                if reason == 'trailing_stop_loss' and self.partial_exit_on_trailing_stop:
                    use_partial_exit = True
                    exit_pct = self.trailing_stop_exit_pct
                elif reason == 'fixed_stop_loss' and self.partial_exit_on_fixed_stop:
                    use_partial_exit = True
                    exit_pct = self.fixed_stop_exit_pct

                if use_partial_exit:
                    total_qty = self.position_manager.get_total_quantity(stock_name)
                    qty_to_sell = total_qty * exit_pct

                    self.position_manager.close_partial_position(
                        stock_name, qty_to_sell, next_date, open_price,
                        f'{reason}_partial_{int(exit_pct*100)}pct'
                    )

                    reason_text = {"trailing_stop_loss": "TRAILING STOP LOSS", "fixed_stop_loss": "FIXED STOP LOSS", "supertrend_stop_loss": "SUPERTREND STOP LOSS"}.get(reason, reason.upper())
                    logger.info(f"{reason_text} HIT (PARTIAL EXIT {exit_pct*100:.0f}%): {stock_name} | "
                               f"Checked on {date.date()} close | "
                               f"Exit {qty_to_sell:.2f}/{total_qty:.2f} shares at {next_date.date()} open: {open_price:.2f}")
                else:
                    self.position_manager.close_all_positions(stock_name, next_date, open_price, reason)
                    reason_text = {"trailing_stop_loss": "TRAILING STOP LOSS", "fixed_stop_loss": "FIXED STOP LOSS", "supertrend_stop_loss": "SUPERTREND STOP LOSS"}.get(reason, reason.upper())
                    logger.info(f"{reason_text} HIT (FULL EXIT): {stock_name} | Checked on {date.date()} close | "
                               f"Exit at {next_date.date()} open: {open_price:.2f}")

                cash_after = self.position_manager.available_cash
                freed = cash_after - cash_before
                if freed > 0:
                    total_freed += freed

        if total_freed > 0:
            exited_stocks = set(stocks_to_close.keys())
            logger.info(f"STOP LOSS REALLOC: Redistributing {total_freed:.2f} freed cash "
                       f"to best ER target at {next_date.date()} open (exited: {exited_stocks})")
            self.allocate_to_best_er(total_freed, date, next_date, exited_stocks=exited_stocks)

    def rebalance(self, date: pd.Timestamp, next_date: pd.Timestamp):
        """Smart rebalance: only trade the difference between current and target holdings"""
        logger.info(f"Smart rebalancing portfolio on {date.date()}")

        current_stocks = set(self.position_manager.open_positions.keys())
        current_holdings = {
            stock: self.position_manager.get_total_quantity(stock)
            for stock in current_stocks
        }

        logger.info(f"Current holdings: {len(current_holdings)} indices")

        new_selections = self.select_stocks(date)
        target_stocks = set(new_selections.keys())
        logger.info(f"Target holdings: {len(target_stocks)} indices")

        stocks_to_keep = current_stocks & target_stocks
        stocks_to_sell = current_stocks - target_stocks - {'CASH'}
        stocks_to_buy = target_stocks - current_stocks

        logger.info(f"Rebalance plan: Keep {len(stocks_to_keep)}, "
                   f"Sell {len(stocks_to_sell)}, Buy {len(stocks_to_buy)}")

        # Step 1: Sell indices no longer selected
        for stock_name in stocks_to_sell:
            next_data = self.data_loader.get_data_for_date(stock_name, next_date)
            if next_data is not None:
                open_price = next_data['open']
                self.position_manager.close_all_positions(stock_name, next_date, open_price, 'rebalance')
                logger.info(f"REBALANCE SELL: {stock_name} - no longer in selection")

        # Step 2: Clean up all old pending buys — fresh start on each rebalance
        self.position_manager.pending_buys = []

        # Step 3: Compute per-stock target values and collect shortfalls
        portfolio_value = self.position_manager.get_portfolio_value(self.data_loader, date)
        target_invest = portfolio_value * (1.0 - self.cash_reserve_pct)

        for stock_name in stocks_to_keep:
            if stock_name == 'CASH':
                continue
            logger.info(f"REBALANCE KEEP: {stock_name} - "
                       f"maintaining {current_holdings[stock_name]:.2f} shares")

        # First pass: compute all shortfalls
        shortfalls = {}  # stock_name -> (shortfall, target_value, current_value, action)
        for stock_name in (stocks_to_keep | stocks_to_buy):
            if stock_name == 'CASH':
                continue
            target_value = target_invest * new_selections[stock_name]
            invested_pct = (target_value / portfolio_value * 100) if portfolio_value > 0 else 0
            if invested_pct < self.min_invested_pct:
                logger.info(f"SKIP {stock_name}: invested_pct {invested_pct:.2f}% < "
                            f"min_invested_pct {self.min_invested_pct}% — keeping as cash")
                continue

            current_value = 0.0
            if stock_name in stocks_to_keep:
                stock_data = self.data_loader.get_data_for_date(stock_name, date)
                if stock_data is not None:
                    qty = self.position_manager.get_total_quantity(stock_name)
                    current_value = qty * stock_data['close']

            shortfall = max(0.0, target_value - current_value)
            if shortfall > 0 and portfolio_value > 0:
                action = "BUY" if stock_name in stocks_to_buy else "TOP-UP"
                shortfalls[stock_name] = (shortfall, target_value, current_value, action)

        total_shortfall = sum(s[0] for s in shortfalls.values())
        available_cash = self.position_manager.available_cash
        reserve_amount = portfolio_value * self.cash_reserve_pct

        # Second pass: add pending buys — if cash < shortfall, distribute cash by vol weights
        if total_shortfall > 0 and portfolio_value > 0:
            if available_cash < total_shortfall and available_cash > 0:
                # Cash-limited: distribute available cash proportionally by volatility weights
                buy_weights = {s: new_selections[s] for s in shortfalls}
                total_weight = sum(buy_weights.values())

                logger.info(f"CASH LIMITED: available={available_cash:.2f} < shortfall={total_shortfall:.2f} "
                           f"— distributing cash by volatility weights")

                for stock_name, (shortfall, target_value, current_value, action) in shortfalls.items():
                    allocated = available_cash * (buy_weights[stock_name] / total_weight)
                    n_stages, alloc_mult = self._determine_entry_params(stock_name, date)
                    adjusted_alloc = allocated * alloc_mult
                    target_fraction = adjusted_alloc / portfolio_value
                    self.position_manager.add_pending_buy(stock_name, next_date, target_fraction, n_stages)
                    logger.info(f"REBALANCE {action}: {stock_name} (target={target_value:.2f}, "
                               f"current={current_value:.2f}, shortfall={shortfall:.2f}, "
                               f"allocated={allocated:.2f}, adj_alloc={adjusted_alloc:.2f}, "
                               f"target_fraction={target_fraction:.4f}, stages={n_stages}) "
                               f"- adding to staged entry queue (vol-weighted)")
            else:
                # Enough cash: use full shortfall amounts
                for stock_name, (shortfall, target_value, current_value, action) in shortfalls.items():
                    n_stages, alloc_mult = self._determine_entry_params(stock_name, date)
                    adjusted_shortfall = shortfall * alloc_mult
                    target_fraction = adjusted_shortfall / portfolio_value
                    self.position_manager.add_pending_buy(stock_name, next_date, target_fraction, n_stages)
                    logger.info(f"REBALANCE {action}: {stock_name} (target={target_value:.2f}, "
                               f"current={current_value:.2f}, shortfall={shortfall:.2f}, "
                               f"adj_shortfall={adjusted_shortfall:.2f}, "
                               f"target_fraction={target_fraction:.4f}, stages={n_stages}) "
                               f"- adding to staged entry queue")

        self.current_selections = new_selections
        self.last_rebalance_date = date

        # Record rebalance history
        for stock_name in stocks_to_sell:
            self.rebalance_history.append({
                'rebalance_date': date.date(),
                'stock': stock_name,
                'action': 'SELL',
                'weight': 0.0,
                'portfolio_value': portfolio_value,
            })
        for stock_name in stocks_to_keep:
            if stock_name == 'CASH':
                continue
            self.rebalance_history.append({
                'rebalance_date': date.date(),
                'stock': stock_name,
                'action': 'KEEP',
                'weight': new_selections.get(stock_name, 0.0),
                'portfolio_value': portfolio_value,
            })
        for stock_name in stocks_to_buy:
            self.rebalance_history.append({
                'rebalance_date': date.date(),
                'stock': stock_name,
                'action': 'BUY',
                'weight': new_selections.get(stock_name, 0.0),
                'portfolio_value': portfolio_value,
            })

        logger.info(f"Rebalance complete. Portfolio: {portfolio_value:.2f} | "
                   f"Target invest: {target_invest:.2f} | Total shortfall: {total_shortfall:.2f} | "
                   f"Cash available: {available_cash:.2f} | "
                   f"Cash reserve target: {reserve_amount:.2f} ({self.cash_reserve_pct*100:.0f}%)")

    def run(self, start_date: str, end_date: str = None):
        """Run backtest"""
        start_date = pd.to_datetime(start_date)
        end_date = pd.to_datetime(end_date) if end_date else pd.Timestamp.now()

        logger.info(f"Starting backtest from {start_date.date()} to {end_date.date()}")
        logger.info(f"Initial capital: {self.position_manager.initial_capital}")
        fixed_info = f", fixed_stop_loss={self.stop_loss_pct*100}% (enabled)" if self.use_fixed_stop else ", fixed_stop_loss (disabled)"
        trailing_info = f", trailing_stop={self.trailing_stop_pct*100}% (enabled)" if self.use_trailing_stop else ""
        partial_exit_info = ""
        if self.partial_exit_on_fixed_stop:
            partial_exit_info += f", partial_exit_fixed_stop={self.fixed_stop_exit_pct*100}%"
        if self.partial_exit_on_trailing_stop:
            partial_exit_info += f", partial_exit_trailing_stop={self.trailing_stop_exit_pct*100}%"

        exhaustion_info = ""
        if self.use_exhaustion_exit:
            exhaustion_info = (f", exhaustion_exit(threshold={self.exhaustion_threshold}, "
                              f"seg_a={self.exhaustion_seg_a_pct*100:.0f}%@MA10, "
                              f"seg_b={self.exhaustion_seg_b_pct*100:.0f}%@MA25, "
                              f"seg_c=remaining@supertrend)")

        logger.info(f"Parameters: n_index={self.n_index}, "
                   f"rebalance_days={self.rebalance_days}{fixed_info}"
                   f"{trailing_info}{partial_exit_info}, "
                   f"cash_reserve={self.cash_reserve_pct*100}%, "
                   f"slippage={self.slippage_pct*100:.3f}%"
                   f"{exhaustion_info}")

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

            # Calculate daily PnL
            portfolio_value = self.position_manager.get_portfolio_value(
                self.data_loader, date
            )

            # Portfolio-level trailing stop — sell 50% of all if drawdown >= 10%
            self.check_portfolio_trailing_stop(date, next_date, portfolio_value)

            # Check exhaustion-based dynamic exits (segments A/B/C)
            self.check_exhaustion_exits(date, next_date)

            # Check stop losses
            self.check_stop_losses(date, next_date)

            # Check if rebalance needed
            if self.last_rebalance_date is not None:
                days_since_rebalance = (date - self.last_rebalance_date).days
                if days_since_rebalance >= self.rebalance_days:
                    self.rebalance(date, next_date)

            # Record daily stats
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

            if i % 10 == 0:
                logger.info(f"Date: {date.date()} | Portfolio Value: {portfolio_value:.2f} | "
                           f"Return: {daily_return:.2f}%")

        logger.info("Backtest completed")
        self.generate_reports()

    def generate_reports(self):
        """Generate backtest reports"""
        pnl_df = pd.DataFrame(self.daily_pnl)
        pnl_df.to_csv('daily_pnl.csv', index=False)
        logger.info("Daily PnL saved to daily_pnl.csv")

        last_date = pnl_df.iloc[-1]['date'] if not pnl_df.empty else None
        run_date = pd.Timestamp(datetime.now().date())
        holdings_df = self.position_manager.get_holdings_summary(run_date)
        holdings_df = holdings_df.rename(columns={'stock': 'symbol', 'date': 'date_yymmdd'})
        total_invested = holdings_df['invested'].sum()
        holdings_df['allocation'] = (holdings_df['invested'] / total_invested * 100).round(2) if total_invested else 0.0
        is_rebalancing_day = False
        if self.rebalance_history and last_date is not None:
            last_rb_date = max(r['rebalance_date'] for r in self.rebalance_history)
            is_rebalancing_day = (pd.Timestamp(last_rb_date).date() == pd.Timestamp(last_date).date())
        holdings_df['is_rebalancing'] = is_rebalancing_day

        holdings_df.to_csv('current_holdings.csv', index=False)
        logger.info("Current holdings saved to current_holdings.csv")

        closed_trades = []
        for pos in self.position_manager.closed_positions:
            closed_trades.append({
                'trade_id': pos.trade_id,
                'stock': pos.stock_name,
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

        # Save rebalance history
        rebalance_df = pd.DataFrame(self.rebalance_history)
        rebalance_df['invested_pct'] = (rebalance_df['weight'] * 100).round(2)
        rebalance_df['isRebalancing'] = rebalance_df['action'].isin(['BUY', 'KEEP'])
        rebalance_df.to_csv('rebalance_history.csv', index=False)
        logger.info("Rebalance history saved to rebalance_history.csv")

        if self.s3_aux_path:
            s3 = self.data_loader.s3_client
            bucket = self.data_loader.s3_bucket
            for filename, df in [
                ('daily_pnl.csv', pnl_df),
                ('current_holdings.csv', holdings_df),
                ('closed_trades.csv', trades_df),
                ('rebalance_history.csv', rebalance_df),
            ]:
                buf = io.StringIO()
                df.to_csv(buf, index=False)
                key = f"{self.s3_aux_path}{filename}"
                s3.put_object(Bucket=bucket, Key=key, Body=buf.getvalue())
                logger.info(f"Uploaded {filename} to s3://{bucket}/{key}")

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

    from config import config

    data_loader = DataLoader(
        s3_bucket=config['s3_bucket'],
        s3_index_prefix=config['S3_SOURCE_FILE_PATH'],
        index_list_path=config.get('SYMBOL_REFERANCE_FILE', 'index_list.csv'),
    )
    data_loader.load_data()

    backtester = Backtester(
        data_loader=data_loader,
        initial_capital=config['initial_capital'],
        n_index=config['n_index'],
        rebalance_days=config['rebalance_days'],
        stop_loss_pct=config['stop_loss_pct'],
        use_fixed_stop=config.get('use_fixed_stop', True),
        slippage_pct=config['slippage_pct'],
        use_trailing_stop=config.get('use_trailing_stop', False),
        trailing_stop_pct=config.get('trailing_stop_pct'),
        partial_exit_on_fixed_stop=config.get('partial_exit_on_fixed_stop', False),
        partial_exit_on_trailing_stop=config.get('partial_exit_on_trailing_stop', False),
        fixed_stop_exit_pct=config.get('fixed_stop_exit_pct', 0.50),
        trailing_stop_exit_pct=config.get('trailing_stop_exit_pct', 0.50),
        cash_reserve_pct=config.get('cash_reserve_pct', 0.0),
        use_exhaustion_exit=config.get('use_exhaustion_exit', True),
        exhaustion_threshold=config.get('exhaustion_threshold', 3.0),
        exhaustion_seg_a_pct=config.get('exhaustion_seg_a_pct', 0.20),
        exhaustion_seg_b_pct=config.get('exhaustion_seg_b_pct', 0.20),
    )

    backtester.run(
        start_date=config['start_date'],
        end_date=config['end_date']
    )


if __name__ == "__main__":
    main()
