# Nested Allocation System

An eigenvalue-based hierarchical portfolio allocation engine for NSE/Nifty stocks.
Capital flows top-down through four layers — from the equity/cash decision all the way
down to individual stock weights — every 10 trading days.

---

## How It Works

Think of allocation as a waterfall. Each layer decides what fraction of the money from
the layer above flows into the next level:

```
Total Capital (100%)
    │
    Layer 1:  How much Equity vs Cash?          → allocation_summary.csv
    │
    Layer 2:  Which cap bucket (Large/Mid/Small)?→ cap_allocation.csv
    │
    Layer 3:  Which 4 sectors?                  → sector_allocation_summary.csv
    │                                              sector_cap_allocation.csv
    Layer 4:  Which stocks (top 4 per bucket)?  → stock_allocation.csv
```

**Final weight for any stock:**
```
FinalWeight = EquityWeight × CapWeight × SectorWeight × StockWeight
```

---

## Project Structure

```
nested_allocation/
├── calculation/                      # Main calculation engine
│   ├── run.py                        # Entry point for Steps 1 & 2
│   ├── config.py                     # S3 paths, local paths, all parameters
│   ├── stock_calculations.py         # Step 1: per-stock metrics + market signals
│   ├── allocation_calculation.py     # Step 2: Layer 1 (equity/cash) + Layer 2 (cap)
│   ├── sector_eigen_calculation.py   # Step 3 prep: sector-level eigen + scores
│   ├── sector_allocation.py          # Step 3: top-4 sector selection + cross-allocation
│   ├── stock_allocation.py           # Step 4: stock selection within sector-cap buckets
│   ├── upload_to_s3.py               # Upload outputs to S3
│   ├── nifty_stock_universe.csv      # ~751 stocks: Symbol, Sector, Market Cap Bucket
│   ├── stock_files/                  # Generated: one CSV per stock with OHLCV + metrics
│   ├── daily_reference.csv           # Generated: market-level signals + z-scores (daily)
│   ├── _breadth.csv                  # Generated: cap-bucket breadth (daily)
│   ├── allocation_summary.csv        # Generated: Layer 1 output (rebalance dates)
│   ├── cap_allocation.csv            # Generated: Layer 2 output (rebalance dates)
│   ├── daily_sector_reference.csv    # Generated: sector scores per date
│   ├── sector_allocation_summary.csv # Generated: Layer 3 output
│   ├── sector_cap_allocation.csv     # Generated: Layer 3 cross-allocations
│   ├── stock_allocation.csv          # Generated: Layer 4 final stock weights
│   ├── stock_score_methodology.md    # How StockScore is computed
│   └── system_documentation.md      # Full system reference
│
└── download_files/                   # Universe & data download utilities
    ├── download_nifty_constituents.py# Downloads Nifty index CSVs → nifty_stock_universe.csv
    ├── nifty_stock_universe.csv      # Same universe file (copy)
    ├── allocation_guide.md           # Practical step-by-step guide with examples
    └── eigen_momentum_framework.md   # Theory: eigenvalues, RMT, momentum lifecycle
```

---

## Setup

```bash
# 1. Install dependencies
pip install pandas numpy boto3 pyarrow scipy python-dotenv requests

# 2. Set AWS credentials (needed to download S3 data)
cp calculation/.env.example calculation/.env
# Edit .env: AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY, AWS_DEFAULT_REGION

# 3. (Optional) Refresh the stock universe
cd download_files
python download_nifty_constituents.py
cp nifty_stock_universe.csv ../calculation/nifty_stock_universe.csv
```

---

## Running the Pipeline

The pipeline has four steps. Steps 1 & 2 run together via `run.py`.
Steps 3 & 4 are run separately after Step 2 completes.

```bash
cd calculation

# Steps 1 & 2: per-stock metrics + Layer 1 & 2 allocation
python run.py

# Step 3: sector eigen calculation (reads stock_files/)
python sector_eigen_calculation.py

# Step 3: sector allocation (reads daily_sector_reference.csv)
python sector_allocation.py

# Step 4: stock selection (reads sector_cap_allocation.csv + stock_files/)
python stock_allocation.py

# Upload all outputs to S3
python upload_to_s3.py
```

---

## Pipeline Details

### Step 1 — Stock Calculations (`stock_calculations.py`)

Downloads the OHLCV parquet from S3 (cached at `/tmp/ohlcv.parquet`), then for every
stock in the universe computes:

