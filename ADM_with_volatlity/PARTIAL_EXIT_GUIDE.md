# Partial Exit on Stop Loss - Feature Guide

## 🎯 Overview

The **Partial Exit** feature allows you to exit only a portion (e.g., 50%) of your position when a stop loss is triggered, rather than exiting completely. This strategy helps you:

- ✅ **Lock in some profits** or **reduce losses** while maintaining exposure
- ✅ **Let the remaining position recover** if price bounces back
- ✅ **Reduce risk** without completely abandoning a position
- ✅ **Capture upside** if the stock reverses after a temporary dip

---

## 📊 How It Works

### Before (Traditional Stop Loss):
```
Stock Entry: 100 shares @ ₹100
Price rises to ₹150 → Trailing stop at ₹105 (30% below ₹150)
Price drops to ₹104 → TRAILING STOP HIT
Action: SELL ALL 100 shares
Result: Out of position completely
```

### After (Partial Exit):
```
Stock Entry: 100 shares @ ₹100
Price rises to ₹150 → Trailing stop at ₹105 (30% below ₹150)
Price drops to ₹104 → TRAILING STOP HIT
Action: SELL 50 shares (50% exit)
Result: Still hold 50 shares

Scenario A - Price recovers to ₹160:
  ✓ Locked in profit on 50 shares
  ✓ Still capture ₹10/share gain on remaining 50 shares

Scenario B - Price drops to ₹90:
  ✓ Limited loss by exiting 50% early
  ✓ Remaining 50 shares hit fixed stop loss at ₹90
```

---

## ⚙️ Configuration

### Config File Settings

Add these parameters to your [config.json](config.json):

```json
{
  "partial_exit_on_fixed_stop": true,      // Enable partial exit on fixed stop
  "partial_exit_on_trailing_stop": true,   // Enable partial exit on trailing stop
  "fixed_stop_exit_pct": 0.50,             // Exit 50% on fixed stop loss
  "trailing_stop_exit_pct": 0.50,          // Exit 50% on trailing stop loss

  // Other settings...
  "stop_loss_pct": 0.10,
  "use_trailing_stop": true,
  "trailing_stop_pct": 0.30
}
```

### Parameter Details

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `partial_exit_on_fixed_stop` | boolean | `false` | Enable partial exit when fixed stop loss hits |
| `partial_exit_on_trailing_stop` | boolean | `false` | Enable partial exit when trailing stop loss hits |
| `fixed_stop_exit_pct` | float | `0.50` | Percentage to exit on fixed stop (0.50 = 50%) |
| `trailing_stop_exit_pct` | float | `0.50` | Percentage to exit on trailing stop (0.50 = 50%) |

---

## 🚀 Usage Examples

### Example 1: 50% Exit on Both Stops

```json
{
  "partial_exit_on_fixed_stop": true,
  "partial_exit_on_trailing_stop": true,
  "fixed_stop_exit_pct": 0.50,
  "trailing_stop_exit_pct": 0.50
}
```

**Result:** Exit 50% on any stop loss trigger

---

### Example 2: Aggressive Trailing, Conservative Fixed

```json
{
  "partial_exit_on_fixed_stop": false,
  "partial_exit_on_trailing_stop": true,
  "trailing_stop_exit_pct": 0.30
}
```

**Result:**
- Trailing stop hits → Exit only 30%
- Fixed stop hits → Exit 100% (full exit to cut losses)

---

### Example 3: Full Exit on Trailing, Partial on Fixed

```json
{
  "partial_exit_on_fixed_stop": true,
  "partial_exit_on_trailing_stop": false,
  "fixed_stop_exit_pct": 0.50
}
```

**Result:**
- Fixed stop hits → Exit 50% (give room to recover)
- Trailing stop hits → Exit 100% (lock in profits fully)

---

### Example 4: Graduated Exit

```json
{
  "partial_exit_on_fixed_stop": true,
  "partial_exit_on_trailing_stop": true,
  "fixed_stop_exit_pct": 0.75,      // Exit 75% on fixed stop
  "trailing_stop_exit_pct": 0.33    // Exit 33% on trailing stop
}
```

**Result:** Less aggressive on trailing stops, more aggressive on fixed stops

---

## 📈 Command Line Usage

You can also control these settings via command line:

```bash
# Enable partial exits
python run_backtest.py --config config.json \
  --partial-exit-fixed-stop \
  --partial-exit-trailing-stop \
  --fixed-stop-exit-pct 0.50 \
  --trailing-stop-exit-pct 0.50

# Disable partial exits
python run_backtest.py --config config.json \
  --no-partial-exit-fixed-stop \
  --no-partial-exit-trailing-stop

# Mix: Enable trailing only
python run_backtest.py --config config.json \
  --partial-exit-trailing-stop \
  --no-partial-exit-fixed-stop \
  --trailing-stop-exit-pct 0.30
```

---

## 🎯 Use Cases & Strategies

### Strategy 1: Risk Reduction with Upside Potential
**Configuration:**
- `partial_exit_on_trailing_stop: true`
- `trailing_stop_exit_pct: 0.50`

**Best For:** Trending markets where stocks often dip then recover

**Example:**
- Stock runs from ₹100 → ₹150
- Trails back to ₹105 → Sell 50%
- Recovers to ₹160 → You still capture gains on remaining 50%

