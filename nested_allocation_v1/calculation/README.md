# Nested Allocation Calculation

## Overview

A systematic momentum portfolio allocation system for Nifty 500 stocks + Gold/Silver.
Uses eigenvalue-based market structure analysis to dynamically allocate capital.

The system has a **nested/hierarchical allocation** approach — each layer determines
what percentage of capital flows into the next level.

---

## Architecture: 4 Layers (currently Layer 1 & 2 implemented)

```
Portfolio (100%)
├── Cash / Gold / Silver  (cash_weight)
└── Equity                (equity_weight)
      ├── Large Cap       (equity_weight × cap_weight_large)
      │     ├── Sector 1  (future - Layer 3)
      │     │     ├── Stock A  (future - Layer 4)
      │     │     └── Stock B
      │     └── Sector 2
      ├── Mid Cap         (equity_weight × cap_weight_mid)
      ├── Small Cap       (equity_weight × cap_weight_small)
      └── Micro Cap       (equity_weight × cap_weight_micro)
```

---

## Pipeline

```
run.py
├── Step 1: stock_calculations.py
│     ├── Downloads OHLCV parquet from S3
│     ├── Computes per-stock metrics (log returns, TER, momentum, return delta, vol score)
│     ├── Computes eigen decomposition (eigenvalue λ1, eigenvector weights, rotation)
│     ├── Saves per-stock CSV files → stock_files/{SYMBOL}.csv
│     ├── Saves daily_reference.csv (market-level signals + z-scores + equity score)
│     └── Saves _breadth.csv (per-cap-bucket breadth)
│
└── Step 2: allocation_calculation.py
      ├── Reads daily_reference.csv + _breadth.csv
      ├── Layer 1: Equity vs Cash → allocation_summary.csv
      └── Layer 2: Cap allocation → cap_allocation.csv
```

---

## Step 1: Stock-Level Calculations (`stock_calculations.py`)

### Per-Stock Metrics

| Metric | Formula | Window |
|--------|---------|--------|
| **Log Return** | ln(P_t / P_{t-1}) | daily |
| **TER** (Trend Efficiency Ratio) | \|net move over 20d\| / sum(\|daily moves\|) over 20d | 20 days |
| **Momentum** | ln(P_t / P_{t-20}) | 20 days |
| **Return Delta** | Mom20d(t) − Mom20d(t−10), where Mom20d(t) = P(t)/P(t−20) − 1 | 20d + 10d lag |
| **Vol Score** | min(1, ATR_10 / ATR_30 / 2), where TR = max(H−L, \|H−C_prev\|, \|L−C_prev\|) | 10d / 30d |
| **Eigenvector Weight** | Weight of stock in λ1 eigenvector of rolling correlation matrix | 20 days |
| **Rotation** | eigenvector_i(t) − eigenvector_i(t − 10) | 10-day lag |

### Eigen Decomposition

For each trading date:
1. Take the last **20 days** of daily log returns across all stocks (a 20 × N matrix, where N ≈ 751)
2. Drop any stock with missing data in the window (need ≥ 10 valid stocks)
3. Compute the **N × N correlation matrix** from the 20-day window
4. Run `np.linalg.eigh` → extract **λ1** (largest eigenvalue) and its **eigenvector**
5. The window slides forward one day at a time (rolling, not cumulative)

**What λ1 tells us:**
- High λ1 = stocks moving in sync = crowding / panic / systemic stress
- Low λ1 = dispersion = healthy for momentum strategies

### Market-Level Aggregated Signals

| Signal | Formula |
|--------|---------|
| **Rotation Strength** | Σ\|rotation_i\| across all stocks per date |
| **Avg TER** | Mean TER across all stocks per date |
| **Avg Vol Score** | Mean Vol Score across all stocks per date |
| **Daily Breadth** | Fraction of stocks with positive daily log return |
| **Top 10% Return** | Mean daily log return of top 10% stocks (by return) |
| **All Return** | Mean daily log return across all stocks |
| **Momentum Breadth** | Fraction of stocks with positive 20-day momentum |
| **Breadth Delta** | Momentum Breadth(today) − Momentum Breadth(10 days ago) |
| **Avg Return Delta** | Mean Return Delta across all stocks |

