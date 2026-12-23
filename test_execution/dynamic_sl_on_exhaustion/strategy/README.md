# Index Backtesting System with Dynamic Stop Loss on Exhaustion

A Python-based backtesting system for index selection with supertrend filtering, ER-weighted allocation, exhaustion-based dynamic stop losses, and smart reallocation. Data is sourced from AWS S3.

## Strategy Overview

### Stock Selection (Rebalancing)
1. **Range Consolidation Filter** (optional): Keep only indices where `close > range_con_31` (or configured column)
2. **Ranking**: Select top N indices by `final_ranking`
3. **Supertrend Filter**: Keep only indices where `close > supertrend_22_4`
4. **Allocation**: Weight positions by `final_allocation` from data (falls back to equal weight if unavailable)

### Entry Rules
- Gradual staged entry over 3 or 7 trading days (determined by `average_of_mean_median_return_30` vs its 252-day average):
  - If `avg_ret_30 > 2x avg_ret_252`: 7-day entry (slower deployment)
  - Otherwise: 3-day entry (standard)
- Each stage buys an equal fraction of the target allocation at next day's open
- Cash reserve percentage is respected before deploying capital

### Exit Rules

#### 1. Exhaustion-Based Dynamic Stop Loss
When `exhaustion_score > threshold` (default 2.0), a tighter multi-segment exit activates:
- **Segment A** (20%): Sell 20% of position when `close < MA10`
- **Segment B** (20%): Sell 20% of position when `close < MA25`
- **Segment C** (remaining 60%): Sell remaining when `close < supertrend_22_4`

Once activated for a stock, stays active until the position is fully closed.

#### 2. Supertrend Stop Loss
For non-exhausted stocks (`exhaustion_score <= threshold`), exit full position when `close < supertrend_22_4`.

#### 3. Fixed Stop Loss (optional)
Exit when price drops by `stop_loss_pct` from weighted average entry price. Supports partial exits.

#### 4. Trailing Stop Loss (optional)
Tracks the highest price since entry. Exit when price drops by `trailing_stop_pct` from peak. Supports partial exits.

#### 5. Portfolio-Level Trailing Stop
If the total portfolio drops by `portfolio_trailing_stop_pct` (default 80%) from its peak, sell `portfolio_stop_sell_pct` (default 100%) of ALL holdings. Proceeds stay as cash until next rebalance.

### Smart Rebalancing
- Every `rebalance_days` (default 45), the portfolio is rebalanced:
  - **Keep** positions that remain in the new selection
  - **Sell** only stocks no longer selected
  - **Buy** only new stocks (not currently held) or top-up under-allocated existing positions
- Cash-limited scenarios distribute available cash proportionally by allocation weights

### Smart Reallocation
When positions are exited (via stop loss or exhaustion), freed cash is reallocated using the same selection logic (correlation filter, range filter, ranking, supertrend, allocation weighting):
- **Correlation filter**: Only reallocate to stocks with pairwise correlation < `realloc_corr_threshold` (default 0.5) to exited stocks
- **Weight cap**: No single stock receives more than `max_realloc_weight` (default 40%)
- **Minimum candidates**: If fewer than `min_realloc_candidates` (default 3) pass filters, cash is kept instead

## Data Source

Data is loaded from **AWS S3** (not local files). The system uses a local parquet cache for performance.

### S3 Structure
```
s3://{s3_bucket}/{S3_SOURCE_FILE_PATH}{SYMBOL}.csv
```

### Symbol List
Symbols are read from a local CSV file (`etf_list.csv` or `index_list.csv`) with a `symbol` column.

### Required Data Columns

