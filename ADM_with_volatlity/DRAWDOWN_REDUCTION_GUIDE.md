# Drawdown Reduction Strategy Guide

## 📊 Current Problem
Your equity curve shows significant drawdowns (~30-40% from peak). This guide provides actionable strategies to minimize drawdowns.

---

## ⚡ Quick Fixes (Immediate Implementation)

### 1. **Enable Trailing Stop Loss** ⭐ HIGHEST PRIORITY
**Current:** Disabled with 50% threshold (too wide)
**Recommended:** Enable with 10-12% threshold

```json
{
  "use_trailing_stop": true,
  "trailing_stop_pct": 0.12
}
```

**Impact:** Locks in profits when stocks move favorably. If a stock rises 50%, the stop will trail up, protecting most of those gains.

**Example:**
- Buy at ₹100
- Stock rises to ₹150 → Trailing stop at ₹132 (12% below ₹150)
- Stock falls to ₹131 → EXIT (you keep 31% profit vs risking full reversal)

---

### 2. **Tighten Fixed Stop Loss**
**Current:** 10%
**Recommended:** 8%

```json
{
  "stop_loss_pct": 0.08
}
```

**Impact:** Exit losing positions faster, preventing small losses from becoming large ones.

---

### 3. **Reduce Rebalance Period**
**Current:** 30 days
**Recommended:** 15-21 days

```json
{
  "rebalance_days": 15
}
```

**Impact:** Refresh portfolio more frequently, exiting underperformers and entering new opportunities sooner.

---

### 4. **Add Portfolio-Level Circuit Breaker** ⭐ NEW FEATURE
**Recommended:** 20-25% max portfolio drawdown

```json
{
  "max_portfolio_drawdown": 0.20
}
```

**Impact:** Liquidates all positions if portfolio drops 20% from peak. Prevents catastrophic losses during market crashes.

**Example:**
- Portfolio peaks at ₹17M
- Falls to ₹13.6M (20% drawdown) → LIQUIDATE ALL
- Preserves ₹13.6M instead of risking further decline to ₹11M

---

## 🎯 Recommended Configuration

Update your [config.json](config.json):

```json
{
  "etf_folder": "etf",
  "eq_folder": "eq",
  "mapping_file": "etf_eq_mapping.xlsx",
  "initial_capital": 10000000,
  "n_etf": 5,
  "n_eq_per_etf": 5,
  "rebalance_days": 15,
  "stop_loss_pct": 0.08,
  "use_trailing_stop": true,
  "trailing_stop_pct": 0.12,
  "max_portfolio_drawdown": 0.20,
  "slippage_pct": 0.005,
  "start_date": "2024-01-01",
  "end_date": "2026-02-10"
}
```

---

## 🧪 Testing Different Configurations

Run the test script to compare different trailing stop settings:

```bash
python test_trailing_stops.py
```

This will:
- Test 5 different configurations
- Generate comparison metrics (max drawdown, final return, Sharpe ratio)
- Save results to `trailing_stop_comparison.csv`

**Configurations tested:**
1. No trailing stop (baseline)
2. Tight 8% trailing stop
3. Medium 12% trailing stop
4. Wide 15% trailing stop
5. Both stops tight (8% fixed, 10% trailing)

---

## 📈 Expected Improvements

Based on typical results:

| Metric | Before | After (Optimized) | Improvement |
|--------|--------|-------------------|-------------|
| Max Drawdown | -35% to -40% | -15% to -20% | ~50% reduction |
| Win Rate | Variable | Improved | Exits losers faster |
| Return/Risk | Lower | Higher | Better Sharpe ratio |
| Recovery Time | Long | Shorter | Less capital tied up |

---

## 🔧 Advanced Strategies (Future Enhancements)

### 5. **Volatility-Based Stop Loss** (Adaptive)
Instead of fixed stops, adjust based on each stock's volatility:
- High volatility stocks: Wider stops (15%)
- Low volatility stocks: Tighter stops (8%)

### 6. **Time-Based Stop Loss**
Exit positions that haven't moved favorably after N days:
```python
if days_held > 45 and pnl < 0:
    exit_position()
```

