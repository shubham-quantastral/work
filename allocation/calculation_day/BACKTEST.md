# Backtest Documentation

## Overview

Hourly momentum-based backtest that allocates capital across 5 market-cap categories, selects stocks using a composite ranking system, and manages positions with ATR-based stop-loss and targets.

---

## Pipeline

The backtest depends on a data pipeline that must run in order:

```
main.py
  |
  |-- 1. calculate_in_days.py    --> stock_data_day/  (daily OHLCV + indicators)
  |-- 2. breadth_calculate.py    --> breadth_calculate.csv
  |-- 3. rank_calculate.py       --> core_score.csv, upmove_rank.csv, pullback_rank.csv, volatility_rank.csv
  |-- 4. main_1h.py              --> stock_data_1h/   (1H OHLCV + Supertrend + ATR)
  |-- 5. entry_rank_calculate.py --> entry_rank.csv
  |-- 6. final_score_calculate.py--> final_score.csv
  |-- 7. backtest.py             --> backtest_reports/
```

---

## Configuration (`config.py`)

| Parameter | Value | Description |
|-----------|-------|-------------|
| `INITIAL_CAPITAL` | 1,00,00,000 (1 Crore) | Starting capital |
| `BACKTEST_START` | 2025-01-01 | Backtest start date |
| `TOP_STOCKS_PER_CAP` | 3 | Max stocks held per cap category |
| `SLIPPAGE_PCT` | 0.0025 (0.25%) | Slippage applied on every entry and exit |
| `HOURLY_TIMESTAMPS` | 09:15, 10:15, 11:15, 12:15, 13:15, 14:15, 15:15 | Bars evaluated each trading day |

---

## Data Sources

### 1. Universe (`nifty_stock_universe.csv`)
Maps each stock to one or more cap categories:
- Large Cap, Mid Cap, Small Cap, Micro Cap, Nifty 100

### 2. 1-Hour Stock Data (`stock_data_1h/`)
Per-stock CSV with columns:
- `date`, `open`, `high`, `low`, `close`, `volume`
- `Supertrend_1H` — Supertrend(period=10, multiplier=2.5) using Wilder's RMA
- `ST_Distance` — `(Close - Supertrend) / Close` (ratio, not percentage)
- `ATR_14` — 14-period Average True Range (simple rolling mean)

Generated from 5-minute data (S3) resampled to 1-hour bars.

### 3. Breadth Data (`breadth_calculate.csv`)
Daily data indexed by `DATE_YYMMDD`, contains:
- `large_cap_5`, `large_cap_90` (and same for mid/small/micro/nifty_100) — breadth values (0 to 1)
- `large_cap_allocation` (and same for others) — percentage allocation per cap (sums to 100%)

Breadth = fraction of stocks in that cap where today's close > close N days ago.
Allocation = weighted score (0.6 * breadth_90 + 0.4 * breadth_5), normalized to 100%.

### 4. Final Score (`final_score.csv`)
- Rows = stock symbols
- Columns = `"YYYY-MM-DD HH:MM"` (7 hourly timestamps per day)
- Values = `Core_Score * Entry_Rank`
  - `Core_Score` = `Upmove_Rank * Pullback_Rank * Volatility_Rank` (daily, from `core_score.csv`)
  - `Entry_Rank` = `rank(-ST_Distance)` across all stocks at each hourly bar (from `entry_rank.csv`)
- **Lower value = better stock** (product of ranks where rank 1 = best)

---

## Indicators

### Supertrend (10, 2.5)
- ATR: Wilder's RMA (Running Moving Average) with period 10
  - `ATR[i] = ATR[i-1] * (9/10) + TR[i] * (1/10)`
- Bands: `HL2 +/- 2.5 * ATR`
- Band carry-forward:
  - Lower band only moves up (never decreases while bullish)
  - Upper band only moves down (never increases while bearish)
- Direction flip:
  - Bullish -> Bearish when `Close < Lower Band`
  - Bearish -> Bullish when `Close > Upper Band`
- Supertrend value = Lower Band (bullish) or Upper Band (bearish)

