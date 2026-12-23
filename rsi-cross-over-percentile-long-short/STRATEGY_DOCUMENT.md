# RSI 200MA Crossover — Long Only Strategy

---

## Section 1 : How Trades Are Found

### Step 1 — Indicators (per stock)

| Indicator | Formula | Description |
|---|---|---|
| **200MA** | SMA(close, 200) | 200-period moving average of close |
| **RSI_14_200MA** | RSI(200MA, 14) | RSI applied on the 200MA |
| **AVG_RSI_14_200MA** | SMA(RSI_14_200MA, 21) | 21-period average of the RSI |

---

### Step 2 — Signal A & B

**Signal A — Start of Pullback**
```
RSI_14_200MA  crosses BELOW  AVG_RSI_14_200MA
AND  RSI_14_200MA  >  60
```
Long-term momentum starts declining from overbought territory — marks the beginning of a pullback.

**Signal B — Recovery / Entry Trigger**
```
RSI_14_200MA  crosses ABOVE  AVG_RSI_14_200MA
AND  RSI_14_200MA  <  30
```
Long-term momentum starts recovering from oversold territory — this is the **entry trigger**.

---

### Step 3 — A-B Pairing

Each Signal A is paired with the very next Signal B (one-to-one, no skipping).  
The price change between them measures how much the stock held up during the pullback:

```
price_change_pct  =  ( close_B − close_A ) / close_A  ×  100
```

> Value close to 0% → stock barely fell → **strong relative strength**  
> Negative value → stock rose while market pulled back → **even stronger**

---

### Step 4 — Percentile Scoring

`price_change_pct` is ranked against **all A-B pairs seen so far** (expanding pool — no lookahead bias).

```
price_change_percentile  =  rank of this pair among all historical pairs
```

- Pool grows continuously from backtest start
- Each signal is added to the pool **only once**, even though the 65-candle window picks it up on multiple candles

---

### Step 5 — Trade Filter & Selection

| Condition | Value | Action |
|---|---|---|
| `price_change_percentile` | ≥ 90  (top 10% strongest) | ✅ Eligible for entry |
| `price_change_pct` | ≤ 50%  (outlier guard) | ✅ Eligible for entry |
| Either condition fails | — | ❌ Ignored |

- Eligible candidates sorted by **percentile descending** (strongest first)
- Max **10 concurrent positions** (`TOP_STOCKS`)
- **65-candle sliding time window** scanned at every candle

---

## Section 2 : Capital Allocation — Market Regime Signal (MRS)

### What Is the MRS?

The Market Regime Signal (MRS) emits an `equity_pct` value at every 1H candle.  
It classifies the current market into four regimes:

| `equity_pct` | Regime | Meaning |
|---|---|---|
| **20%** | Bear | Reduce equity exposure significantly |
| **50%** | Neutral | Hold moderate exposure |
| **70%** | Moderate Bull | Increase equity exposure |
| **100%** | Bull | Full deployment allowed |

Only **changes** in regime trigger action. A stable regime = no new entries or exits.

---

### Regime Upgrade ( curr > prev ) — Open New Positions

```
effective_cash  =  free_cash  ×  ( equity_pct / 100 )
per_trade       =  effective_cash  /  available_slots
available_slots =  TOP_STOCKS  −  open_positions
```

- `per_trade` is divided by **available_slots** (not by qualifying candidates)
- If only 3 stocks qualify but 8 slots are free → each gets `effective_cash / 8`
- Remaining budget stays as cash — not concentrated into fewer stocks
- If `available_slots == 0` → upgrade noted, no new positions opened

**Example — Upgrade 20% → 50%:**
```
free_cash = ₹80L  |  2 open positions  →  8 slots free
effective_cash = ₹80L × 50% = ₹40L
per_trade      = ₹40L / 8  = ₹5L  per slot
3 stocks qualify  →  deploy 3 × ₹5L = ₹15L
₹65L stays as cash
```

---

### Regime Downgrade ( curr < prev ) — Partial Exit

```
exit_fraction   =  ( prev_equity_pct − curr_equity_pct ) / 100
shares_to_sell  =  position.shares  ×  exit_fraction   (for every open position)
```

- Proceeds returned to cash pool immediately
- Position **stays open** at reduced size → continues to its own target / stoploss
- If remaining position value after exit < ₹5,000 → **fully closed** instead

**Example — Downgrade 100% → 70%:**
```
exit_fraction = 30%
Each position: sell 30% of shares → cash returned
All positions remain open at 70% of original size
```

---

### No Change ( curr == prev ) — Hold

No action taken. Existing positions held as-is. No new entries. No MRS-triggered exits.