### Z-Scores (Rolling)

All z-scores use a **120-day** rolling lookback (min 20 periods):
```
Z(x) = (x − rolling_mean_120d) / rolling_std_120d
```

Computed for: `eigen_z`, `rotation_strength_z`, `breadth_z`, `breadth_5d_avg_z`, `top10_return_z`, `all_return_z`

### Equity Score

```
EquityScore = -Φ(eigen_z − 1) + Φ(breadth_5d_avg_z) + Φ(top10_return_z) + Φ(all_return_z)
```
Where Φ = standard normal CDF (`scipy.stats.norm.cdf`).

- `-Φ(eigen_z − 1)`: penalizes high correlation/crowding (shifted by 1 so penalty kicks in above-average)
- `+Φ(breadth_5d_avg_z)`: rewards broad participation (5-day smoothed)
- `+Φ(top10_return_z)`: rewards strong leader returns
- `+Φ(all_return_z)`: rewards positive overall market returns

**Equity Score 5d Avg** = 5-day rolling mean of Equity Score (used in Layer 1)

### Cap-Bucket Breadth (`_breadth.csv`)

For each cap bucket (Large / Mid / Small / Micro), uses absolute price change over 20 days:
```
PriceChange_i = Close(t) − Close(t − 20)
Breadth_i     = stocks with positive PriceChange in bucket / total stocks in bucket
```

---

## Step 2: Allocation Calculations (`allocation_calculation.py`)

### Layer 1: Equity vs Cash

Reads pre-computed signals from `daily_reference.csv`.

```
Crowding    = max(0, eigen_z − 1)²
RiskScore   = 0.30 × Crowding
            + 0.20 × avg_vol_score
            + 0.20 × (1 − momentum_breadth)
            + 0.15 × max(0, −breadth_delta)
            + 0.15 × max(0, −return_delta)
RiskScore   clipped to [0.4, 1.0]

EquityWeight = clip((equity_score_5d_avg + 4) / 8, 0, 1)
CashWeight   = 1 − EquityWeight
```

### Layer 2: Market Cap Allocation

Within the equity portion, allocates across Large/Mid/Small/Micro cap using breadth.
Cap buckets are detected dynamically from the `_breadth.csv` columns.

```
CapWeight_i = Breadth_i / Σ Breadth
alloc_i     = EquityWeight × CapWeight_i
alloc_cash  = CashWeight
Total       = alloc_large + alloc_mid + alloc_small + alloc_micro + alloc_cash = 1.0
```

### Layer 3: Sector Allocation (FUTURE)

```
SectorScore = 0.4 × SectorMomentum_Z + 0.4 × SectorBreadth + 0.2 × SectorRotation_Z
SectorWeight = SectorScore / Σ SectorScore
```

### Layer 4: Stock Selection (FUTURE)

```
StockScore = 0.4 × Momentum_Z + 0.3 × TER + 0.2 × VolatilityExpansion + 0.1 × MomentumAcceleration
Constraint: 0 < Momentum_Z < 2 (avoid parabolic tops)
MomentumDecay penalty applied for aging trends
```

**Final Weight (when all 4 layers built):**
```
FinalWeight = EquityWeight × CapWeight × SectorWeight × StockWeight
```

---

## Output Files

### Per-stock files (750 files) → `stock_files/{SYMBOL}.csv`
```
date | open | high | low | close | volume | log_return | ter | momentum_20d | return_delta | vol_score | eigenvector_weight | rotation
```

### `daily_reference.csv` (all market-level signals, daily)
```
date | eigenvalue_1 | eigen_z | rotation_strength | rotation_strength_z | avg_ter | avg_vol_score
     | daily_breadth | breadth_5d_avg | breadth_5d_avg_z | breadth_z
     | top10_return | top10_return_z | all_return | all_return_z
     | momentum_breadth | breadth_delta | return_delta
     | equity_score | equity_score_5d_avg
```

### `allocation_summary.csv` (Layer 1, rebalance dates only)
```
date | <all daily_reference columns> | crowding | risk_score | equity_weight | cash_weight
```

