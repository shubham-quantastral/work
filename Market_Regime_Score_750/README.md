# Market Regime Score (MRS)

Pipeline to compute SuperTrend features on hourly and daily timeframes for NSE stocks, then aggregate them into a single Market Regime Score (MRS) that quantifies the current market environment on a 0–100 scale.

## Project Structure

```
.
├── config.py                    # All configuration constants and weights
├── .env                         # AWS credentials (not committed)
├── nifty_stock_universe.csv     # Universe of NSE stocks (Symbol column)
├── main.py                      # Entry point — orchestrates all steps
├── create_1h.py                 # Fetches 5-min S3 data and resamples to 1H
├── hourly_feature.py            # Computes SuperTrend on 1H data per symbol
├── daily_feature.py             # Fetches daily S3 data and computes SuperTrend
├── hourly_combine_feature.py    # Aggregates hourly breadth metrics across all symbols
├── daily_combine_feature.py     # Aggregates daily breadth metrics across all symbols
├── calculate_mrs.py             # Combines daily + hourly breadth into final MRS
├── one_hour_folder/             # Output: per-symbol 1H OHLCV + features CSVs
├── one_day_folder/              # Output: per-symbol daily OHLCV + features CSVs
├── hourly_combine_feature.csv   # Aggregated hourly breadth percentile scores
├── daily_combine_feature.csv    # Aggregated daily breadth percentile scores
├── mrs.csv                      # Final MRS output (one row per hourly bar)
└── missing_symbols_report.csv   # Symbols absent from 5-min or daily S3 data
```

## Configuration (`config.py`)

| Key | Value |
|-----|-------|
| `S3_BUCKET` | `your-s3-bucket` |
| `S3_KEY_PARQUET_DAILY` | Path to daily OHLCV parquet on S3 |
| `S3_KEY_PARQUET_5MINUTE` | Prefix for 5-min parquet files on S3 |
| `UNIVERSE_CSV` | `nifty_stock_universe.csv` |
| `OUTPUT_FOLDER_FOR_1H` | `one_hour_folder` |
| `OUTPUT_FOLDER_FOR_1D` | `one_day_folder` |
| `SUPERTREND_PERIOD` | `22` |
| `SUPERTREND_MULTIPLIER` | `4` |
| `PERCENTILE_LOOKBACK` | `252` (trading days) |
| `START_DATE` | `2023-01-01` |

## Setup

```bash
pip install boto3 pandas pyarrow python-dotenv
```

Fill in `.env` with your AWS credentials:

```
AWS_ACCESS_KEY_ID=...
AWS_SECRET_ACCESS_KEY=...
AWS_DEFAULT_REGION=ap-south-1
```

## Running

```bash
python main.py
```

### What it does

1. **create_1h.py** — Lists all `*.parquet` files under `S3_KEY_PARQUET_5MINUTE`, loads each symbol's file, filters to market hours (09:15–15:30), resamples to 1H OHLCV, saves `one_hour_folder/{Symbol}.csv`.

2. **hourly_feature.py** — Reads each `one_hour_folder/{Symbol}.csv`, computes SuperTrend (period=22, multiplier=4), overwrites the file with added `supertrend` and `supertrend_direction` columns (1 = bullish, -1 = bearish).

3. **daily_feature.py** — Loads the single daily parquet from S3, slices per symbol, computes SuperTrend, saves `one_day_folder/{Symbol}.csv`.

4. **daily_combine_feature.py** — Aggregates across all symbols on the daily timeframe (see MRS Calculation below), saves `daily_combine_feature.csv`.

5. **hourly_combine_feature.py** — Same aggregation on the hourly timeframe, saves `hourly_combine_feature.csv`.

6. **calculate_mrs.py** — Combines the two breadth CSVs into the final `mrs.csv`.

7. **missing_symbols_report.csv** — Created at the end; columns:
   - `Symbol`
   - `Missing_in_5min_S3` — `True` if not found in the 5-min S3 prefix
   - `Missing_in_daily_S3` — `True` if not found in the daily parquet

---

## MRS Calculation

The MRS is built in three layers: **raw breadth metrics → percentile scores → weighted composites**.

### Layer 1 — SuperTrend per Symbol

For every symbol and every timeframe (1H and 1D), `supertrend_direction` is computed:
- `+1` — close is above the SuperTrend line (bullish)
- `-1` — close is below the SuperTrend line (bearish)