---

### Full Regime Transition Reference

| Previous % | Current % | Action |
|---|---|---|
| 0% | 20% | Deploy 20% of free cash into new positions |
| 20% | 20% | No action — hold |
| 20% | 50% | Deploy 50% of free cash into new positions |
| 50% | 50% | No action — hold |
| 50% | 70% | Deploy 70% of free cash into new positions |
| 70% | 70% | No action — hold |
| 70% | 100% | Deploy 100% of free cash into new positions |
| 100% | 100% | No action — hold |
| 100% | 70% | Exit 30% of shares from each open position |
| 70% | 50% | Exit 20% of shares from each open position |
| 50% | 20% | Exit 30% of shares from each open position |

---

## Section 3 : Exit Logic

### Profit Target

```
current_price  ≥  entry_price  ×  1.30
```
Exit when unrealised gain reaches **30%** from entry.  
`exit_reason = "target"`

---

### Stop Loss

```
current_price  ≤  entry_price  ×  0.91
```
Exit when loss reaches **9%** from entry.  
`exit_reason = "stoploss"`

---

### MRS Regime Downgrade Exit

| Type | Condition | Shares Sold | `exit_reason` |
|---|---|---|---|
| Partial exit | Remaining value ≥ ₹5,000 after selling | `position.shares × exit_fraction` | `mrs_downgrade` |
| Full exit | Remaining value < ₹5,000 after selling | All remaining shares | `mrs_downgrade_full` |

After a partial exit, the position stays open at reduced size and continues to its target or stoploss normally.

---

### End-of-Data (Forced) Exit

Positions still open at the last candle are closed at the final available price.  
`exit_reason = "forced"`

---

### Slippage (0.25%)

```
Entry :  effective_price  =  signal_close  ×  1.0025
Exit  :  effective_price  =  market_price  ×  0.9975
```

All PnL is calculated on slippage-adjusted prices.

---

### Exit Summary

| `exit_reason` | Trigger Condition | Position After |
|---|---|---|
| `target` | price ≥ entry × 1.30  (+30%) | Fully closed |
| `stoploss` | price ≤ entry × 0.91  (−9%) | Fully closed |
| `mrs_downgrade` | MRS regime drops — remaining ≥ ₹5,000 | Partially closed, stays open |
| `mrs_downgrade_full` | MRS regime drops — remaining < ₹5,000 | Fully closed |
| `forced` | Last candle of backtest data | Fully closed at last price |

---

## Section 4 : Parameters & Candle-by-Candle Flow

### Strategy Parameters

| Parameter | Value | Description |
|---|---|---|
| `TIMEFRAME` | `1H` | Candle size for indicators and signals |
| `PAPER_CAPITAL` | ₹1,00,00,000 | Starting capital |
| `BACKTEST_START` | 2023-01-01 | Backtest start date |
| `TOP_STOCKS` | 10 | Max simultaneous open positions |
| `MAX_PERCENTILE` | 90 | Min percentile for entry (top 10% only) |
| `MAX_SIGNAL_PRICE_CHANGE_PCT` | 50% | Skip entry if A→B price change exceeds this |
| `TARGET` | 30% | Profit target per trade |
| `STOPLOSS` | 9% | Maximum loss per trade |
| `SLIPPAGE_PCT` | 0.25% | Applied on both entry and exit |
| `MIN_TRADE_CAPITAL` | ₹5,000 | Min position value — smaller positions fully closed on MRS downgrade |
| `MRS_CSV` | `mrs.csv` | Market Regime Signal file (`equity_pct`: 20 / 50 / 70 / 100) |

---

### Candle-by-Candle Execution Flow

At every candle in the timeline, the following steps run in order:

```
1.  MRS Regime Detection
    Read curr_equity_pct from mrs.csv using asof() on current timestamp

2.  Target / Stoploss Exits
    Check every open position — exit if price hits +30% target or −9% stoploss

3.  MRS Downgrade → Partial Exit
    If curr_equity_pct < prev: sell (prev − curr)% of shares from every open position

4.  Build & Score Signal Candidates
    Scan 65-candle window for cross_up signals → rank by price_change_percentile

5.  Filter Candidates
    Keep only: percentile ≥ 90  AND  price_change_pct ≤ 50  →  sort descending

6.  Re-entry Clock Reset
    If already-held stock fires a new signal → reset holding days (no new capital added)

7.  MRS Upgrade → Open New Positions
    If curr_equity_pct > prev: deploy curr_equity_pct% of free cash ÷ available_slots

8.  Advance MRS State
    prev_equity_pct = curr_equity_pct  →  ready for next candle
```