---

### Strategy 2: Cut Losses Early, Let Winners Run
**Configuration:**
- `partial_exit_on_fixed_stop: true` (exit 75%)
- `partial_exit_on_trailing_stop: false` (full exit)

**Best For:** Momentum trading, protecting capital on losers

**Example:**
- Losing trade hits fixed stop → Exit 75% to limit loss
- Winning trade hits trailing stop → Exit 100% to lock in full profit

---

### Strategy 3: Scale Out Gradually
**Configuration:**
- `partial_exit_on_trailing_stop: true`
- `trailing_stop_exit_pct: 0.33`

**Best For:** Volatile markets, taking profits in stages

**Example:**
- First trailing stop hit → Exit 33%
- Price continues → Remaining 67% still active
- Rebalance or second stop → Exit more

---

## 📊 Expected Impact on Performance

### Advantages:
1. **Reduced Whipsaw Losses**
   - Don't exit completely on temporary dips
   - Capture recovery if stock bounces back

2. **Better Average Exit Price**
   - Exit in stages rather than all at once
   - Can improve overall P&L

3. **Psychological Benefits**
   - Less regret from exiting too early
   - Maintains skin in the game

### Disadvantages:
1. **More Complex Position Management**
   - Holdings become partial after stop loss
   - More trades = more transaction costs

2. **Exposure Risk**
   - Remaining position can continue to lose
   - If wrong about recovery, loss amplifies

3. **Rebalancing Complications**
   - Partial positions may be overridden by rebalancing
   - Need to track position sizes carefully

---

## 🧪 Testing Different Configurations

Create a comparison test script:

```bash
# Test 1: No partial exits (baseline)
python run_backtest.py --config config.json \
  --no-partial-exit-fixed-stop \
  --no-partial-exit-trailing-stop
cp daily_pnl.csv results_no_partial.csv

# Test 2: 50% partial on both
python run_backtest.py --config config.json \
  --partial-exit-fixed-stop \
  --partial-exit-trailing-stop \
  --fixed-stop-exit-pct 0.50 \
  --trailing-stop-exit-pct 0.50
cp daily_pnl.csv results_50pct_both.csv

# Test 3: 30% on trailing only
python run_backtest.py --config config.json \
  --partial-exit-trailing-stop \
  --no-partial-exit-fixed-stop \
  --trailing-stop-exit-pct 0.30
cp daily_pnl.csv results_30pct_trailing.csv

# Compare results
python plot_trades_vs_performance.py
```

---

## 📝 Log Messages

When partial exits are triggered, you'll see enhanced log messages:

### Partial Exit:
```
TRAILING STOP LOSS HIT (PARTIAL EXIT 50%): MARUTI |
  Checked on 2024-05-15 close |
  Exit 80.50/161.00 shares at 2024-05-16 open: ₹15,200.00
```

### Full Exit:
```
TRAILING STOP LOSS HIT (FULL EXIT): TVSMOTOR |
  Checked on 2024-05-15 close |
  Exit at 2024-05-16 open: ₹3,850.00
```

---

## ⚠️ Important Notes

### 1. Stop Loss Priority
- **Trailing stop is always checked first** (if enabled)
- If trailing stop hits → partial/full exit based on settings
- Fixed stop is checked **only if trailing stop didn't trigger**

### 2. Entry Phase Protection
- Partial exits **only apply to completed positions** (all 3 entry stages done)
- Stocks still in staged entry are **not** subject to stop losses

### 3. Position Tracking
- After partial exit, remaining shares continue to be tracked
- They can:
  - Be rebalanced out at next rebalance
  - Hit another stop loss
  - Ride until next rebalance

### 4. Rebalancing Interaction
- **Rebalance always takes priority**
- If stock is no longer selected during rebalance → Exit 100% (overrides partial exit)
- Partial exits only delay full exit until next rebalance or subsequent stop

---

## 🎓 Recommended Starting Configuration

For most strategies, start with:

```json
{
  "stop_loss_pct": 0.10,
  "use_trailing_stop": true,
  "trailing_stop_pct": 0.30,
  "partial_exit_on_fixed_stop": true,
  "partial_exit_on_trailing_stop": true,
  "fixed_stop_exit_pct": 0.50,
  "trailing_stop_exit_pct": 0.50
}
```

**Rationale:**
- 30% trailing stop gives room for volatility
- 50% partial exit balances risk reduction with upside capture
- 10% fixed stop protects against major losses
- Both partial exits enabled provides consistent behavior

---

## 🔍 Analyzing Results

After running backtests, check [closed_trades.csv](closed_trades.csv):

```python
import pandas as pd

trades = pd.read_csv('closed_trades.csv')

# Check partial exit trades
partial_exits = trades[trades['close_reason'].str.contains('partial')]

print(f"Total partial exits: {len(partial_exits)}")
print(f"Avg PnL on partial exits: ₹{partial_exits['pnl'].mean():,.0f}")

# Compare with full exits
full_exits = trades[~trades['close_reason'].str.contains('partial')]
print(f"Total full exits: {len(full_exits)}")
print(f"Avg PnL on full exits: ₹{full_exits['pnl'].mean():,.0f}")
```

---

**Version:** 1.0
**Last Updated:** 2026-02-15
