# RSI 200MA Crossover Strategy

## Overview

A mean-reversion strategy on Indian equities (Nifty universe) using 1-hour timeframe data. It identifies stocks where the long-term trend (200MA) has weakened from overbought territory and entered oversold territory, then enters expecting a bounce.

---

## Indicators

| Indicator | Formula | Description |
|---|---|---|
| **200MA** | SMA(close, 200) | 200-period simple moving average of close on 1H candles |
| **RSI_14_200MA** | RSI(200MA, 14) | RSI with 14-period applied on the 200MA values |
| **AVG_RSI_14_200MA** | SMA(RSI_14_200MA, 21) | 21-period simple moving average of RSI_14_200MA |

---

## Signal Logic

### Signal A — Cross Down (Trend Weakening)

> **RSI_14_200MA** crosses **below** AVG_RSI_14_200MA **AND** RSI_14_200MA > 60

This marks the point where the stock's long-term moving average momentum starts declining from an overbought zone. The stock was in a strong uptrend but is now losing steam.

### Signal B — Cross Up (Potential Reversal Entry)

> **RSI_14_200MA** crosses **above** AVG_RSI_14_200MA **AND** RSI_14_200MA < 30

This marks the point where the stock's long-term moving average momentum starts recovering from an oversold zone. After a significant decline, the trend is showing early signs of reversal.

### A-B Pairing

- Signal A must occur **before** Signal B in time
- Each A pairs with the **next** B that follows it (one-to-one pairing)
- **price_change_pct** = ((close at B - close at A) / close at A) x 100
- Stocks with the most negative price_change_pct have fallen the most between signals — these are the primary entry candidates

---

## Backtest Rules

### Universe
- Stocks from `nifty_stock_universe.csv` (~751 symbols)
- 1-hour OHLC data from `stock_data_1h/`

### Parameters

| Parameter | Value | Description |
|---|---|---|
| INITIAL_CAPITAL | 1,00,00,000 (1 Crore) | Starting capital |
| BACKTEST_START | 2023-01-01 | Backtest start date |
| TOP_STOCKS | 10 | Maximum simultaneous positions |
| HOLDING_DAYS | 10 | Exit after N trading days |

### Entry Logic (checked every hour)

1. Look back **65 hourly candles** for any A-B pairs that completed (cross_up signal fired)
2. Filter out signals already acted upon
3. Sort candidates by **least price_change_pct** (most negative first — stocks that dropped the most)
4. Select top candidates to fill available slots (up to TOP_STOCKS)
5. **Entry price** = close price at the cross_up (B) candle

### Capital Allocation

```
per_stock_amount = free_capital / (TOP_STOCKS - currently_held)
shares = per_stock_amount / entry_price
```

Capital is distributed equally across available slots. If holding 3 stocks and free capital is 70L:
- Slots to fill = 10 - 3 = 7
- Per stock = 70L / 7 = 10L each

### Exit Logic

- Exit when a stock has been held for >= **HOLDING_DAYS trading days** (market-open days only)
- **Exit price** = close price at the first available candle after holding period expires
- At backtest end, all remaining open positions are force-closed at last available price

### Re-entry

- If an already-held stock receives a **new** A-B signal within the 65-hour window, the **holding period resets** (the HOLDING_DAYS counter restarts from the new signal date)
- No additional capital is allocated for the reset

---

## Intuition

The strategy exploits a specific pattern in stock momentum:

1. **Phase 1 (Signal A)**: A stock's 200MA RSI drops below its own average while still above 60. The stock was strong but is starting to weaken. This is an early warning.

2. **Phase 2 (Decline)**: Between A and B, the stock typically falls significantly. The more it falls (more negative price_change_pct), the stronger the potential mean-reversion opportunity.

3. **Phase 3 (Signal B / Entry)**: The 200MA RSI crosses back above its average from below 30. The long-term trend is showing the first signs of recovery from deeply oversold levels. This is the entry point.

4. **Phase 4 (Hold & Exit)**: Hold for 10 trading days, capturing the initial bounce. Short holding period avoids prolonged exposure.

By ranking stocks by most negative price_change_pct, the strategy prioritizes the deepest mean-reversion opportunities.

---

## Files

| File | Purpose |
|---|---|
| `config.py` | Strategy parameters |
| `main_1h.py` | Indicator calculation and signal generation |
| `backtest.py` | Backtest engine and report generation |
| `output_data_1h/` | Per-stock CSVs, trade log, equity curve, report chart |

### Running

```bash
# Step 1: Generate signals for all stocks
python3 main_1h.py

# Step 2: Run backtest
python3 backtest.py
```

### Output Files

- `output_data_1h/{SYMBOL}.csv` — Per-stock data with indicators and signals
- `output_data_1h/backtest_trades.csv` — Complete trade log
- `output_data_1h/backtest_equity.csv` — Hourly equity curve
- `output_data_1h/backtest_report.png` — Visual report (6 charts)

---

## Backtest Results (Jan 2023 — Apr 2026)

| Metric | Value |
|---|---|
| Total Return | 65.01% |
| CAGR | 16.59% |
| Max Drawdown | -36.53% |
| Sharpe Ratio | 0.90 |
| Profit Factor | 1.18 |
| Total Trades | 830 |
| Win Rate | 49.3% |
| Avg Winner | +6.35% |
| Avg Loser | -4.91% |
| Positive Months | 21/39 |