### ST_Distance
```
ST_Distance = (Close - Supertrend) / Close
```
- Positive = stock is above Supertrend (bullish)
- Negative = stock is below Supertrend (bearish)

### ATR_14
- 14-period simple rolling mean of True Range
- Used for stop-loss and target calculation in the backtest

---

## Backtest Logic

### Execution Flow (per hourly bar)

```
For each bar (7 per day):
  1. CHECK EXITS  -- scan all open positions for SL/Target hits
  2. FIND EMPTY SLOTS  -- which caps have < 3 positions?
  3. GET BREADTH ALLOCATION  -- read cap allocation % for this date
  4. FILTER ELIGIBLE STOCKS  -- per cap: ST_Distance filter + Final_Score ranking
  5. ENTER NEW POSITIONS  -- allocate capital, set SL/Target
```

### Step 1: Check Exits

For each open position, check the current bar's high/low:
- If `Low <= Stop Loss` --> exit at `Stop Loss * (1 - SLIPPAGE_PCT)`
- Else if `High >= Target` --> exit at `Target * (1 - SLIPPAGE_PCT)`
- If both conditions met in same bar, SL takes priority (conservative)

### Step 2: Find Empty Slots

Each cap category can hold up to `TOP_STOCKS_PER_CAP` (3) positions simultaneously.
Total max positions = 5 caps * 3 = 15.

### Step 3: Get Breadth Allocation

From `breadth_calculate.csv`, get the allocation percentage for each cap on the current date.
If exact date not found, uses the most recent available date (forward-fill).

### Step 4: Filter Eligible Stocks

For each cap with empty slots:

1. **ST_Distance Filter**: `0.01 <= ST_Distance <= 0.05` (1% to 5% above Supertrend)
   - Excludes bearish stocks (below Supertrend)
   - Excludes stocks too close to Supertrend (< 1%, risky flip)
   - Excludes overextended stocks (> 5% above Supertrend)

2. **Final_Score Ranking**: Sort eligible stocks by Final_Score ascending (lower = better)

3. **Select top N** stocks to fill available slots

4. **No eligible stocks**: If a cap has zero qualifying stocks:
   - Logged as `"no stock found in cap | {cap_name}"`
   - That cap's allocation is redistributed proportionally to other caps that have eligible stocks

### Step 5: Enter New Positions

For each selected stock:

```
Entry Price   = Close * (1 + SLIPPAGE_PCT)        # buy slightly higher
Shares        = floor(per_stock_amount / entry_price)
Stop Loss     = Entry Price - ATR_14
Allocated     = Shares * Entry Price
Cash         -= Allocated
```

**Target calculation** (based on breadth conditions of that cap):
```
IF Breadth_90 < 0.20 AND Breadth_5 > 0.45:
    Target = Entry Price + 5 * ATR_14       # extended target in weak/recovering market
ELSE:
    Target = Entry Price + 2.5 * ATR_14     # standard target
```

### Capital Allocation

```
Portfolio Value    = Cash + sum(Close * Shares) for all open positions
Cap Target Amount  = Portfolio Value * (Cap Allocation % / 100)
Available for Cap  = Cap Target Amount - already allocated in that cap
Per Stock Amount   = Available for Cap / number of slots to fill
```

When a cap has no eligible stocks, its allocation percentage is added to the remaining active caps proportionally:
```
For each active cap:
    extra = (cap_alloc / total_active_alloc) * redistributed_amount
    cap_alloc += extra
```

### Rebalancing

- **No fixed rebalance period** -- positions are held until SL or Target is hit
- When a position exits, the freed capital is available for new entries at the next hourly bar
- On re-entry, cap allocations are re-read from breadth data to reflect current market conditions

### End of Backtest

All remaining open positions are closed at the last bar's close price with slippage:
```
Exit Price = Close * (1 - SLIPPAGE_PCT)
```
These are logged with `exit_reason = "END"`.

---

## Slippage Model

Applied on every transaction (`SLIPPAGE_PCT = 0.25%`):