| Column | Type | Description |
|--------|------|-------------|
| date | datetime | Trading date |
| open | float | Opening price |
| high | float | High price |
| low | float | Low price |
| close | float | Closing price |
| final_ranking | float | Ranking score (higher is better) |
| supertrend_22_4 | float | Supertrend indicator (period=22, multiplier=4) |
| final_allocation | float | Allocation weight for the index |
| ER_30 | float | Efficiency Ratio (30-day) |
| AbsRet_30 | float | Absolute Return (30-day) |
| average_of_mean_median_return_30 | float | Avg of mean/median return (30-day) |
| avg_mean_median_return_30_252 | float | 252-day average of the above |
| exhaustion_score | float | Exhaustion score for dynamic SL |
| MA10, MA25 | float | Moving averages for exhaustion exits |
| range_con_31, range_con_52 | float | Range consolidation levels |

Additional columns used: `ER_60`, `ER_90`, `combined_volatility`, `daily_return`, `MA20`, `MA50`, `MA120`, `supertrend_10_3`, `supertrend_10_3_direction`, various rolling return and strength metrics.

### Pairwise Correlation Data (optional)
Loaded from S3 at `S3_PAIR_CORRELATION_FILE_PATH`. Expected columns: `date`, `symbol_1`, `symbol_2`, `correlation`.

## Configuration

Configuration is defined in `config.py`:

```python
config = {
    "s3_bucket": "your-s3-bucket",
    "S3_SOURCE_FILE_PATH": "userwise/strategy/shubham/ADM_with_long_votality_index/etf/",
    "S3_ROLLING_CORRELATION_FILE_PATH": "...",
    "S3_PAIR_CORRELATION_FILE_PATH": "...",
    "SYMBOL_REFERANCE_FILE": "etf_list.csv",
    "initial_capital": 10000000,
    "n_index": 10,
    "rebalance_days": 45,
    "stop_loss_pct": 0.15,
    "use_fixed_stop": False,
    "use_trailing_stop": False,
    "trailing_stop_pct": 0.15,
    "partial_exit_on_fixed_stop": False,
    "partial_exit_on_trailing_stop": True,
    "fixed_stop_exit_pct": 1,
    "trailing_stop_exit_pct": 1,
    "cash_reserve_pct": 0.00,
    "vol_guard_deploy_pct": 0.70,
    "slippage_pct": 0.0025,
    "start_date": "2018-01-01",
    "end_date": "2026-03-09",
    "n_realloc_targets": 7,
    "min_realloc_candidates": 3,
    "max_realloc_weight": 0.40,
    "portfolio_trailing_stop_pct": 0.80,
    "portfolio_stop_sell_pct": 1.0,
    "use_exhaustion_exit": True,
    "exhaustion_threshold": 2.0,
    "exhaustion_seg_a_pct": 0.20,
    "exhaustion_seg_b_pct": 0.20,
    "use_range_filter": True,
    "range_filter_column": "range_con_31",
    "realloc_corr_threshold": 0.5,
    "strategy_name": "Allocation on the base of Final Allocation",
}
```

A `config.json` alternative is also available for different parameter sets.

## Project Structure

```
strategy/
├── backtest.py           # Core backtesting engine (DataLoader, Position, PositionManager, Backtester)
├── config.py             # Strategy configuration (Python dict)
├── config.json           # Alternative JSON configuration
├── run_backtest.py       # CLI entry point with argument parsing
├── report.py             # PDF report generator (equity curve, drawdown, heatmap, metrics)
├── etf_list.csv          # List of ETF symbols to backtest
├── index_list.csv        # List of index symbols to backtest
├── requirements.txt      # Python dependencies
└── README.md             # This file
```

## Installation

### Prerequisites
- Python 3.8+
- AWS credentials configured (for S3 data access)

### Install Dependencies

```bash
pip install -r requirements.txt
```

**Dependencies**: pandas, numpy, openpyxl, pyarrow, boto3, python-dotenv

## Usage

### Basic Usage

```bash
python run_backtest.py
```

### With CLI Overrides

```bash
python run_backtest.py --start 2020-01-01 --end 2025-12-31
python run_backtest.py --capital 20000000 --n-index 15
python run_backtest.py --use-trailing-stop --trailing-stop 0.20
python run_backtest.py --use-exhaustion-exit --exhaustion-threshold 2.5
python run_backtest.py --no-exhaustion-exit --use-fixed-stop --stop-loss 0.10
python run_backtest.py --verbose
```

