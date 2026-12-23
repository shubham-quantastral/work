# RSI 200MA Crossover — Long Only Strategy

## Overview

A long-only strategy on Indian equities (Nifty universe). It uses an A-B signal pair to identify stocks that held up best relative to all other stocks during a pullback — a momentum/relative strength play. Supports **1H, 2H, and 1D** timeframes configured via a single parameter.

A **paper account** takes qualifying signals and sizes positions using the **Market Regime Signal (MRS)** — deploying more capital in bull regimes and reducing exposure in bear regimes.

---

## Timeframes

| `TIMEFRAME` | Candle size | Lookback window | Output dir | Price lookup |
|---|---|---|---|---|
| `"1H"` | 1 hour | 65 candles = ~65 hours | `output_data_1h/` | `price_lookup_1h.parquet` |
| `"2H"` | 2 hours | 65 candles = ~130 hours | `output_data_2h/` | `price_lookup_2h.parquet` |
| `"1D"` | 1 day | 65 candles = ~65 trading days | `output_data_1d/` | `price_lookup_1d.parquet` |

Raw source data is always 1H candles (`stock_data_1h/`). For 2H and 1D, `main_1h.py` resamples them before calculating indicators.

---

## Indicators

All indicators are calculated on the **configured timeframe candles**:

| Indicator | Formula | Description |
|---|---|---|
| **200MA** | SMA(close, 200) | 200-period simple moving average of close |
| **RSI_14_200MA** | RSI(200MA, 14) | 14-period RSI applied on the 200MA values |
| **AVG_RSI_14_200MA** | SMA(RSI_14_200MA, 21) | 21-period SMA of RSI_14_200MA |

---

## Signal Logic

### Signal A — Cross Down (Start of Pullback)

> **RSI_14_200MA** crosses **below** AVG_RSI_14_200MA **AND** RSI_14_200MA > 60

The long-term momentum starts declining from overbought territory — marks the beginning of a pullback.

### Signal B — Cross Up (Recovery / Entry Trigger)

> **RSI_14_200MA** crosses **above** AVG_RSI_14_200MA **AND** RSI_14_200MA < 30

The long-term momentum starts recovering from oversold territory — this is the **entry trigger**.

### A-B Pairing

Each stock's signals are paired in order: each Signal A pairs with the very next Signal B that follows it (one-to-one, no skipping).

```
price_change_pct = ((close_B − close_A) / close_A) × 100
```

This measures how much the stock actually moved between the start of the pullback (A) and the recovery trigger (B). A high value means the stock barely dropped — relative strength.

### Percentile Scoring

```
price_change_percentile = percentile rank of this pair's price_change_pct
                          against ALL A-B pairs seen so far (expanding pool)
```

- Pool grows over time — no lookahead bias
- Each signal is added to the pool only **once** even though the lookback window scans 65 candles back

### Trade Filter

| Condition | Action |
|---|---|
| percentile >= `MAX_PERCENTILE` (90) **AND** price_change_pct <= `MAX_SIGNAL_PRICE_CHANGE_PCT` (50) | **Go Long** |
| anything else | Ignored |

Candidates passing the filter are sorted by percentile descending — highest relative strength first.

---

## When Is a Trade Taken?

At **every candle** in the timeline, the backtest runs two independent steps:

### Step 1 — Find recent signals (65-candle time window, ALL stocks)

```
window_start = current_timestamp − (65 × candle_duration)
```

Scan **every stock's** cross_up signals and collect those that fired anywhere inside this window. This is a sliding time window — a signal from 60 candles ago is still a live candidate.

| Timeframe | Window size |
|---|---|
| 1H | last ~65 hours |
| 2H | last ~130 hours |
| 1D | last ~65 trading days |

If 15 different stocks fired Signal B within this window, all 15 are candidates at this candle.

### Step 2 — Score each candidate (expanding historical pool)

Each candidate's `price_change_pct` is ranked against **all A-B pairs ever seen** since backtest start — across all stocks, all time. This pool grows continuously.

```
price_change_percentile = rank of this pair's pct among all historical pairs
```

To avoid inflating the pool, each signal (identified by symbol + timestamp) is added **only once**, even though the 65-candle window picks it up on multiple candles.

### Step 3 — Filter, sort, open positions