Parameters: period = 22, multiplier = 4, ATR smoothed with Wilder's EWM.

---

### Layer 2 — Raw Breadth Metrics (cross-sectional)

#### Daily timeframe (`daily_combine_feature.py`)

| Metric | Formula | Meaning |
|--------|---------|---------|
| **DB** (Daily Breadth) | `stocks above daily SuperTrend / total stocks` | Fraction of universe in a daily uptrend |
| **BM** (Breadth Momentum) | `DB(t) − DB(t−15)` | 15-day change in breadth — are more stocks entering uptrends? |
| **BA** (Breadth Acceleration) | `BM(t) − BM(t−5)` | 5-bar change in momentum — is the rate of improvement accelerating? |
| **TSB** (Trend Structure Breadth) | `stocks where supertrend(t) > supertrend(t−5) / total` | Fraction of universe with a rising SuperTrend level — slope health |

#### Hourly timeframe (`hourly_combine_feature.py`)

Same logic applied to 1H bars:

| Metric | Formula |
|--------|---------|
| **HB** (Hourly Breadth) | `stocks above hourly SuperTrend / total stocks` |
| **HBM** (Hourly Breadth Momentum) | `HB(t) − HB(t−15)` |
| **HBA** (Hourly Breadth Acceleration) | `HBM(t) − HBM(t−5)` |
| **HTSB** (Hourly Trend Structure Breadth) | `stocks where hourly supertrend(t) > supertrend(t−5) / total` |

---

### Layer 3 — Rolling Percentile Scores (0–100)

Each raw metric is converted to a **252-day rolling percentile rank** (1764-bar window for hourly).  
A score of 80 means the current reading is higher than 80% of all readings in the past year — removing scale differences and making all inputs comparable.

| Percentile | Derived from |
|------------|-------------|
| **DBP** | percentile rank of DB |
| **BMP** | percentile rank of BM |
| **BAP** | percentile rank of BA |
| **TSP** | percentile rank of TSB |
| **HBP** | percentile rank of HB |
| **HBMP** | percentile rank of HBM |
| **HBAP** | percentile rank of HBA |
| **HTSP** | percentile rank of HTSB |

---

### Layer 4 — Composite Scores & Final MRS (`calculate_mrs.py`)

#### Hourly Regime Score (HRS)

```
HRS = 0.35·HBP + 0.30·HBMP + 0.15·HBAP + 0.20·HTSP
```

| Component | Weight | Rationale |
|-----------|--------|-----------|
| HBP — breadth level | 35% | How many stocks are currently in an hourly uptrend |
| HBMP — breadth momentum | 30% | Is breadth expanding or contracting intra-day? |
| HBAP — breadth acceleration | 15% | Is the change in breadth speeding up? |
| HTSP — trend structure | 20% | Are hourly SuperTrend levels themselves rising? |

#### Daily Regime Score (DRS)

```
DRS = 0.35·DBP + 0.25·BMP + 0.15·BAP + 0.25·TSP
```

| Component | Weight | Rationale |
|-----------|--------|-----------|
| DBP — breadth level | 35% | How many stocks are in a daily uptrend |
| BMP — breadth momentum | 25% | Trend in daily breadth over 15 days |
| BAP — breadth acceleration | 15% | Second derivative of daily breadth |
| TSP — trend structure | 25% | Are daily SuperTrend levels rising across the universe? |

#### Market Regime Score (MRS)

```
MRS = 0.60·DRS + 0.40·HRS
```

Daily regime gets 60% weight (structural, slower-moving) and hourly gets 40% (tactical, real-time).  
Daily values are **forward-filled** onto each hourly bar so both timeframes align.

MRS ranges from **0 to 100**.

---

### Portfolio Action Thresholds

| MRS Range | Regime | Suggested Posture |
|-----------|--------|-------------------|
| > 75 | **Bull** | Equity 100% · Pullback longs allowed · Aggressive breakouts · No shorts |
| 55 – 75 | **Moderate Bull** | Equity 70% · Reduced breakouts · Call spreads allowed · No shorts |
| 35 – 55 | **Neutral** | Equity 30–50% · Increased cash · Call & put spreads · Relative shorts |
| ≤ 35 | **Bear** | Equity 0–20% · Spreads · Directional shorts |

---

## SuperTrend Logic

Uses Wilder's smoothing (EWM) for ATR. Direction: `1` = price above SuperTrend (bullish), `-1` = price below (bearish).