### Available CLI Arguments

| Argument | Description |
|----------|-------------|
| `--start` | Backtest start date (YYYY-MM-DD) |
| `--end` | Backtest end date (YYYY-MM-DD) |
| `--capital` | Initial capital |
| `--n-index` | Number of top indices to select |
| `--rebalance-days` | Days between rebalancing |
| `--stop-loss` | Fixed stop loss percentage |
| `--slippage` | Slippage percentage |
| `--trailing-stop` | Trailing stop loss percentage |
| `--use-fixed-stop / --no-fixed-stop` | Enable/disable fixed stop loss |
| `--use-trailing-stop / --no-trailing-stop` | Enable/disable trailing stop loss |
| `--partial-exit-fixed-stop / --no-partial-exit-fixed-stop` | Partial exit on fixed stop |
| `--partial-exit-trailing-stop / --no-partial-exit-trailing-stop` | Partial exit on trailing stop |
| `--fixed-stop-exit-pct` | Percentage to exit on fixed stop |
| `--trailing-stop-exit-pct` | Percentage to exit on trailing stop |
| `--cash-reserve-pct` | Cash reserve percentage to maintain |
| `--use-exhaustion-exit / --no-exhaustion-exit` | Enable/disable exhaustion-based dynamic SL |
| `--exhaustion-threshold` | Exhaustion score threshold |
| `--exhaustion-seg-a-pct` | % of position to exit at MA10 |
| `--exhaustion-seg-b-pct` | % of position to exit at MA25 |
| `--verbose` | Enable verbose (DEBUG) logging |

### Generate Report

After running the backtest:

```bash
python report.py
```

This generates `backtest_report.pdf` with:
- Strategy configuration summary
- Performance metrics table
- Equity curve plot
- Drawdown plot
- Rolling 3-month return chart
- Monthly returns heatmap

## Output Files

| File | Description |
|------|-------------|
| `daily_pnl.csv` | Daily portfolio value, cash, invested amount, and cumulative return % |
| `current_holdings.csv` | Open positions at end of backtest (stock, quantity, avg entry price, invested, unrealized PnL) |
| `closed_trades.csv` | All completed trades (entry/exit dates, prices, quantity, stage, PnL, return %, close reason) |
| `rebalance_history.csv` | Record of all rebalance events (date, stock, action, weight, portfolio value) |
| `backtest.log` | Detailed execution log with all trades, selections, and events |
| `backtest_report.pdf` | Multi-page PDF performance report |

## Performance Metrics

The system reports:
- **Total Return** and **CAGR**
- **Maximum Drawdown** and duration
- **Win Rate** (trade-level and monthly)
- **Average Profit/Loss** per trade
- **Best/Worst trade**
- **Monthly win/loss percentages and averages**

## Key Architecture

### DataLoader
- Loads symbol data from S3 with local parquet caching
- Creates a synthetic `CASH` instrument (constant price = 1000) for cash tracking
- Loads pairwise correlation data for correlation-aware reallocation

### PositionManager
- Manages open/closed positions with per-lot tracking
- Supports staged entry, full exit, and partial exit
- Applies slippage on both buy and sell (CASH is exempt)

### Backtester
- Orchestrates the daily loop: staged entries, portfolio stop, exhaustion exits, stop losses, rebalancing
- Maintains exhaustion state per stock across the holding period
- Smart reallocation of freed cash with correlation filtering and weight capping

## Notes

- The system creates a `.cache/` directory for parquet caches of S3 data
- A `.env` file is loaded at startup for AWS credentials (via `python-dotenv`)
- Higher `final_ranking` is better for selection
- All stop loss checks use close price, but exits execute at next day's open
- Slippage is applied as +0.25% on buys and -0.25% on sells (configurable)
- CASH positions are exempt from slippage and stop losses