1. Keep only candidates: **percentile ≥ 90** AND **price_change_pct ≤ 50**
2. Sort by percentile descending (strongest relative strength first)
3. Open positions up to the `TOP_STOCKS` (10) slot limit

A trade is **not** taken if:
- The symbol already has an open position (re-entry resets the holding clock instead)
- No free cash available
- MRS regime is unchanged or downgrading (no new entries)

---

## Account — Paper (MRS-driven sizing)

- Entry and exit amounts are governed by the **Market Regime Signal (MRS)** loaded from `mrs.csv`
- Single capital pool (`PAPER_CAPITAL`); proceeds from any closed or partial exit return immediately
- Hard cap: max **`TOP_STOCKS` (10)** positions open simultaneously
- Reports saved to `backtest_reports/paper/`

### MRS Regime Rules

The MRS emits an `equity_pct` value (20 / 50 / 70 / 100) at every 1H candle.  
Only **changes** in the regime trigger action; a stable regime means no new entries or exits.

| Previous `equity_pct` | Current `equity_pct` | Action |
|---|---|---|
| any | **higher** (upgrade) | Open new positions: deploy `current_equity_pct%` of free cash across top signals |
| any | **same** | Do nothing — hold existing positions, no new entries |
| any | **lower** (downgrade) | Partially exit every open position by `(prev − current)%` of shares |

**Upgrade — entry details**
```
effective_cash  = p_capital × (current_equity_pct / 100)
available_slots = TOP_STOCKS − number_of_open_positions
new_signals     = top qualifying candidates up to available_slots
per_trade       = effective_cash / available_slots   ← fixed per-slot allocation
```
`per_trade` is divided by **available_slots** (not by how many signals qualified).  
If only 3 stocks qualify but 10 slots are free, each gets `effective_cash / 10` — the remaining budget stays as cash and is not concentrated into fewer stocks.  
If `available_slots == 0` (fully loaded at TOP_STOCKS), the upgrade is acknowledged but no new positions are opened.

**Downgrade — exit details**
```
exit_fraction   = (prev_equity_pct − current_equity_pct) / 100
shares_to_sell  = position.shares × exit_fraction   (for each open position)
```
- Proceeds are returned to the cash pool immediately
- The position **stays open** with reduced size and continues towards its own target/SL
- If the remaining position value after partial exit would fall below `MIN_TRADE_CAPITAL`, the position is **fully closed** instead (`exit_reason = mrs_downgrade_full`)
- Partial exits are recorded in the trade log with `exit_reason = mrs_downgrade`

**MRS state initialisation:** starts at `prev_equity_pct = 0`, so the very first non-zero candle (e.g., 20%) is treated as an upgrade from 0 → 20.

---

## Position Sizing

Deployment only happens when the MRS regime **upgrades**:

```
effective_cash = free_cash × (current_equity_pct / 100)
per_trade      = effective_cash / available_slots   ← fixed per-slot allocation
```

**Example — upgrade 20% → 50%:**
```
free_cash      = ₹80L, open positions = 2 → available_slots = 8
effective_cash = ₹80L × 50% = ₹40L
per_trade      = ₹40L / 8 = ₹5L  (fixed per slot)
3 new signals qualify → deploy 3 × ₹5L = ₹15L
₹65L stays as cash
```

**Example — downgrade 100% → 70%:**
```
8 open positions, each worth ₹10L
exit_fraction = 30%
Each position: sell 30% of shares → ₹3L returned per stock
Total cash returned: ₹24L
All 8 positions remain open at 70% of original size
```

---

## Exit Logic (checked at every candle)

| Condition | Exit Reason |
|---|---|
| current price ≥ entry_paid × (1 + 0.30) | `target` |
| current price ≤ entry_paid × (1 − 0.09) | `stoploss` |
| end of backtest data | `forced` |
| MRS regime downgrade (partial) | `mrs_downgrade` |
| MRS regime downgrade (full, remaining < MIN_TRADE_CAPITAL) | `mrs_downgrade_full` |

Slippage is applied on both entry and exit:
```
entry_price_paid     = signal_close    × (1 + SLIPPAGE_PCT)   # 0.25% higher
exit_price_received  = market_price    × (1 − SLIPPAGE_PCT)   # 0.25% lower
```

All PnL is calculated on slippage-adjusted prices.

### Re-entry

