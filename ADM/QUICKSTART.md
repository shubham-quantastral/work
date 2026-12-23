# Quick Start Guide

## Option 1: Use Sample Data (Recommended for Testing)

If you want to test the backtest system first with sample data:

```bash
# 1. Install dependencies
pip install -r requirements.txt

# 2. Create sample data
python create_sample_data.py

# 3. Run backtest
python backtest.py
```

This will:
- Create sample ETF and EQ data files
- Generate a mapping file
- Run a full year backtest (2024)
- Generate reports: `daily_pnl.csv`, `current_holdings.csv`, `closed_trades.csv`

## Option 2: Use Your Own Data

### Step 1: Prepare Your Data Folders

Create two folders in the project directory:
```
c:\quant_work\ADM\
├── eft/    # Put your ETF Excel files here
└── eq/     # Put your EQ Excel files here
```

### Step 2: Prepare ETF/EQ Data Files

Each Excel file should have these columns:

| date | open | high | low | close | final_ranking | zscore_final_ranking |
|------|------|------|-----|-------|---------------|----------------------|

**Important**:
- File names (without .xlsx) are used as stock identifiers
- All files must have the same column names
- Dates should be in datetime format

### Step 3: Create Mapping File

Create `etf_eq_mapping.xlsx` with columns:

| etf_name | eq_name |
|----------|---------|

**Example**:
```
etf_name    | eq_name
------------|----------
NIFTY_50    | RELIANCE
NIFTY_50    | TCS
NIFTY_50    | INFY
BANK_NIFTY  | HDFCBANK
BANK_NIFTY  | ICICIBANK
```

### Step 4: Configure Backtest

Edit `config.json` to set your parameters:

```json
{
  "etf_folder": "eft",
  "eq_folder": "eq",
  "mapping_file": "etf_eq_mapping.xlsx",
  "initial_capital": 1000000,
  "n_etf": 5,
  "n_eq_per_etf": 3,
  "rebalance_days": 30,
  "stop_loss_pct": 0.10,
  "slippage_pct": 0.001,
  "start_date": "2024-01-01",
  "end_date": "2024-12-31"
}
```

**Key Parameters**:
- `initial_capital`: Starting capital (default: 10 lakhs)
- `n_etf`: Number of top ETFs to select (default: 5)
- `n_eq_per_etf`: Number of EQ stocks per ETF (default: 3)
- `rebalance_days`: Days between rebalancing (default: 30)
- `stop_loss_pct`: Stop loss percentage (default: 0.10 = 10%)
- `slippage_pct`: Slippage on trades (default: 0.001 = 0.1%)
- `start_date`: Backtest start date
- `end_date`: Backtest end date

### Step 5: Install Dependencies

```bash
pip install -r requirements.txt
```

### Step 6: Run Backtest

```bash
python backtest.py
```

## Understanding the Output

### 1. Console Output

You'll see real-time logs of:
- Stock selections
- Buy/sell orders
- Stop loss triggers
- Daily portfolio values
- Final performance summary

### 2. daily_pnl.csv

Track your portfolio performance day by day:
- Portfolio value
- Cash available
- Amount invested
- Return percentage

### 3. current_holdings.csv

See what positions are still open:
- Stock name
- Quantity held
- Average entry price
- Total invested
- Unrealized P&L

### 4. closed_trades.csv

Review all completed trades:
- Entry and exit dates
- Entry and exit prices
- Profit/Loss
- Return percentage
- Which buying stage (1, 2, or 3)

### 5. backtest.log

Detailed log file with all events

## Strategy Explanation

### How It Works

1. **Selection Phase** (Every 30 days):
   - Select top 5 ETFs by `final_ranking`
   - For each ETF, select top 3 EQ stocks by `final_ranking`
   - Total: Up to 15 EQ stocks

2. **Entry Phase** (3 days):
   - Day 1: Buy 33% position at next day's open
   - Day 2: Buy 33% position at next day's open
   - Day 3: Buy 33% position at next day's open

3. **Holding Phase**:
   - Monitor all positions daily
   - Check for 10% stop loss trigger
   - Exit at next day's open if stop loss hit

4. **Smart Rebalance** (Every 30 days):
   - Select new stocks based on current rankings
   - Keep positions that remain in selection
   - Sell only stocks no longer selected
   - Buy only new stocks (not currently held)
   - Restart entry phase for new stocks

## Example Run

```bash
$ python backtest.py

2024-02-06 10:30:00 - INFO - Loading ETF data...
2024-02-06 10:30:01 - INFO - Loading EQ data...
2024-02-06 10:30:02 - INFO - Loaded 5 ETF stocks and 21 EQ stocks
2024-02-06 10:30:02 - INFO - Starting backtest from 2024-01-01 to 2024-12-31
2024-02-06 10:30:02 - INFO - Initial capital: 1000000.0
2024-02-06 10:30:02 - INFO - Selecting stocks for 2024-01-01
2024-02-06 10:30:02 - INFO - Selected top 5 ETFs: [...]
2024-02-06 10:30:02 - INFO - Selected 15 EQ stocks: [...]
2024-02-06 10:30:02 - INFO - BUY: TECH_STOCK_A | Stage 1 | Qty: 3300.00 | Price: 100.00
...
2024-02-06 10:30:30 - INFO - Backtest completed

==================================================
BACKTEST SUMMARY
==================================================
Initial Capital: 1000000.00
Final Portfolio Value: 1150000.00
Total Return: 15.00%
Total Trades: 180
Winning Trades: 108
Losing Trades: 72
Win Rate: 60.00%
...
```

## Troubleshooting

### No stocks selected
- Check that your data dates overlap with `start_date`
- Verify `final_ranking` column exists in all files

### Insufficient cash
- Reduce `n_etf` or `n_eq_per_etf`
- Increase `initial_capital`

### File not found errors
- Check folder names: `eft` and `eq`
- Verify mapping file exists: `etf_eq_mapping.xlsx`
- Ensure file names match between data and mapping

## Next Steps

After running the backtest:

1. Analyze the results in CSV files
2. Adjust parameters in `config.json`
3. Re-run with different settings
4. Compare performance metrics

## Tips

- Start with sample data to understand the system
- Use smaller `n_etf` and `n_eq_per_etf` for testing
- Check `backtest.log` for detailed execution flow
- Verify your data quality before running long backtests
