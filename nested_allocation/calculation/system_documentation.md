# Nested Allocation Calculation System

**Eigenvalue-Based Hierarchical Portfolio Allocation for Nifty 500 Stocks**

---

## Table of Contents

1. [System Overview](#1-system-overview)
2. [Architecture & Data Flow](#2-architecture--data-flow)
3. [Step 1: Stock-Level Calculations](#3-step-1-stock-level-calculations)
   - 3.1 Per-Stock Metrics
   - 3.2 Eigenvalue Decomposition
   - 3.3 Market-Level Aggregated Signals
   - 3.4 Z-Score Normalization
   - 3.5 Equity Score
   - 3.6 Cap-Bucket Breadth
4. [Step 2: Allocation Calculation](#4-step-2-allocation-calculation)
   - 4.1 Layer 1 — Equity vs Cash
   - 4.2 Layer 2 — Market Cap Allocation
5. [Step 3: Sector Allocation](#5-step-3-sector-allocation)
   - 5.1 Sector Eigen Pre-Computation
   - 5.2 Sector Selection & Cross-Allocation
6. [Step 4: Stock Selection](#6-step-4-stock-selection)
7. [Stock Score Methodology](#7-stock-score-methodology)
8. [Output Files Reference](#8-output-files-reference)
9. [Configuration & Parameters](#9-configuration--parameters)

---

## 1. System Overview

This is a quantitative portfolio allocation system for **Nifty 500 stocks** that uses **eigenvalue-based market structure analysis** combined with momentum, volatility, and breadth metrics to dynamically allocate capital across market capitalizations, sectors, and individual stocks.

### 4-Layer Hierarchical Allocation

Each layer determines what percentage of capital flows into the next level:

| Layer | Decision | Module | Output |
|-------|----------|--------|--------|
| 1 | How much in Equity vs Cash? | `allocation_calculation.py` | `allocation_summary.csv` |
| 2 | Which cap buckets (Large/Mid/Small/Micro)? | `allocation_calculation.py` | `cap_allocation.csv` |
| 3 | Which sectors (top 4)? | `sector_allocation.py` | `sector_allocation_summary.csv` |
| 4 | Which individual stocks (top 4 per bucket)? | `stock_allocation.py` | `stock_allocation.csv` |

### Key Design Principles

- **Eigenvalue-based crowding detection** — detects systemic risk before price signals
- **Multi-level filtering** — progressively narrows focus from asset class to individual stock
- **Momentum + Volatility + Breadth** — catches quality trends vs late-cycle crashes
- **Dynamic rebalancing** — adjusts equity/cash mix based on market regime
- **Rules-based** — no manual intervention; fully reproducible and backtestable

---

## 2. Architecture & Data Flow

### Module Dependencies

```
nifty_stock_universe.csv + S3 OHLCV Parquet
            │
            ▼
   stock_calculations.py  (Step 1)
   ├── stock_files/ (751 per-stock CSVs)
   ├── daily_reference.csv (market-level signals)
   └── _breadth.csv (cap-bucket breadth)
            │
            ├──────────────────────────────────┐
            ▼                                  ▼
 allocation_calculation.py (Step 2)   sector_eigen_calculation.py
 ├── allocation_summary.csv            └── daily_sector_reference.csv
 └── cap_allocation.csv                        │
            │                                  │
            └──────────────┬───────────────────┘
                           ▼
                 sector_allocation.py (Step 3)
                 ├── sector_allocation_summary.csv
                 └── sector_cap_allocation.csv
                           │
                           ▼
                  stock_allocation.py (Step 4)
                  └── stock_allocation.csv
                           │
                           ▼
                    upload_to_s3.py (optional)
```

### Execution Sequence

1. `run.py` orchestrates the pipeline
2. **Step 1**: `stock_calculations.py::main()` — all per-stock & market-level metrics
3. **Step 2**: `allocation_calculation.py::main()` — Layer 1 & 2 allocations
4. **Step 3**: `sector_eigen_calculation.py` + `sector_allocation.py` — Layer 3
5. **Step 4**: `stock_allocation.py::main()` — Layer 4 stock selection
6. **Upload**: `upload_to_s3.py` — push results to S3

### Input Data

| Source | Description |
|--------|-------------|
| `nifty_stock_universe.csv` | 751 stocks with Symbol, Sector, Market Cap Bucket classifications |
| S3 Parquet (NSE OHLCV) | Daily OHLCV price data downloaded to `/tmp/ohlcv.parquet` |

---

## 3. Step 1: Stock-Level Calculations

**Module:** `stock_calculations.py`

### 3.1 Per-Stock Metrics

Computed for each of the 751 stocks using rolling windows on daily OHLCV data:

| Metric | Formula | Window | Purpose |
|--------|---------|--------|---------|
| **Log Return** | `ln(P_t / P_{t-1})` | Daily | Base for correlation, momentum, breadth |
| **TER** | `\|net move 20d\| / sum(\|daily moves\|)` | 20d | Trend smoothness (0=choppy, 1=smooth) |
| **Momentum 20d** | `ln(P_t / P_{t-20})` | 20d | Trend strength; used for breadth |
| **Return Delta** | `Mom_20d(t) − Mom_20d(t−10)` | 20d + 10d lag | Momentum acceleration/deceleration |
| **Vol Score** | `min(1, ATR_10 / ATR_30 / 2)` | 10d/30d ATR | Volatility expansion (0–1 scale) |
| **Eigenvector Weight** | Weight in λ₁ eigenvector | 20d corr matrix | Market leadership |
| **Rotation** | `eigvec_i(t) − eigvec_i(t−10)` | 10d lag | Capital flow between assets |
| **Momentum Z-Score** | Rolling z-score of momentum | 120d | Momentum extremeness vs history |
| **Volatility Expansion** | `ATR_20 / ATR_50` | 20d/50d ATR | Vol acceleration (expanding regime) |
| **Momentum Acceleration** | `mom_20d − mom_40d` | 20d/40d | Trend pickup speed |
| **Stock Score** | `0.4×rank(Mom_Z) + 0.4×rank(Vol_Exp) + 0.2×rank(Mom_Accel)` | 20d pct rank | Composite stock quality (0–1) |
| **Mom Z Top-4 Avg** | Avg of 4 highest momentum_z in 20d | 20d | Sustained momentum filter |

#### True Range & ATR

```
TR = max(High − Low, |High − Close_prev|, |Low − Close_prev|)
ATR_n = rolling_mean(TR, n)
```

#### Trend Efficiency Ratio (TER)

```
TER = |net move over 20 days| / sum(|daily moves|) over 20 days
Range: 0 (choppy, mean-reverting) → 1 (smooth, trending)
```

### 3.2 Eigenvalue Decomposition

> The eigenvalue decomposition is the cornerstone of the system's risk detection. It measures how correlated stocks are moving together — a proxy for crowding, panic, or systemic stress.

For each trading date, using a **20-day rolling window**:

1. Extract last 20 days of log returns (20 × N matrix, N ≈ 751 stocks)
2. Drop stocks with missing data (require ≥ 10 valid stocks)
3. Compute correlation matrix (N × N)
4. Run `numpy.linalg.eigh()` → extract λ₁ (largest eigenvalue) and eigenvector

#### Interpretation

| Eigenvalue State | Meaning | Action |
|-----------------|---------|--------|
| High λ₁ (above average) | Stocks moving in sync → crowding/panic | Reduce equity, increase cash |
| Low λ₁ (below average) | Dispersion → healthy for momentum | Increase equity allocation |

- **Eigenvector:** The weights of each stock in the dominant market factor. Stocks with high eigenvector weight are market leaders driving the current move.
- **Rotation:** Change in eigenvector weights over 10 days — captures capital reallocation and leadership changes.

### 3.3 Market-Level Aggregated Signals

Computed daily by aggregating across all 751 stocks:

| Signal | Formula | Interpretation |
|--------|---------|----------------|
| Rotation Strength | `Σ\|rotation_i\|` across all stocks | Capital reallocation velocity |
| Avg TER | Mean TER across all stocks | Market trend smoothness |
| Avg Vol Score | Mean Vol Score across all stocks | Market volatility expansion |
| Daily Breadth | Fraction with positive daily log return | Participation in up-day |
| Top 10% Return | Mean return of top 10% stocks | Strength of leaders |
| All Return | Mean return across all stocks | Overall market direction |
| Momentum Breadth | Fraction with positive 20d momentum | Quality of uptrend |
| Breadth Delta | `Breadth(t) − Breadth(t−10)` | Breadth trend direction |
| Avg Return Delta | Mean Return Delta across all stocks | Momentum acceleration |

### 3.4 Z-Score Normalization

```
Z(x) = (x − rolling_mean_120d) / rolling_std_120d    (min 20 periods required)
```

Applied to: `eigen_z`, `rotation_strength_z`, `breadth_z`, `breadth_5d_avg_z`, `top10_return_z`, `all_return_z`

### 3.5 Equity Score (Market Regime Signal)

> The Equity Score is the central regime indicator. It determines how much capital should be in equities versus cash at any given time.

```
EquityScore = −Φ(eigen_z − 1) + Φ(breadth_5d_avg_z) + Φ(top10_return_z) + Φ(all_return_z)

Where Φ = standard normal CDF (scipy.stats.norm.cdf)
```

#### Component Breakdown

| Component | Effect | Rationale |
|-----------|--------|-----------|
| `−Φ(eigen_z − 1)` | Penalizes high correlation | Shifted by 1 so penalty kicks in above-average crowding |
| `+Φ(breadth_5d_avg_z)` | Rewards broad participation | 5-day smoothed breadth avoids noise |
| `+Φ(top10_return_z)` | Rewards leader strength | Strong leaders indicate healthy market structure |
| `+Φ(all_return_z)` | Rewards positive market returns | Overall momentum confirmation |

The equity score is smoothed to a **5-day rolling mean** for use in Layer 1 allocation.

### 3.6 Cap-Bucket Breadth

For each market cap bucket (Large, Mid, Small, Micro):

```
Breadth_bucket = (stocks with positive 20d momentum in bucket) / (total stocks in bucket)
```

Output: `_breadth.csv` with breadth values, total counts, and positive counts per bucket per date.

---

## 4. Step 2: Allocation Calculation

**Module:** `allocation_calculation.py`
**Rebalance Frequency:** Every 10 trading days

### 4.1 Layer 1 — Equity vs Cash

#### Allocation Weights

```
EquityWeight = clip((equity_score_5d_avg + 4) / 8, 0, 1)
             → Maps equity score range [−4, +4] to allocation [0, 1]

CashWeight = 1 − EquityWeight
```

### 4.2 Layer 2 — Market Cap Allocation

```
For each cap bucket (Large, Mid, Small, Micro):

CapWeight_i = Breadth_i / Σ(Breadth_all_buckets)
            → Allocate proportionally to momentum breadth

alloc_i = EquityWeight × CapWeight_i

Constraint: alloc_large + alloc_mid + alloc_small + alloc_micro + alloc_cash = 1.0
```

**Intuition:** Capital flows to market cap segments where the broadest set of stocks are showing positive momentum — a sign of healthy, sustainable trends.

---

## 5. Step 3: Sector Allocation

### 5.1 Sector Eigen Pre-Computation

**Module:** `sector_eigen_calculation.py`

#### Pipeline

1. Load all 751 stocks from `stock_files/`
2. Compute daily log returns per stock
3. Group by sector → compute average return per sector (~35 sectors)
4. Rolling eigen decomposition (**60-day window**) on sector correlation matrix
5. Compute per-sector signals: breadth, momentum, rotation
6. Z-scores for breadth, momentum, rotation (120d rolling)
7. CDF normalization via `norm.cdf(z_score)` → [0, 1] scale

#### Sector Score Formula

```
SectorScore = 0.4 × avg_momentum_cdf + 0.4 × breadth_cdf + 0.2 × rotation_cdf
```

| Component | Weight | Meaning |
|-----------|--------|---------|
| Avg Momentum CDF | 40% | Sector trend strength (normalized) |
| Breadth CDF | 40% | Participation within sector (normalized) |
| Rotation CDF | 20% | Capital flowing into sector (normalized) |

### 5.2 Sector Selection & Cross-Allocation

**Module:** `sector_allocation.py`

1. **Pick Top 4 Sectors** by `sector_score` on each rebalance date
2. **Compute Sector Weights:**
   ```
   sector_weight_i = sector_score_i / Σ(top_4_scores)
   ```
3. **Cross-Allocate** (sector × cap bucket matrix):
   ```
   target_allocation = sector_weight × cap_weight
   ```
4. **Redistribute:** If a sector-cap combo has no stocks, redistribute within the sector to available combos

#### Outputs

- `sector_allocation_summary.csv` — Top 4 sectors + weights per rebalance date
- `sector_cap_allocation.csv` — Full sector × cap matrix with final allocations

---

## 6. Step 4: Stock Selection

**Module:** `stock_allocation.py`

For each sector-cap bucket on each rebalance date:

1. **Load Stocks** — All stocks in that sector-cap combination
2. **Filter** — Only keep stocks where:
   ```
   momentum_z_top4_avg > 1.2
   ```
   (Sustained strong momentum, not one-day spikes)
3. **Rank & Select** — Top 4 stocks by `stock_score`
4. **Allocate** — Proportional to stock_score:
   ```
   stock_weight = stock_score / Σ(top_4_scores)
   stock_allocation = bucket_allocation × stock_weight
   ```
5. **Redistribute** — If a bucket has 0 qualifying stocks, redistribute its allocation to other cap buckets within the same sector

> **Key Filter:** The `momentum_z_top4_avg > 1.2` threshold ensures only stocks with consistently strong momentum (average of top 4 readings over 20 days) are selected. This filters out one-day momentum spikes.

---

## 7. Stock Score Methodology

### 7.1 Components

#### Momentum Z-Score (Weight: 40%)

```
momentum_z = rolling_zscore(momentum_20d, window=120)
Where: momentum_20d = ln(Close_t / Close_{t-20})
```

Measures how extreme the current 20-day momentum is relative to its own 120-day history. A high z-score means the stock is trending significantly stronger than its historical norm.

#### Volatility Expansion (Weight: 40%)

```
vol_expansion = ATR_20 / ATR_50
```

Captures whether volatility is expanding (ratio > 1) or contracting (ratio < 1). Expanding volatility at the start of a move often signals the beginning of a significant trend.

#### Momentum Acceleration (Weight: 20%)

```
momentum_accel = momentum_20d − momentum_40d
```

Measures whether short-term momentum is accelerating relative to longer-term momentum. Positive values indicate the stock is picking up speed.

### 7.2 Composite Score

```
stock_score = 0.4 × rolling_pctrank(momentum_z, 20d)
            + 0.4 × rolling_pctrank(vol_expansion, 20d)
            + 0.2 × rolling_pctrank(momentum_accel, 20d)

Result range: [0, 1] (percentile rank)
```

Each component is first converted to a **20-day rolling percentile rank** (0 to 1), then combined with the specified weights. This ensures all components are on the same scale regardless of their absolute magnitudes.

### 7.3 Momentum Z Top-4 Average

```
momentum_z_top4_avg = average of 4 highest momentum_z values in a 20-day rolling window
```

Used as a **pre-filter** in stock selection (Layer 4). Stocks must have `momentum_z_top4_avg > 1.2` to be considered, ensuring sustained momentum quality.

---

## 8. Output Files Reference

### 8.1 Daily Outputs

| File | Rows | Description |
|------|------|-------------|
| `daily_reference.csv` | ~752 per date | Market-level signals + z-scores (19 columns) |
| `_breadth.csv` | ~752 per date | Cap-bucket breadth (12 columns) |
| `stock_files/{SYMBOL}.csv` | ~2103 each | Per-stock OHLCV + all metrics (18 columns) |

### 8.2 Rebalance-Date Outputs (Every 10 Trading Days)

| File | Description | Key Columns |
|------|-------------|-------------|
| `allocation_summary.csv` | Layer 1: Equity vs Cash | equity_weight, cash_weight |
| `cap_allocation.csv` | Layer 2: Cap allocation | alloc_large, alloc_mid, alloc_small, alloc_micro, alloc_cash |
| `sector_allocation_summary.csv` | Layer 3: Top 4 sectors | sector_1..4, weight_1..4 |
| `sector_cap_allocation.csv` | Layer 3: Sector × cap matrix | sector, market_cap, target_allocation, final_allocation |
| `stock_allocation.csv` | Layer 4: Stock picks | symbol, stock_score, stock_weight, stock_allocation |

### 8.3 Sector Reference

| File | Description |
|------|-------------|
| `daily_sector_reference.csv` | Sector-level signals: eigenvalues, breadth, momentum, rotation, z-scores, sector_score (~36k rows = ~750 days × ~35 sectors) |

---

## 9. Configuration & Parameters

### 9.1 Core Parameters (`config.py`)

| Parameter | Value | Usage |
|-----------|-------|-------|
| ROLLING_WINDOW | 20 | Correlation matrix, TER, momentum |
| REBALANCE_DAYS | 10 | Rebalance frequency (trading days) |
| ZSCORE_LOOKBACK | 120 | Rolling z-score window (min 20) |
| MOMENTUM_WINDOW | 20 | Momentum for breadth, stock metrics |
| MOMENTUM_SLOW_WINDOW | 40 | Slow momentum for acceleration |
| ATR_FAST_WINDOW | 20 | Fast ATR for volatility expansion |
| ATR_SLOW_WINDOW | 50 | Slow ATR for volatility expansion |
| TOP_STOCKS_PER_BUCKET | 4 | Max stocks per sector-cap bucket |
| MOMENTUM_Z_TOP4_AVG_MIN | 1.2 | Minimum momentum filter threshold |

### 9.2 Sector Eigen Parameters

| Parameter | Value | Usage |
|-----------|-------|-------|
| CORR_WINDOW | 60 | Sector correlation matrix window |
| MIN_CORR_SECTORS | 3 | Minimum sectors for eigen computation |
| ROTATION_LAG | 20 | Lag for sector eigenvector rotation |

### 9.3 Scoring Weights Summary

| Score | Components |
|-------|------------|
| **Stock Score** | 40% Momentum Z rank + 40% Vol Expansion rank + 20% Momentum Accel rank |
| **Sector Score** | 40% Momentum CDF + 40% Breadth CDF + 20% Rotation CDF |
| **Risk Score** | 30% Crowding + 20% Vol Score + 20% (1−Breadth) + 15% Breadth Delta + 15% Return Delta |
| **Equity Score** | −Φ(eigen_z−1) + Φ(breadth_5d_z) + Φ(top10_z) + Φ(all_return_z) |
