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
from dotenv import load_dotenv

load_dotenv()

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
                 s3_eq_prefix: str = None,
                 s3_constituent_prefix: str = None,
                 constituent_col_eq: str = 'Symbol',
                 constituent_col_etf: str = 'index_name'):
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(exist_ok=True)
        self.s3_bucket = s3_bucket
        self.s3_index_prefix = s3_index_prefix
        self.s3_eq_prefix = s3_eq_prefix
        self.s3_constituent_prefix = s3_constituent_prefix
        self.constituent_col_eq = constituent_col_eq
        self.constituent_col_etf = constituent_col_etf
        self.index_list_path = index_list_path
        self.s3_client = boto3.client('s3')
        self.index_data = {}
        self.eq_data = {}
        self.constituent_map = {}

    def load_data(self):
        """Load all index data files from S3"""
        logger.info("Loading index data from S3...")
        self._load_index_data()
        self._create_cash_stock()
        logger.info(f"Loaded {len(self.index_data)} index instruments")

        self._load_constituent_map()
        self._load_eq_data()

    def _load_cached_or_s3(self, s3_key: str, folder_tag: str) -> pd.DataFrame:
        """Load from local parquet cache if fresh, otherwise download CSV from S3 and cache it."""
        stem = s3_key.split('/')[-1].replace('.csv', '')
        cache_file = self.cache_dir / f"{folder_tag}_{stem}_v7.parquet"

        head = self.s3_client.head_object(Bucket=self.s3_bucket, Key=s3_key)
        s3_mtime = head['LastModified'].timestamp()

        if cache_file.exists() and cache_file.stat().st_mtime >= s3_mtime:
            return pd.read_parquet(cache_file)

        obj = self.s3_client.get_object(Bucket=self.s3_bucket, Key=s3_key)
        csv_bytes = obj['Body'].read()

        cols = ['date', 'open', 'high', 'low', 'close', 'final_ranking',
                'supertrend', 'ER_30', 'ER_60', 'ER_90', 'AbsRet_30',
                'average_of_mean_median_30', 'average_of_mean_median_90',
                'average_of_mean_median_return_30', 'combined_volatility',
                'avg_mean_median_return_30_252', 'range_con_31', 'range_con_52']
        df = pd.read_csv(io.BytesIO(csv_bytes), usecols=cols)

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
            'supertrend': 0.0,
            'ER_30': 0.0,
            'ER_60': 0.0,
            'ER_90': 0.0,
            'AbsRet_30': 0.0,
            'average_of_mean_median_30': 0.0,
            'average_of_mean_median_90': 0.0,
            'average_of_mean_median_return_30': 0.0,
            'combined_volatility': 0.0,
            'avg_mean_median_return_30_252': 0.0,
            'range_con_31': 0.0,
            'range_con_52': 0.0,
        })
        self.index_data['CASH'] = cash_df
        logger.info(f"Created synthetic CASH instrument (OHLC=1000) with {len(all_dates)} dates")

    def _load_constituent_map(self):
        """Load ETF -> constituent EQ mapping from the latest CSV in S3_PREFIX_CONSTITUENT."""
        if not self.s3_constituent_prefix:
            logger.info("No constituent prefix configured — skipping constituent loading")
            return

        try:
            resp = self.s3_client.list_objects_v2(
                Bucket=self.s3_bucket, Prefix=self.s3_constituent_prefix)
            csv_files = [obj for obj in resp.get('Contents', []) if obj['Key'].endswith('.csv')]
            if not csv_files:
                logger.warning(f"No CSV files found under {self.s3_constituent_prefix}")
                return

            # Pick the latest file by LastModified
            latest = max(csv_files, key=lambda x: x['LastModified'])
            s3_key = latest['Key']
            logger.info(f"Loading constituent mapping from {s3_key}")

            obj = self.s3_client.get_object(Bucket=self.s3_bucket, Key=s3_key)
            df = pd.read_csv(io.BytesIO(obj['Body'].read()))

            for etf_name, group in df.groupby(self.constituent_col_etf):
                eq_list = group[self.constituent_col_eq].dropna().str.strip().tolist()
                self.constituent_map[etf_name] = eq_list

            total_eqs = sum(len(v) for v in self.constituent_map.values())
            logger.info(f"Loaded constituent mapping: {len(self.constituent_map)} ETFs -> {total_eqs} total EQs")
        except Exception as e:
            logger.error(f"Error loading constituent map: {e}")

    def _load_eq_data(self):
        """Load EQ data for all constituent symbols found in constituent_map."""
        if not self.s3_eq_prefix or not self.constituent_map:
            return

        all_eq_symbols = set()
        for eq_list in self.constituent_map.values():
            all_eq_symbols.update(eq_list)

        logger.info(f"Loading data for {len(all_eq_symbols)} unique EQ symbols...")
        for eq_symbol in all_eq_symbols:
            s3_key = f"{self.s3_eq_prefix}{eq_symbol}.csv"
            try:
                self.eq_data[eq_symbol] = self._load_cached_or_s3(s3_key, 'eq')
            except Exception as e:
                logger.error(f"Error loading EQ file {s3_key}: {e}")

        logger.info(f"Loaded {len(self.eq_data)} EQ instruments")

    def get_constituents_for_etf(self, etf_symbol: str) -> list:
        """Return list of constituent EQ symbols for an ETF (only those with loaded data)."""
        candidates = self.constituent_map.get(etf_symbol, [])
        return [eq for eq in candidates if eq in self.eq_data]

    def get_data_for_date(self, stock_name: str, date: pd.Timestamp):
        """Get data for a specific date — checks index_data first, then eq_data."""
        # Check ETF data
        if stock_name in self.index_data:
            df = self.index_data[stock_name]
            mask = df['date'] == date
            if mask.any():
                return df[mask].iloc[0]

        # Check EQ data
        if stock_name in self.eq_data:
            df = self.eq_data[stock_name]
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
                 profit_take_pct: float = 0.30,
                 profit_take_sell_pct: float = 0.30,
                 force_action_reduce_pct: float = 0.30,
                 cash_reserve_pct: float = 0.0,
                 n_realloc_targets: int = 5,
                 portfolio_trailing_stop_pct: float = 0.10,
                 portfolio_stop_sell_pct: float = 0.50,
                 min_realloc_candidates: int = 3,
                 max_realloc_weight: float = 0.25,
                 range_con_col: str = 'range_con_31',
                 n_eq_per_etf: int = 5):
        self.data_loader = data_loader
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
        self.profit_take_pct = profit_take_pct
        self.profit_take_sell_pct = profit_take_sell_pct
        self.force_action_reduce_pct = force_action_reduce_pct
        self.range_con_col = range_con_col
        self.n_eq_per_etf = n_eq_per_etf

        self.daily_pnl = []
        self.rebalance_history = []
        self.range_con_filter_history = []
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

    def select_stocks(self, date: pd.Timestamp) -> Dict[str, float]:
        """Select top N indices, filter by supertrend, allocate by ER score.

        1. Rank all indices by final_ranking, take top n_index
        2. Supertrend filter: keep only those with close > supertrend
        3. ER-weighted allocation: score = 0.5*ER_30 + 0.3*ER_60 + 0.2*ER_90
        """
        logger.info(f"Selecting indices for {date.date()}")

        # Step 0: Filter by range_con_31 — only keep stocks whose close > range_con_31
        eligible_stocks = []
        for index_name, index_df in self.data_loader.index_data.items():
            if index_name == 'CASH':
                continue
            row = index_df[index_df['date'].dt.date == date.date()]
            if row.empty:
                continue
            row_data = row.iloc[0]
            close = row_data['close']
            range_con_31 = row_data.get(self.range_con_col)
            if range_con_31 is None or pd.isna(range_con_31):
                eligible_stocks.append(index_name)
                continue
            if close > range_con_31:
                eligible_stocks.append(index_name)
                self.range_con_filter_history.append({
                    'date': date, 'stock': index_name, 'context': 'REBALANCE',
                    'result': 'PASS', 'close': close,
                    'range_con_col': self.range_con_col, 'range_con_value': range_con_31,
                })
                logger.info(f"RANGE_CON PASS: {index_name} | close={close:.2f} > {self.range_con_col}={range_con_31:.2f}")
            else:
                self.range_con_filter_history.append({
                    'date': date, 'stock': index_name, 'context': 'REBALANCE',
                    'result': 'FAIL', 'close': close,
                    'range_con_col': self.range_con_col, 'range_con_value': range_con_31,
                })
                logger.info(f"RANGE_CON FAIL: {index_name} | close={close:.2f} <= {self.range_con_col}={range_con_31:.2f} — excluded")

        # Step 1: Rank by final_ranking (only from eligible stocks)
        index_rankings = []
        for index_name in eligible_stocks:
            index_df = self.data_loader.index_data[index_name]
            row = index_df[index_df['date'].dt.date == date.date()]
            if not row.empty:
                index_rankings.append((index_name, row.iloc[0]['final_ranking']))

        index_rankings.sort(key=lambda x: x[1], reverse=True)
        top_indices = [e[0] for e in index_rankings[:self.n_index]]
        logger.info(f"Top {self.n_index} by ranking (from {len(eligible_stocks)} eligible): {top_indices}")

        if not top_indices:
            return {}

        # Step 2: Supertrend filter — keep only close > supertrend
        filtered_indices = []
        for index_name in top_indices:
            index_df = self.data_loader.index_data[index_name]
            row = index_df[index_df['date'].dt.date == date.date()].iloc[0]

            close = row['close']
            supertrend = row.get('supertrend')

            if supertrend is not None and pd.notna(supertrend) and close > supertrend:
                filtered_indices.append(index_name)
                logger.info(f"SUPERTREND PASS: {index_name} | close={close:.2f} > supertrend={supertrend:.2f}")
            else:
                st_val = f"{supertrend:.2f}" if supertrend is not None and pd.notna(supertrend) else "N/A"
                logger.info(f"SUPERTREND FAIL: {index_name} | close={close:.2f} <= supertrend={st_val} — excluded")

        if not filtered_indices:
            logger.warning("No indices passed supertrend filter")
            return {}

        # Step 3: Inverse volatility allocation (lower vol → higher weight)
        vol_scores = {}
        for index_name in filtered_indices:
            index_df = self.data_loader.index_data[index_name]
            row = index_df[index_df['date'].dt.date == date.date()].iloc[0]

            combined_vol = row.get('combined_volatility', 0)
            if combined_vol is None or pd.isna(combined_vol) or combined_vol <= 0:
                combined_vol = 1e-6  # avoid division by zero

            vol_scores[index_name] = 1.0 / combined_vol  # inverse: lower vol → higher score

        total_score = sum(vol_scores.values())
        if total_score <= 0:
            equal_frac = 1.0 / len(filtered_indices)
            allocations = {name: equal_frac for name in filtered_indices}
            logger.warning("All volatility scores invalid — falling back to equal allocation")
        else:
            allocations = {name: score / total_score for name, score in vol_scores.items()}

        for name, frac in allocations.items():
            logger.info(f"VOL ALLOCATION: {name} | vol={1.0/vol_scores[name]:.4f} | "
                        f"inv_vol_score={vol_scores[name]:.4f} | weight={frac:.4f} ({frac*100:.1f}%)")

        return allocations

    def drill_down_to_eqs(self, etf_allocations: Dict[str, float],
                           date: pd.Timestamp,
                           exclude_symbols: set = None) -> Dict[str, float]:
        """For each selected ETF, find its top n_eq_per_etf constituent EQs
        (filtered by range_con, supertrend, ranked by final_ranking),
        and allocate the ETF's weight among them by inverse volatility.

        If an ETF has no qualifying constituents, keep the ETF itself as the target."""
        if exclude_symbols is None:
            exclude_symbols = set()

        final_allocations = {}

        for etf_name, etf_weight in etf_allocations.items():
            constituents = self.data_loader.get_constituents_for_etf(etf_name)

            if not constituents:
                # No constituent data — treat ETF as EQ
                if etf_name not in exclude_symbols:
                    final_allocations[etf_name] = final_allocations.get(etf_name, 0) + etf_weight
                    logger.info(f"DRILL-DOWN FALLBACK: {etf_name} has no constituent EQs — "
                               f"investing in ETF directly (weight={etf_weight:.4f})")
                continue

            # Filter constituents: same filters as ETF selection
            qualified_eqs = []
            for eq_symbol in constituents:
                if eq_symbol in exclude_symbols:
                    continue
                eq_data = self.data_loader.get_data_for_date(eq_symbol, date)
                if eq_data is None:
                    continue

                close = eq_data.get('close')
                if close is None or pd.isna(close):
                    continue

                # Filter: range_con
                range_con_val = eq_data.get(self.range_con_col)
                if range_con_val is not None and not pd.isna(range_con_val):
                    if close <= range_con_val:
                        logger.info(f"EQ RANGE_CON FAIL: {eq_symbol} (ETF={etf_name}) | "
                                   f"close={close:.2f} <= {self.range_con_col}={range_con_val:.2f}")
                        continue

                # Filter: supertrend
                supertrend = eq_data.get('supertrend')
                if supertrend is not None and pd.notna(supertrend) and close <= supertrend:
                    logger.info(f"EQ SUPERTREND FAIL: {eq_symbol} (ETF={etf_name}) | "
                               f"close={close:.2f} <= supertrend={supertrend:.2f}")
                    continue

                final_ranking = eq_data.get('final_ranking', 0)
                if pd.isna(final_ranking):
                    final_ranking = 0
                qualified_eqs.append((eq_symbol, final_ranking))

            if not qualified_eqs:
                # Fallback: treat the ETF itself as the investment target
                if etf_name not in exclude_symbols:
                    final_allocations[etf_name] = final_allocations.get(etf_name, 0) + etf_weight
                    logger.info(f"DRILL-DOWN FALLBACK: {etf_name} — no EQs passed filters, "
                               f"investing in ETF directly (weight={etf_weight:.4f})")
                continue

            # Rank by final_ranking, take top n_eq_per_etf
            qualified_eqs.sort(key=lambda x: x[1], reverse=True)
            top_eqs = [eq[0] for eq in qualified_eqs[:self.n_eq_per_etf]]
            logger.info(f"DRILL-DOWN: {etf_name} -> top {len(top_eqs)} EQs: {top_eqs}")

            # Allocate among top EQs by inverse volatility
            vol_scores = {}
            for eq_symbol in top_eqs:
                eq_data = self.data_loader.get_data_for_date(eq_symbol, date)
                combined_vol = eq_data.get('combined_volatility', 0)
                if combined_vol is None or pd.isna(combined_vol) or combined_vol <= 0:
                    combined_vol = 1e-6
                vol_scores[eq_symbol] = 1.0 / combined_vol

            total_vol_score = sum(vol_scores.values())
            for eq_symbol, score in vol_scores.items():
                eq_weight = etf_weight * (score / total_vol_score)
                final_allocations[eq_symbol] = final_allocations.get(eq_symbol, 0) + eq_weight
                logger.info(f"DRILL-DOWN ALLOC: {etf_name} -> {eq_symbol} | "
                           f"eq_weight={eq_weight:.4f} ({eq_weight*100:.1f}%)")

        return final_allocations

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
            supertrend = row.get('supertrend')
            if close is None or supertrend is None or pd.isna(close) or pd.isna(supertrend):
                continue
            if close <= supertrend:
                continue

            # Filter 3: range_con — close must be greater than range_con_col
            range_con_val = row.get(self.range_con_col)
            if range_con_val is not None and not pd.isna(range_con_val):
                if close <= range_con_val:
                    self.range_con_filter_history.append({
                        'date': date, 'stock': index_name, 'context': 'REALLOC',
                        'result': 'FAIL', 'close': close,
                        'range_con_col': self.range_con_col, 'range_con_value': range_con_val,
                    })
                    logger.info(f"REALLOC RANGE_CON FAIL: {index_name} | close={close:.2f} <= {self.range_con_col}={range_con_val:.2f} — skipped")
                    continue
                else:
                    self.range_con_filter_history.append({
                        'date': date, 'stock': index_name, 'context': 'REALLOC',
                        'result': 'PASS', 'close': close,
                        'range_con_col': self.range_con_col, 'range_con_value': range_con_val,
                    })

            # Filter 4 & Score: ER_30 * AbsRet_30 > 0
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
                       "(avg_mm_ret_30 <= 0 or close <= supertrend or close <= range_con_31 or ER_30*AbsRet_30 <= 0)")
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

    def allocate_to_best_er(self, amount: float, date: pd.Timestamp, next_date: pd.Timestamp):
        """Distribute freed cash across top N realloc targets by inverse volatility."""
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

        targets = self.find_best_realloc_targets(date, self.n_realloc_targets)

        if not targets:
            logger.info(f"No reallocation target found. {amount:.2f} stays as cash.")
            return

        # Compute inverse volatility weights for the targets
        vol_scores = {}
        for stock_name in targets:
            row = self.data_loader.get_data_for_date(stock_name, date)
            if row is None:
                continue
            combined_vol = row.get('combined_volatility', 0)
            if combined_vol is None or pd.isna(combined_vol) or combined_vol <= 0:
                combined_vol = 1e-6
            vol_scores[stock_name] = 1.0 / combined_vol

        if not vol_scores:
            logger.info(f"No valid volatility data for targets. {amount:.2f} stays as cash.")
            return

        total_score = sum(vol_scores.values())
        allocations = {name: score / total_score for name, score in vol_scores.items()}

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
        etf_allocations = capped

        # Drill down ETFs to constituent EQs
        current_holdings = set(self.position_manager.open_positions.keys())
        pending_stocks = {p['stock_name'] for p in self.position_manager.pending_buys}
        exclude = current_holdings | pending_stocks | {'CASH'}
        allocations = self.drill_down_to_eqs(etf_allocations, date, exclude_symbols=exclude)

        if not allocations:
            logger.info(f"No EQ targets after drill-down. {amount:.2f} stays as cash.")
            return

        logger.info(f"ER REALLOC: Distributing {amount:.2f} across {len(allocations)} targets "
                   f"by inverse volatility (max weight cap={cap*100:.0f}%)")
        for stock_name, weight in allocations.items():
            alloc_amount = amount * weight
            next_data = self.data_loader.get_data_for_date(stock_name, next_date)
            if next_data is None:
                logger.warning(f"No data for {stock_name} on {next_date.date()} — skipping")
                continue
            open_price = next_data['open']
            self.position_manager.execute_buy_amount(stock_name, next_date, open_price, alloc_amount)
            logger.info(f"  ER REALLOC: {stock_name} | weight={weight*100:.1f}% | "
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

    def check_supertrend_exits(self, date: pd.Timestamp, next_date: pd.Timestamp):
        """Exit positions where close < supertrend. Reallocate to best ER target."""
        pending_stocks = {p['stock_name'] for p in self.position_manager.pending_buys}
        stocks_to_exit = []

        for stock_name in list(self.position_manager.open_positions.keys()):
            if stock_name == 'CASH':
                continue
            if stock_name in pending_stocks:
                continue

            stock_data = self.data_loader.get_data_for_date(stock_name, date)
            if stock_data is None:
                continue

            close = stock_data['close']
            supertrend = stock_data.get('supertrend')

            if supertrend is not None and pd.notna(supertrend) and close < supertrend:
                stocks_to_exit.append(stock_name)
                logger.info(f"SUPERTREND EXIT SIGNAL: {stock_name} | close={close:.2f} < supertrend={supertrend:.2f}")

        total_freed = 0.0
        for stock_name in stocks_to_exit:
            next_data = self.data_loader.get_data_for_date(stock_name, next_date)
            if next_data is not None:
                open_price = next_data['open']
                cash_before = self.position_manager.available_cash
                self.position_manager.close_all_positions(stock_name, next_date, open_price, 'supertrend_exit')
                freed = self.position_manager.available_cash - cash_before
                if freed > 0:
                    total_freed += freed
                logger.info(f"SUPERTREND EXIT: {stock_name} | Exit at {next_date.date()} open: {open_price:.2f}")

        if total_freed > 0:
            logger.info(f"SUPERTREND EXIT REALLOC: Redistributing {total_freed:.2f} freed cash")
            self.allocate_to_best_er(total_freed, date, next_date)

    def check_profit_taking(self, date: pd.Timestamp, next_date: pd.Timestamp):
        """Sell profit_take_sell_pct of position when gain >= profit_take_pct.
        Reallocate proceeds to best ER_30*AbsRet_30 target."""
        pending_stocks = {p['stock_name'] for p in self.position_manager.pending_buys}
        stocks_to_take_profit = []

        for stock_name in list(self.position_manager.open_positions.keys()):
            if stock_name == 'CASH':
                continue
            if stock_name in pending_stocks:
                continue

            stock_data = self.data_loader.get_data_for_date(stock_name, date)
            if stock_data is None:
                continue

            close_price = stock_data['close']
            gain_pct = self.position_manager.get_unrealized_gain_pct(stock_name, close_price)

            if gain_pct >= self.profit_take_pct:
                stocks_to_take_profit.append((stock_name, gain_pct))
                logger.info(f"PROFIT TAKE SIGNAL: {stock_name} | gain={gain_pct*100:.1f}% >= {self.profit_take_pct*100:.0f}%")

        total_freed = 0.0
        for stock_name, gain_pct in stocks_to_take_profit:
            next_data = self.data_loader.get_data_for_date(stock_name, next_date)
            if next_data is not None:
                open_price = next_data['open']
                total_qty = self.position_manager.get_total_quantity(stock_name)
                qty_to_sell = total_qty * self.profit_take_sell_pct

                cash_before = self.position_manager.available_cash
                self.position_manager.close_partial_position(
                    stock_name, qty_to_sell, next_date, open_price,
                    f'profit_take_{int(self.profit_take_sell_pct*100)}pct'
                )
                freed = self.position_manager.available_cash - cash_before

                logger.info(f"PROFIT TAKE: {stock_name} | Sold {self.profit_take_sell_pct*100:.0f}% "
                           f"({qty_to_sell:.2f}/{total_qty:.2f} qty) at {next_date.date()} open: {open_price:.2f} | "
                           f"Gain: {gain_pct*100:.1f}%")

                if freed > 0:
                    total_freed += freed

        if total_freed > 0:
            logger.info(f"PROFIT TAKE REALLOC: Redistributing {total_freed:.2f} freed cash")
            self.allocate_to_best_er(total_freed, date, next_date)

    def check_force_action(self, date: pd.Timestamp, next_date: pd.Timestamp):
        """Force action: if average_of_mean_median_return_30 < 0 for any holding,
        reduce that holding by force_action_reduce_pct and keep proceeds as cash."""
        pending_stocks = {p['stock_name'] for p in self.position_manager.pending_buys}

        for stock_name in list(self.position_manager.open_positions.keys()):
            if stock_name == 'CASH':
                continue
            if stock_name in pending_stocks:
                continue

            stock_data = self.data_loader.get_data_for_date(stock_name, date)
            if stock_data is None:
                continue

            avg_mm_ret_30 = stock_data.get('average_of_mean_median_return_30')
            if avg_mm_ret_30 is not None and pd.notna(avg_mm_ret_30) and avg_mm_ret_30 < 0:
                total_qty = self.position_manager.get_total_quantity(stock_name)
                qty_to_sell = total_qty * self.force_action_reduce_pct

                if qty_to_sell <= 0:
                    continue

                next_data = self.data_loader.get_data_for_date(stock_name, next_date)
                if next_data is not None:
                    open_price = next_data['open']
                    self.position_manager.close_partial_position(
                        stock_name, qty_to_sell, next_date, open_price,
                        f'force_action_reduce_{int(self.force_action_reduce_pct*100)}pct'
                    )
                    logger.info(f"FORCE ACTION: {stock_name} | avg_mean_median_return_30={avg_mm_ret_30:.4f} < 0 | "
                               f"Reduced holding by {self.force_action_reduce_pct*100:.0f}% "
                               f"({qty_to_sell:.2f}/{total_qty:.2f} qty) at {next_date.date()} open: {open_price:.2f} | "
                               f"Proceeds kept as cash")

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

                    reason_text = "TRAILING STOP LOSS" if reason == 'trailing_stop_loss' else "FIXED STOP LOSS"
                    logger.info(f"{reason_text} HIT (PARTIAL EXIT {exit_pct*100:.0f}%): {stock_name} | "
                               f"Checked on {date.date()} close | "
                               f"Exit {qty_to_sell:.2f}/{total_qty:.2f} shares at {next_date.date()} open: {open_price:.2f}")
                else:
                    self.position_manager.close_all_positions(stock_name, next_date, open_price, reason)
                    reason_text = "TRAILING STOP LOSS" if reason == 'trailing_stop_loss' else "FIXED STOP LOSS"
                    logger.info(f"{reason_text} HIT (FULL EXIT): {stock_name} | Checked on {date.date()} close | "
                               f"Exit at {next_date.date()} open: {open_price:.2f}")

                cash_after = self.position_manager.available_cash
                freed = cash_after - cash_before
                if freed > 0:
                    total_freed += freed

        if total_freed > 0:
            logger.info(f"STOP LOSS REALLOC: Redistributing {total_freed:.2f} freed cash "
                       f"to best ER target at {next_date.date()} open")
            self.allocate_to_best_er(total_freed, date, next_date)

    def rebalance(self, date: pd.Timestamp, next_date: pd.Timestamp):
        """Smart rebalance: only trade the difference between current and target holdings"""
        logger.info(f"Smart rebalancing portfolio on {date.date()}")

        current_stocks = set(self.position_manager.open_positions.keys())
        current_holdings = {
            stock: self.position_manager.get_total_quantity(stock)
            for stock in current_stocks
        }

        logger.info(f"Current holdings: {len(current_holdings)} indices")

        etf_selections = self.select_stocks(date)
        new_selections = self.drill_down_to_eqs(etf_selections, date)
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

        # Record rebalance history
        for stock_name in stocks_to_sell:
            self.rebalance_history.append({
                'rebalance_date': date,
                'stock': stock_name,
                'action': 'SELL',
                'weight': 0.0,
                'portfolio_value': portfolio_value,
            })
        for stock_name in stocks_to_keep:
            if stock_name == 'CASH':
                continue
            self.rebalance_history.append({
                'rebalance_date': date,
                'stock': stock_name,
                'action': 'KEEP',
                'weight': new_selections.get(stock_name, 0.0),
                'portfolio_value': portfolio_value,
            })
        for stock_name in stocks_to_buy:
            self.rebalance_history.append({
                'rebalance_date': date,
                'stock': stock_name,
                'action': 'BUY',
                'weight': new_selections.get(stock_name, 0.0),
                'portfolio_value': portfolio_value,
            })

        self.current_selections = new_selections
        self.last_rebalance_date = date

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

        logger.info(f"Parameters: n_index={self.n_index}, "
                   f"rebalance_days={self.rebalance_days}{fixed_info}"
                   f"{trailing_info}{partial_exit_info}, "
                   f"profit_take={self.profit_take_pct*100}%/{self.profit_take_sell_pct*100}%, "
                   f"force_action_reduce={self.force_action_reduce_pct*100}%, "
                   f"cash_reserve={self.cash_reserve_pct*100}%, "
                   f"slippage={self.slippage_pct*100:.3f}%")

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

            # Force action: reduce holdings with negative avg_mean_median_30
            self.check_force_action(date, next_date)

            # Check supertrend exits first
            self.check_supertrend_exits(date, next_date)

            # Check stop losses
            self.check_stop_losses(date, next_date)

            # Check profit taking
            self.check_profit_taking(date, next_date)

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
        holdings_df = self.position_manager.get_holdings_summary(last_date)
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

        rebalance_df = pd.DataFrame(self.rebalance_history)
        rebalance_df.to_csv('rebalance_history.csv', index=False)
        logger.info("Rebalance history saved to rebalance_history.csv")

        range_con_df = pd.DataFrame(self.range_con_filter_history)
        range_con_df.to_csv('range_con_filter.csv', index=False)
        logger.info("Range condition filter history saved to range_con_filter.csv")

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
        s3_eq_prefix=config.get('S3_SOURCE_FILE_PATH_EQ'),
        s3_constituent_prefix=config.get('S3_PREFIX_CONSTITUENT'),
        constituent_col_eq=config.get('CONSTITUENT_SYMBOL_COL_EQ', 'Symbol'),
        constituent_col_etf=config.get('CONSTITUENT_SYMBOL_COL_ETF', 'index_name'),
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
        profit_take_pct=config.get('profit_take_pct', 0.30),
        profit_take_sell_pct=config.get('profit_take_sell_pct', 0.30),
        force_action_reduce_pct=config.get('force_action_reduce_pct', 0.30),
        cash_reserve_pct=config.get('cash_reserve_pct', 0.0),
        n_eq_per_etf=config.get('n_eq_per_etf', 5),
    )

    backtester.run(
        start_date=config['start_date'],
        end_date=config['end_date']
    )


if __name__ == "__main__":
    main()