| Metric | Description | Window |
|--------|-------------|--------|
| `log_return` | ln(P_t / P_{t-1}) | daily |
| `ter` | Trend Efficiency Ratio: \|net move\| / Σ\|daily moves\| | 20d |
| `momentum_20d` | ln(P_t / P_{t-20}) | 20d |
| `return_delta` | Mom20d(t) − Mom20d(t−10) | 20d + 10d lag |
| `vol_score` | min(1, ATR_10 / ATR_30 / 2) | 10d / 30d |
| `eigenvector_weight` | Stock's weight in λ₁ eigenvector | rolling 20d |
| `rotation` | eigenvector(t) − eigenvector(t−10) | 10d lag |
| `momentum_z` | Rolling z-score of momentum_20d | 120d lookback |
| `vol_expansion` | ATR_20 / ATR_50 | 20d / 50d |
| `momentum_accel` | Momentum_20d − Momentum_40d | 20d / 40d |
| `stock_score` | Composite score (see below) | 20d rolling pct |
| `momentum_z_top4_avg` | Avg of top-4 momentum_z in last 20d | 20d window |

**Eigen decomposition** is computed daily across all ~751 stocks:
- Build 20×N matrix of log returns for the rolling window
- Compute N×N correlation matrix
- `np.linalg.eigh` → extract λ₁ (largest eigenvalue) and its eigenvector
- High λ₁ = stocks moving in sync = crowding / systemic stress

**Market-level signals** saved to `daily_reference.csv`:
`eigenvalue_1`, `eigen_z`, `rotation_strength`, `avg_ter`, `avg_vol_score`,
`daily_breadth`, `breadth_5d_avg`, `momentum_breadth`, `breadth_delta`,
`top10_return`, `all_return`, `equity_score`, `equity_score_5d_avg`, and their z-scores.

**Equity Score formula:**
```
EquityScore = −Φ(eigen_z − 1) + Φ(breadth_5d_avg_z) + Φ(top10_return_z) + Φ(all_return_z)
```
Where Φ = normal CDF. High crowding penalises; broad participation and strong returns reward.

**Cap-bucket breadth** (`_breadth.csv`): fraction of stocks with positive 20d price change,
broken out per Large / Mid / Small cap.

---

### Step 2 — Allocation Calculation (`allocation_calculation.py`)

Reads `daily_reference.csv` + `_breadth.csv`. Outputs on rebalance dates only (every 10
trading days).

**Layer 1 — Equity vs Cash (`allocation_summary.csv`):**
```
EquityWeight = clip((equity_score_5d_avg + 4) / 8, 0, 1)
CashWeight   = 1 − EquityWeight
```

**Layer 2 — Market Cap Allocation (`cap_allocation.csv`):**
```
CapWeight_i = Breadth_i / Σ Breadth
alloc_i     = EquityWeight × CapWeight_i
```
Allocations sum to 1: alloc_large + alloc_mid + alloc_small + alloc_cash = 1.0

---

### Step 3 — Sector Allocation

**Pre-computation (`sector_eigen_calculation.py` → `daily_sector_reference.csv`):**

Loads all per-stock CSVs, groups by sector, computes sector-average log returns, then:
- Rolling 60-day sector correlation matrix + eigen decomposition
- Sector breadth (fraction of stocks with positive 20d momentum per sector)
- Per-sector rotation (eigenvector(t) − eigenvector(t−20))
- Z-scores and CDFs for breadth, rotation, and avg momentum

**Sector Score:**
```
SectorScore = 0.4 × avg_momentum_cdf + 0.4 × breadth_cdf + 0.2 × rotation_cdf
```

**Allocation (`sector_allocation.py` → `sector_allocation_summary.csv`, `sector_cap_allocation.csv`):**

On each rebalance date:
1. Pick top 4 sectors by `sector_score`; sector weights = score / Σ score
2. Cross-allocate: for each of the 4 sectors × each cap bucket,
   `target = sector_weight × cap_weight`
3. If a sector-cap cell has no stocks in the universe, redistribute proportionally
   within the sector to the cap buckets that do have stocks

---

### Step 4 — Stock Selection (`stock_allocation.py` → `stock_allocation.csv`)

For each sector × cap bucket on each rebalance date:

**Stock Score (composite, all components normalized via 20-day rolling percentile):**
```
StockScore = 0.4 × roll_pct(Momentum_Z)
           + 0.4 × roll_pct(VolatilityExpansion)
           + 0.2 × roll_pct(MomentumAcceleration)
```