| Action | Formula | Effect |
|--------|---------|--------|
| Entry (buy) | `Close * (1 + 0.0025)` | Pay 0.25% more |
| SL Exit (sell) | `SL Price * (1 - 0.0025)` | Receive 0.25% less |
| Target Exit (sell) | `Target Price * (1 - 0.0025)` | Receive 0.25% less |
| End Exit (sell) | `Close * (1 - 0.0025)` | Receive 0.25% less |

Total round-trip slippage cost ~ 0.50% per trade.

---

## Reports (`backtest_reports/`)

### CSV Reports

| File | Description |
|------|-------------|
| `trade_log.csv` | Every trade: symbol, cap, entry/exit date & price, SL, target, shares, PnL, PnL%, exit reason |
| `equity_curve.csv` | Hourly portfolio value (datetime, portfolio_value) |
| `cap_performance.csv` | Per-cap aggregates: total trades, total PnL, avg PnL%, win rate, SL/target exit counts |
| `summary.txt` | Key metrics in plain text |
| `backtest.log` | Full execution log with every entry/exit event |

### PDF Report (`backtest_report.pdf`)

| Page | Chart |
|------|-------|
| 1 | **Summary Table** -- Initial capital, final value, total return, CAGR, max drawdown, win rate, avg win/loss, total PnL, exit type counts |
| 2 | **Equity Curve** -- Daily portfolio value over time with initial capital reference line |
| 3 | **Drawdown Chart** -- Percentage drawdown from peak, filled area |
| 4 | **Monthly PnL Heatmap** -- Year x Month grid, green (profit) / red (loss) colored, values annotated |
| 5 | **Per-Cap Performance** -- 4 sub-charts: Total PnL by cap, Win Rate by cap, Trade Count by cap, SL vs Target exits by cap |
| 6 | **PnL Distribution** -- Histograms of PnL % and absolute PnL across all trades |
| 7 | **Cumulative PnL** -- Running total of PnL over time (sorted by exit date) |
| 8 | **Top 15 Winners & Losers** -- Horizontal bar charts showing best and worst trades by absolute PnL |

---

## File Structure

```
calculation_day/
  config.py                    # All configuration constants
  main.py                      # Pipeline orchestrator
  calculate_in_days.py         # Daily OHLCV download + indicators
  breadth_calculate.py         # Breadth scores + cap allocation %
  rank_calculate.py            # Upmove/Pullback/Volatility ranks + Core Score
  main_1h.py                   # 5m->1H resample + Supertrend + ATR
  entry_rank_calculate.py      # Entry Rank = rank(-ST_Distance) hourly
  final_score_calculate.py     # Final Score = Core Score * Entry Rank
  backtest.py                  # Backtest engine + report generation
  nifty_stock_universe.csv     # Stock universe with cap flags
  cache_1H/                    # Cached 5m parquet files from S3
  stock_data_day/              # Per-stock daily CSVs
  stock_data_1h/               # Per-stock 1H CSVs
  breadth_calculate.csv        # Breadth output
  core_score.csv               # Daily core score (rank product)
  entry_rank.csv               # Hourly entry rank
  final_score.csv              # Hourly final score
  backtest_reports/            # All backtest outputs (CSV, PDF, log)
```

---

## Key Formulas Summary

```
Breadth_N         = count(Close > Close_N_days_ago) / total_stocks_in_cap
Breadth_Score     = 0.6 * Breadth_90 + 0.4 * Breadth_5
Cap_Allocation    = (Breadth_Score / Sum_All_Scores) * 100%

Supertrend(10,2.5) = Lower Band (bullish) or Upper Band (bearish)
ST_Distance       = (Close - Supertrend) / Close

Core_Score        = Upmove_Rank * Pullback_Rank * Volatility_Rank  (daily)
Entry_Rank        = rank(-ST_Distance)                              (hourly)
Final_Score       = Core_Score * Entry_Rank                         (hourly)

Entry Price       = Close * 1.0025
Stop Loss         = Entry Price - ATR_14
Target (normal)   = Entry Price + 2.5 * ATR_14
Target (extended) = Entry Price + 5.0 * ATR_14   (when Breadth_90 < 0.20 AND Breadth_5 > 0.45)
```