If an already-held stock fires a new cross_up signal within the 65-candle lookback, the **holding clock resets** to the new signal date. No additional capital is added.

---

## Parameters

| Parameter | Value | Description |
|---|---|---|
| `TIMEFRAME` | `"1H"` / `"2H"` / `"1D"` | Candle timeframe for indicators and signals |
| `PAPER_CAPITAL` | 1,00,00,000 (1 Crore) | Starting capital |
| `BACKTEST_START` | 2023-01-01 | Backtest start date |
| `TOP_STOCKS` | 10 | Max simultaneous long positions |
| `MAX_PERCENTILE` | 90 | Long entry threshold — percentile must be ≥ this |
| `MAX_SIGNAL_PRICE_CHANGE_PCT` | 50 | Skip trade if A-B price change % exceeds this |
| `MIN_TRADE_CAPITAL` | 5,000 | Minimum position value — positions below this are fully closed on MRS downgrade |
| `TARGET` | 0.30 (30%) | Exit when unrealised gain reaches 30% from entry |
| `STOPLOSS` | 0.09 (9%) | Exit when unrealised loss reaches 9% from entry |
| `SLIPPAGE_PCT` | 0.0025 (0.25%) | Applied on both entry and exit prices |
| `MRS_CSV` | `"mrs.csv"` | Market Regime Signal file — drives paper account sizing |

---

## Files

| File | Purpose |
|---|---|
| `config.py` | All strategy parameters |
| `main_1h.py` | Resamples raw 1H data, computes indicators, generates signals, builds price lookup |
| `backtest.py` | Backtest engine — MRS-driven paper account, generates reports |
| `stock_data_1h/` | Raw 1H OHLC source data (one CSV per symbol) |
| `output_data_{tf}/` | Per-stock CSVs with indicators and signals for the configured timeframe |
| `price_lookup_{tf}.parquet` | Pre-built price lookup for fast candle-level price access |
| `nifty_stock_universe.csv` | Stock universe (~751 symbols) |
| `mrs.csv` | Market Regime Signal — columns: `date`, `mrs`, `portfolio_action`, `equity_pct` (20/50/70/100) |

---

## Running

```bash
# Step 1: Set TIMEFRAME in config.py, then generate signals + price lookup
python3 main_1h.py

# Step 2: Run backtest (generates paper account report)
python3 backtest.py
```

> Re-run Step 1 whenever you change `TIMEFRAME`. Each timeframe has its own output directory and parquet file so results don't overwrite each other.

### Output Files

```
backtest_reports/
  backtest_trades.csv      # Trade log with entry/exit/PnL/percentile/exit_reason/mrs columns
  backtest_equity.csv      # Hourly equity curve
  backtest_summary.txt     # Performance metrics
  backtest_report.pdf      # Multi-page PDF report
```

### Trade Log Columns

| Column | Description |
|---|---|
| `symbol` | Stock symbol |
| `entry_date` | Signal timestamp (when cross_up fired) |
| `entry_price` | Effective entry price (signal close + slippage) |
| `exit_date` | Exit timestamp |
| `exit_price` | Effective exit price (market price − slippage) |
| `allocated` | Cash deployed for this trade |
| `shares` | Number of shares held |
| `pnl` | Absolute profit/loss in ₹ |
| `pnl_pct` | % return on the trade |
| `current_trade_holding_days` | Trading days held before exit (`"open"` for force-closed positions) |
| `signal_percentile` | Percentile rank of the A-B pair at entry |
| `signal_price_change_pct` | Actual A-B price change % (basis for percentile) |
| `exit_reason` | `target`, `stoploss`, `forced`, `mrs_downgrade`, or `mrs_downgrade_full` |
| `entry_mrs_pct` | MRS `equity_pct` when the position was opened |
| `prev_mrs_pct` | MRS `equity_pct` on the previous candle at exit time |
| `curr_mrs_pct` | MRS `equity_pct` at exit candle |




<!-- to do -->
<!-- Option A — Add to existing holdings only


70% → 100%:
  free_cash = ₹30L
  add ₹30L / 3 existing stocks = ₹10L more into each
  INFY, TCS, WIPRO all get bigger positions
  no new stocks opened
Option B — Add to existing first, then fill new slots


70% → 100%:
  existing: INFY, TCS, WIPRO (3 stocks) → add cash to these
  if slots still free → also open new stocks -->