# Stock Backtesting System

A Python-based backtesting system for ETF → EQ stock selection strategy with gradual entry and stop-loss management.

## Strategy Overview

### Entry Rules
1. Select top N ETF stocks based on highest `final_ranking`
2. From selected ETFs, get top N EQ stocks based on highest `final_ranking`
3. Gradual entry over 3 days:
   - Day 1: Buy with 33% allocation at next day's open
   - Day 2: Buy with 33% allocation at next day's open
   - Day 3: Buy with 33% allocation at next day's open

### Exit Rules
- **Stop Loss**: If any stock drops 10% from entry price, exit at next day's open
- **Smart Rebalancing**: Every 30 days, reselect stocks but only trade the difference:
  - Keep positions that remain in new selection
  - Sell only stocks no longer selected
  - Buy only new stocks (not currently held)
  - This minimizes transaction costs and maintains continuity

## Data Structure Requirements

### Folder Structure
```
c:\quant_work\ADM\
├── eft/                    # ETF stock data files
│   ├── ETF_STOCK1.xlsx
│   ├── ETF_STOCK2.xlsx
│   └── ...
├── eq/                     # EQ stock data files
│   ├── EQ_STOCK1.xlsx
│   ├── EQ_STOCK2.xlsx
│   └── ...
├── etf_eq_mapping.xlsx     # ETF to EQ mapping file
├── backtest.py             # Main backtest script
├── config.json             # Configuration file
└── README.md               # This file
```

### ETF/EQ Data File Format

Each Excel file should contain the following columns:

| Column Name | Type | Description |
|------------|------|-------------|
| date | datetime | Trading date |
| open | float | Opening price |
| high | float | High price |
| low | float | Low price |
| close | float | Closing price |
| final_ranking | float | Ranking score (higher is better) |
| zscore_final_ranking | float | Z-score of final ranking |

**Example:**
```
date       | open  | high  | low   | close | final_ranking | zscore_final_ranking
-----------|-------|-------|-------|-------|---------------|---------------------
2024-01-01 | 100.5 | 102.3 | 99.8  | 101.2 | 85.5          | 1.23
2024-01-02 | 101.3 | 103.1 | 100.9 | 102.5 | 87.2          | 1.45
```

### ETF-EQ Mapping File Format

File: `etf_eq_mapping.xlsx`

| Column Name | Type | Description |
|------------|------|-------------|
| etf_name | string | ETF stock name (must match filename without .xlsx) |
| eq_name | string | EQ stock name (must match filename without .xlsx) |

**Example:**
```
etf_name    | eq_name
------------|----------
ETF_TECH    | STOCK_A
ETF_TECH    | STOCK_B
ETF_TECH    | STOCK_C
ETF_FINANCE | STOCK_D
ETF_FINANCE | STOCK_E
```

## Configuration

Edit `config.json` to customize backtest parameters:

```json
{
  "etf_folder": "eft",              // Folder containing ETF data
  "eq_folder": "eq",                 // Folder containing EQ data
  "mapping_file": "etf_eq_mapping.xlsx",
  "initial_capital": 1000000,        // Starting capital
  "n_etf": 5,                        // Number of top ETFs to select
  "n_eq_per_etf": 3,                 // Number of EQ stocks per ETF
  "rebalance_days": 30,              // Days between rebalancing
  "stop_loss_pct": 0.10,             // Stop loss percentage (10%)
  "slippage_pct": 0.001,             // Slippage percentage (0.1%)
  "start_date": "2024-01-01",        // Backtest start date
  "end_date": "2024-12-31"           // Backtest end date
}
```

## Installation

### Prerequisites
- Python 3.8 or higher
- pip package manager

### Install Dependencies

```bash
pip install -r requirements.txt
```

## Usage

### Basic Usage

```bash
python backtest.py
```

### With Custom Configuration

Edit the `config` dictionary in `backtest.py` or modify `config.json`:

```python
config = {
    'initial_capital': 1000000,
    'n_etf': 5,
    'n_eq_per_etf': 3,
    'start_date': '2024-01-01'
}
```

### Advanced Usage

You can also use the backtester programmatically:

```python
from backtest import DataLoader, Backtester

# Load data
data_loader = DataLoader('eft', 'eq', 'etf_eq_mapping.xlsx')
data_loader.load_data()

# Run backtest
backtester = Backtester(
    data_loader=data_loader,
    initial_capital=1000000,
    n_etf=5,
    n_eq_per_etf=3,
    rebalance_days=30,
    stop_loss_pct=0.10
)

backtester.run(start_date='2024-01-01', end_date='2024-12-31')
```