**Selection process:**
1. Filter: only stocks with `momentum_z_top4_avg > 1.2` qualify (sustained strong momentum)
2. Rank: take top 4 by `stock_score` within each sector-cap bucket
3. Weight: `stock_weight = stock_score / Σ stock_scores`
4. If a bucket has 0 qualifying stocks, redistribute its allocation proportionally
   to other successful cap buckets in the same sector

---

## Key Parameters

| Parameter | Value | Description |
|-----------|-------|-------------|
| `ROLLING_WINDOW` | 20 | Days for correlation matrix, TER, momentum |
| `REBALANCE_DAYS` | 10 | Rebalance every N trading days |
| `ZSCORE_LOOKBACK` | 120 | Rolling lookback for z-score normalization |
| `MOMENTUM_WINDOW` | 20 | Momentum and cap-breadth window |
| `MOMENTUM_SLOW_WINDOW` | 40 | Slow momentum (acceleration calculation) |
| `ATR_FAST_WINDOW` | 20 | Fast ATR for volatility expansion |
| `ATR_SLOW_WINDOW` | 50 | Slow ATR for volatility expansion |
| `TOP_STOCKS_PER_BUCKET` | 4 | Max stocks picked per sector-cap bucket |
| `MOMENTUM_Z_TOP4_AVG_MIN` | 1.2 | Minimum momentum_z_top4_avg to qualify |

---

## Output Files Reference

| File | Contents | Frequency |
|------|----------|-----------|
| `stock_files/{SYMBOL}.csv` | OHLCV + all per-stock metrics | daily rows |
| `daily_reference.csv` | Market-level signals + z-scores + equity_score | daily |
| `_breadth.csv` | Cap-bucket momentum breadth | daily |
| `allocation_summary.csv` | Layer 1: equity_weight, cash_weight | rebalance dates |
| `cap_allocation.csv` | Layer 2: alloc_large/mid/small, cap weights | rebalance dates |
| `daily_sector_reference.csv` | Sector scores, breadth, rotation per sector per date | daily |
| `sector_allocation_summary.csv` | Layer 3: top-4 sectors + weights | rebalance dates |
| `sector_cap_allocation.csv` | Layer 3: sector × cap cross-allocations | rebalance dates |
| `stock_allocation.csv` | Layer 4: final stock weights and allocations | rebalance dates |

---

## S3 Data Paths

| What | Path |
|------|------|
| Source OHLCV | `s3://your-s3-bucket/prod/nse/ohlcv/ohlcv_nse_frontend_woInd_parquet/ohlcv_nse_frontend_woInd.parquet` |
| Per-stock CSVs | `s3://your-s3-bucket/userwise/strategy/shubham/nested_allocation/eq/{SYMBOL}.csv` |
| Allocation aux files | `s3://your-s3-bucket/userwise/strategy/shubham/nested_allocation/aux_file/` |

---

## Stock Universe

`nifty_stock_universe.csv` (~751 stocks) is built by `download_files/download_nifty_constituents.py`,
which pulls from NSE index constituent lists:

- **Market cap classification**: Nifty LargeMidCap250 (Large), Nifty MidCap100 (Mid),
  Nifty SmallCap250 (Small), remainder (Micro)
- **Sector classification**: assigned from ~24 Nifty sector index memberships
  (Banking, IT, FMCG, Pharma, Metal, Auto, PSU Bank, Healthcare, Financial Services, etc.),
  falling back to NSE Industry when no sector index match exists

---

## Why Eigenvalues?

The dominant eigenvalue λ₁ of the stock correlation matrix measures how much a single
market factor explains cross-stock movement:

- **Low λ₁** — stocks move independently → healthy environment for momentum strategies
- **High λ₁** — stocks move in lockstep → crowding, panic, systemic stress

The eigenvector associated with λ₁ reveals *which* stocks are driving the dominant factor.
Rotation of that eigenvector over time detects capital flows between sectors.

This structural signal acts as a leading indicator — detecting stress buildup before
it appears in price-based signals.

---

## Documentation

| File | Contents |
|------|----------|
| `calculation/README.md` | Deep dive into calculation steps and formulas |
| `calculation/system_documentation.md` | Complete system reference |
| `calculation/stock_score_methodology.md` | StockScore formula and interpretation |
| `download_files/allocation_guide.md` | Practical worked examples for each layer |
| `download_files/eigen_momentum_framework.md` | Theory: eigenvalues, RMT, momentum lifecycle |
