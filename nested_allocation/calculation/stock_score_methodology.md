# Stock Score Methodology

## Overview

The **Stock Score** is a composite metric that ranks individual stocks based on momentum strength, volatility expansion, and momentum acceleration. It is used to select and weight stocks within each sector-cap bucket during portfolio allocation.

**Formula:**

```
StockScore = 0.4 * roll_pct(Momentum_Z) + 0.4 * roll_pct(VolatilityExpansion) + 0.2 * roll_pct(MomentumAcceleration)
```

Where `roll_pct()` is a 20-day rolling percentile rank per stock (values between 0 and 1).

| Component               | Weight |
| ------------------------ | ------ |
| Momentum Z-Score         | 40%    |
| Volatility Expansion     | 40%    |
| Momentum Acceleration    | 20%    |

---

## Component 1: Momentum Z-Score (40% weight)

Measures how extreme the current momentum is relative to its own recent history.

### Step 1 — Compute 20-day Momentum

```
Momentum_20d = log(Price_t / Price_{t-20})
```

Uses log returns over a 20-day window to capture the recent trend.

### Step 2 — Rolling Z-Score

```
Momentum_Z = (Momentum_20d - rolling_mean(Momentum_20d, 120)) / rolling_std(Momentum_20d, 120)
```

- **Lookback:** 120 days (minimum 20 periods required)
- **Interpretation:** A high z-score means current momentum is significantly above its historical average — the stock is trending unusually strongly.
- Infinite values (from zero standard deviation) are replaced with NaN.

---

## Component 2: Volatility Expansion (40% weight)

Measures whether short-term volatility is expanding relative to medium-term volatility. Rising volatility expansion often accompanies the early stages of a strong move.

### Step 1 — Compute True Range

```
True Range = max(High - Low, |High - Close_prev|, |Low - Close_prev|)
```

Standard True Range calculation that accounts for gaps.

### Step 2 — ATR Ratio

```
ATR_20 = rolling_mean(True Range, 20)
ATR_50 = rolling_mean(True Range, 50)

Volatility Expansion = ATR_20 / ATR_50
```

- **Fast window:** 20 days
- **Slow window:** 50 days
- **Interpretation:** A ratio > 1.0 means short-term volatility is higher than the medium-term average — the stock is "waking up". Infinite values are replaced with NaN.

---

## Component 3: Momentum Acceleration (20% weight)

Measures whether short-term momentum is outpacing longer-term momentum — i.e., the trend is accelerating.

```
Momentum Acceleration = Momentum_20d - Momentum_40d
                       = log(Price_t / Price_{t-20}) - log(Price_t / Price_{t-40})
```

- **Fast window:** 20 days
- **Slow window:** 40 days
- **Interpretation:** A positive value means the stock's recent 20-day return exceeds its 40-day return, suggesting the trend is picking up speed rather than fading.

---

## Normalization: Rolling Percentile Rank

Before combining, each component is normalized to a 0–1 scale using a **20-day rolling percentile rank**:

```
roll_pct(X) = X.rolling(20).rank(pct=True)
```

This ranks the current value of each component against its own last 20 observations for that stock. A value of 1.0 means the current reading is the highest in the past 20 days; 0.0 means the lowest.

This ensures all three components are on the same scale regardless of their raw units.

---

## Qualification Filter: Momentum Z Top-4 Average

Before a stock is eligible for allocation, it must pass a qualification filter:

```
momentum_z_top4_avg > 1.2
```

Where `momentum_z_top4_avg` is the average of the **4 highest Momentum_Z values** within a rolling 20-day window per stock. This ensures the stock has shown sustained strong momentum, not just a single-day spike.

---

## How Stock Score Is Used in Allocation

1. **Filter** — Only stocks with `momentum_z_top4_avg > 1.2` qualify.
2. **Rank** — Take the top 4 stocks by `stock_score` within each sector-cap bucket.
3. **Weight** — Allocate capital proportional to each stock's score:

```
stock_weight = stock_score / sum(stock_scores_in_bucket)
stock_allocation = bucket_allocation * stock_weight
```

---

## Configuration Parameters

| Parameter                  | Value | Description                                      |
| -------------------------- | ----- | ------------------------------------------------ |
| `MOMENTUM_WINDOW`          | 20    | Window for momentum and rolling percentile       |
| `MOMENTUM_SLOW_WINDOW`     | 40    | Slow momentum window for acceleration            |
| `ZSCORE_LOOKBACK`          | 120   | Lookback for z-score normalization                |
| `ATR_FAST_WINDOW`          | 20    | Fast ATR window for volatility expansion          |
| `ATR_SLOW_WINDOW`          | 50    | Slow ATR window for volatility expansion          |
| `TOP_STOCKS_PER_BUCKET`    | 4     | Max stocks selected per sector-cap bucket         |
| `MOMENTUM_Z_TOP4_AVG_MIN`  | 1.2   | Minimum momentum z top-4 average to qualify       |

---

## Calculation Chain Summary

```
Price Data (OHLCV)
       │
       ├──► Momentum_20d = log(Price_t / Price_{t-20})
       │         │
       │         ├──► Momentum_Z = rolling_zscore(Momentum_20d, 120)
       │         │
       │         └──► Momentum_Accel = Momentum_20d - Momentum_40d
       │
       └──► True Range ──► Volatility Expansion = ATR_20 / ATR_50

                    │
                    ▼
       Normalize each via 20-day rolling percentile rank
                    │
                    ▼
       StockScore = 0.4 * rank(Mom_Z) + 0.4 * rank(Vol_Exp) + 0.2 * rank(Mom_Accel)
                    │
                    ▼
       Filter (momentum_z_top4_avg > 1.2) → Top 4 per bucket → Proportional allocation
```