### `cap_allocation.csv` (Layer 2, rebalance dates only)
```
date | breadth_large | breadth_mid | breadth_small | breadth_micro
     | total_large | positive_large | total_mid | positive_mid | total_small | positive_small | total_micro | positive_micro
     | cap_weight_large | cap_weight_mid | cap_weight_small | cap_weight_micro
     | alloc_large | alloc_mid | alloc_small | alloc_micro | alloc_cash | alloc_total
```

### `_breadth.csv` (intermediate, per-cap-bucket breadth, daily)
```
date | breadth_large | breadth_mid | breadth_small | breadth_micro
     | total_large | positive_large | total_mid | positive_mid | total_small | positive_small | total_micro | positive_micro
```

All allocation outputs rebalanced every 10 trading days.

---

## How to Run

```bash
# Step 1: Install dependencies
pip install pandas numpy boto3 pyarrow scipy python-dotenv

# Step 2: Set AWS credentials in .env
# AWS_ACCESS_KEY_ID=...
# AWS_SECRET_ACCESS_KEY=...
# AWS_DEFAULT_REGION=ap-south-1

# Step 3: Run calculations
python run.py

# Step 4: Upload stock files + allocation files to S3
python upload_to_s3.py
```

---

## File Structure

```
calculation/
├── .env                        # AWS credentials
├── config.py                   # S3 paths, parameters, column names
├── nifty_stock_universe.csv    # 751 stocks (Stock, Symbol, Industry, Sector, Index Name, Sector Index Symbol, Market Cap Bucket)
├── stock_calculations.py       # Per-stock + market-level computations
├── allocation_calculation.py   # Layer 1 & 2 allocation logic
├── run.py                      # Main runner (step 1 + step 2)
├── upload_to_s3.py             # Upload per-stock CSVs + allocation files to S3
├── README.md                   # This file
├── stock_files/                # Per-stock CSV files (generated, ~750 files)
│   ├── RELIANCE.csv
│   ├── TCS.csv
│   └── ...
├── daily_reference.csv         # Market-level signals + z-scores (generated)
├── allocation_summary.csv      # Layer 1 output (generated)
├── cap_allocation.csv          # Layer 2 output (generated)
└── _breadth.csv                # Per-cap-bucket breadth (generated)
```

---

## S3 Paths

| What | S3 Path |
|------|---------|
| Source data | `s3://your-s3-bucket/prod/nse/ohlcv/ohlcv_nse_frontend_woInd_parquet/ohlcv_nse_frontend_woInd.parquet` |
| Stock files | `s3://your-s3-bucket/userwise/strategy/shubham/nested_allocation/eq/{SYMBOL}.csv` |
| Allocation files | `s3://your-s3-bucket/userwise/strategy/shubham/nested_allocation/aux_file/` |

`upload_to_s3.py` uploads per-stock CSVs and `allocation_summary.csv` + `cap_allocation.csv`. It does not upload `daily_reference.csv` or `_breadth.csv`.

---

## Universe Breakdown

| Market Cap Bucket | Count |
|-------------------|-------|
| Large | 150 |
| Mid | 100 |
| Small | 250 |
| Micro | 251 |
| **Total** | **751** |

Source: `nifty_stock_universe.csv` — columns: Stock, Symbol, Industry, Sector, Index Name, Sector Index Symbol, Market Cap Bucket

---

## Parameters

| Parameter | Value | Description |
|-----------|-------|-------------|
| ROLLING_WINDOW | 20 | Days for correlation matrix, TER, log returns |
| REBALANCE_DAYS | 10 | Rebalance every N trading days |
| ZSCORE_LOOKBACK | 120 | Rolling window for z-score normalization |
| MOMENTUM_WINDOW | 20 | Days for momentum calculation (breadth) |

---

## Key Insights from Research

1. **Eigenvalues detect market structure** — crowding, panic, systemic stress — before price signals
2. **Eigenvectors detect leadership** — which assets drive the market factor
3. **Rotation detects capital flow** — money moving between sectors/assets
4. **TER measures trend quality** — smooth vs choppy
5. **Momentum breadth** — broad participation = strong momentum environment
6. **Momentum has finite memory** — half-life ~20 days, validates 10-day rebalance
7. **Momentum crashes** happen when breadth collapses + correlation spikes + leaders weaken