## Output Files

After running the backtest, the following files are generated:

### 1. daily_pnl.csv
Daily portfolio performance metrics

| Column | Description |
|--------|-------------|
| date | Trading date |
| portfolio_value | Total portfolio value |
| cash | Available cash |
| invested | Total invested amount |
| return_pct | Cumulative return percentage |

### 2. current_holdings.csv
Current open positions (at end of backtest)

| Column | Description |
|--------|-------------|
| stock | Stock name |
| quantity | Total shares held |
| avg_entry_price | Average entry price |
| invested | Total amount invested |
| unrealized_pnl | Unrealized profit/loss |

### 3. closed_trades.csv
All completed trades

| Column | Description |
|--------|-------------|
| stock | Stock name |
| entry_date | Entry date |
| exit_date | Exit date |
| entry_price | Entry price |
| exit_price | Exit price |
| quantity | Number of shares |
| stage | Buying stage (1, 2, or 3) |
| pnl | Profit/Loss |
| return_pct | Return percentage |

### 4. backtest.log
Detailed execution log with all trades and events

## Key Features

### Gradual Entry Strategy
- Splits capital allocation into 3 equal parts (33% each)
- Reduces entry risk and averages entry price
- Executes over 3 consecutive trading days

### Risk Management
- **Stop Loss**: Automatic 10% stop loss on individual positions
- **Position Sizing**: Controlled through staged entry
- **Smart Rebalancing**: Regular portfolio review every 30 days with intelligent position management
- **Slippage Modeling**: Realistic transaction costs (buyers pay more, sellers receive less)

### Portfolio Management
- Tracks multiple positions per stock (from different entry stages)
- Calculates individual and aggregate P&L
- Manages cash and invested capital separately

### Comprehensive Logging
- Real-time trade execution logs
- Daily portfolio valuation
- Performance summary statistics

### Smart Rebalancing
- **Intelligent Position Management**: During rebalancing, the system compares current holdings with new selections
- **Minimal Trading**: Only trades the difference between current and target positions
- **Position Continuity**: Stocks that remain in selection are kept (no unnecessary sell/buy)
- **Cost Efficiency**: Reduces transaction costs and slippage impact
- **Example**: If you hold Stock A and it's still in the new selection, you keep it instead of selling and rebuying

### Realistic Slippage Modeling
- **Buy Slippage**: When buying, execution price is higher than quoted price (default +0.1%)
- **Sell Slippage**: When selling, execution price is lower than quoted price (default -0.1%)
- **Configurable**: Adjust slippage percentage based on market conditions and stock liquidity
- **Impact**: More realistic backtest results that account for real-world trading costs

## Performance Metrics

The backtest provides the following performance statistics:

- **Total Return**: Overall portfolio return percentage
- **Win Rate**: Percentage of profitable trades
- **Average Profit per Trade**: Mean P&L across all trades
- **Max Profit/Loss**: Best and worst single trade
- **Number of Trades**: Total trades executed

## Example Workflow

1. **Prepare Data**: Place ETF and EQ Excel files in respective folders
2. **Create Mapping**: Prepare `etf_eq_mapping.xlsx` file
3. **Configure**: Edit `config.json` with desired parameters
4. **Run Backtest**: Execute `python backtest.py`
5. **Analyze Results**: Review output CSV files and logs

## Troubleshooting

### Common Issues

**Issue**: `FileNotFoundError: eft folder not found`
- **Solution**: Create `eft` and `eq` folders and add your data files

**Issue**: `KeyError: 'final_ranking'`
- **Solution**: Ensure all data files have the required columns

**Issue**: `No stocks selected`
- **Solution**: Check that dates in your data files overlap with start_date

**Issue**: `Insufficient cash to buy`
- **Solution**: Reduce `n_etf` or `n_eq_per_etf`, or increase `initial_capital`

## Notes

- File names (without .xlsx extension) are used as stock identifiers
- The system assumes higher `final_ranking` is better
- All prices should be in the same currency
- Missing data for a date will skip that stock for that day
- The system handles multiple positions per stock (from gradual entry)

## Customization

You can customize the strategy by modifying:

- **Selection Logic**: Change ranking criteria in `select_stocks()`
- **Entry Stages**: Modify allocation percentages and number of stages
- **Exit Rules**: Add additional exit conditions in `check_stop_losses()`
- **Rebalancing Frequency**: Adjust `rebalance_days` parameter

## License

This is a custom backtesting system. Use at your own risk. Always validate results before live trading.