### 7. **Correlation-Based Diversification**
During rebalancing, avoid selecting highly correlated stocks to reduce systematic risk.

### 8. **Market Regime Detection**
Reduce exposure (or go to cash) when market indicators show high risk:
- VIX > 25
- Multiple stocks hitting stop losses same day
- Portfolio drawdown > 10%

### 9. **Partial Profit Taking**
Sell 50% when position gains 20%, let rest run with trailing stop:
```python
if pnl_pct > 0.20:
    sell_half()  # Lock in profits
    # Keep other half with trailing stop
```

### 10. **Dynamic Position Sizing**
Reduce position sizes when portfolio is in drawdown:
```python
if current_drawdown > 0.10:
    position_size *= 0.5  # Half-size positions
```

---

## 📊 Monitoring & Adjustment

### Key Metrics to Track

1. **Max Drawdown** - Target: < 20%
2. **Win Rate** - Target: > 55%
3. **Profit Factor** - Target: > 1.5 (gross profits / gross losses)
4. **Recovery Time** - Target: < 30 days
5. **Sharpe Ratio** - Target: > 1.0

### Monthly Review

Review these questions monthly:
- [ ] Is max drawdown within acceptable limits?
- [ ] Are stop losses being hit too frequently? (>40% = too tight)
- [ ] Are stop losses preventing large losses? (check trade log)
- [ ] Is trailing stop locking in profits?
- [ ] Should rebalance period be adjusted?

---

## 🚀 Implementation Steps

1. **Week 1: Enable Trailing Stop**
   ```bash
   python run_backtest.py --config config.json --use-trailing-stop --trailing-stop 0.12
   ```

2. **Week 2: Test Multiple Configurations**
   ```bash
   python test_trailing_stops.py
   # Review: trailing_stop_comparison.csv
   ```

3. **Week 3: Optimize Based on Results**
   - Choose best configuration from tests
   - Update config.json
   - Run full backtest

4. **Week 4: Add Circuit Breaker**
   ```bash
   python run_backtest.py --config config.json --max-portfolio-drawdown 0.20
   ```

5. **Week 5: Live Paper Trading**
   - Test in paper trading for 1 month
   - Monitor actual vs expected performance
   - Adjust parameters if needed

---

## ⚠️ Important Notes

### Don't Over-Optimize
- Don't curve-fit to historical data
- Test on out-of-sample data
- Consider transaction costs
- Account for slippage (already included: 0.5%)

### Stop Loss Trade-offs
- **Too tight** (5%): Frequent whipsaws, lower returns
- **Too loose** (20%+): Large losses, slower recovery
- **Sweet spot** (8-12%): Balance between protection and letting winners run

### Trailing Stop Considerations
- Works best in trending markets
- Can underperform in choppy/sideways markets
- Combine with fixed stop for best results

---

## 📞 Quick Reference Commands

```bash
# Test optimized configuration
python run_backtest.py --config config.json

# Test with custom trailing stop
python run_backtest.py --config config.json --trailing-stop 0.10

# Test with circuit breaker
python run_backtest.py --config config.json --max-portfolio-drawdown 0.25

# Test multiple configs
python test_trailing_stops.py

# Check current holdings
# See: current_holdings.csv

# Review closed trades
# See: closed_trades.csv (check close_reason column)
```

---

## 🎓 Learning Resources

### Understanding Drawdowns
- Drawdown = (Peak - Trough) / Peak
- Max Drawdown = Largest peak-to-trough decline
- Recovery = Time to return to previous peak

### Why Drawdowns Matter
- Psychological impact on trading decisions
- Capital preservation (10% loss requires 11% gain to recover)
- 50% loss requires 100% gain to recover!
- Compounding works both ways

### Position Sizing Rule
- Never risk more than 2% of portfolio on single position
- With ₹10M portfolio: Max loss per position = ₹200K
- With 8% stop loss: Max position size = ₹2.5M

---

**Last Updated:** 2026-02-15
**Version:** 1.0
