# Dynamic Stop-Loss on Exhaustion — Calculation Pipeline

A Python pipeline that computes momentum, volatility, exhaustion, and dynamic stop-loss features for NSE indices and ETFs, then uploads per-symbol results to AWS S3.

## Overview

The pipeline reads OHLCV (Open/High/Low/Close/Volume) data from S3 in Parquet format, calculates a rich set of quantitative features for each symbol, and writes the output back to S3 as CSV files. It supports two modes controlled via `config.py`:

- **INDEX** — NSE index symbols (sourced from `index_list.csv`)
- **ETF** — NSE ETF symbols (sourced from `etf_list.csv`)

## Features Computed

| Category | Features |
|---|---|
| **Efficiency Ratio** | 30/60/90-day ER, dynamic ER using financial-year rolling window |
| **Returns** | Absolute return (30/60/90d), daily return, rolling 30d return |
| **Volatility** | 30/60/90-day rolling volatility, weighted combined volatility |
| **Supertrend** | Supertrend (22,4) and fast Supertrend (10,3) with direction signals |
| **Moving Averages** | MA10, MA20, MA25, MA33, MA50, MA120 |
| **Exhaustion Indicators** | Positive return stats, % positive close days, extreme strength %, exhaustion score, normalized return |
| **Distance & Z-Score** | Distance from MA50, MA50 distance z-score (252d lookback) |
| **Dynamic Stop-Loss** | Three segments: MA10, MA25, Supertrend (22,4) |
| **Rolling Highs/Lows** | 131d and 252d rolling max/min close, range, range midpoint condition |
| **Cross-Sectional** | Rolling 60d pairwise correlation, average correlation, estimated largest eigenvalue, eigenvalue z-score |
| **Allocation** | `final_allocation = combined_volatility / (avg_correlation + 0.2)` |

## Project Structure

```
calculation/
├── main.py             # Entry point — orchestrates the full pipeline
├── config.py           # All configurable parameters (S3 paths, windows, weights)
├── features.py         # Feature calculation functions (per-symbol and cross-sectional)
├── s3_utils.py         # S3 helper functions (read/write CSV, check existence)
├── index_list.csv      # NSE index symbols to process
├── etf_list.csv        # NSE ETF symbols to process
├── requirements.txt    # Python dependencies
└── .env                # AWS credentials (not committed)
```

## Configuration

All parameters are in `config.py`:

- **S3 paths** — source Parquet file, destination prefix, auxiliary output prefix
- **FILE_TYPE** — `"ETF"` or `"INDEX"` (determines column mapping and symbol list)
- **Ranking windows** — `[30, 60, 90]` with weights `{30: 0.5, 60: 0.3, 90: 0.2}`
- **Supertrend** — period/multiplier for standard (22/4) and fast (10/3)
- **Exhaustion** — short lookback (30d), long lookback (252d), rolling window (3d), extreme multiplier (2x), trigger threshold (3)
- **Moving averages** — `[10, 20, 25, 33, 50, 120]`
- **Risk-free rate** — 6% annually

## Setup

```bash
python -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

Create a `.env` file with your AWS credentials:

```
AWS_ACCESS_KEY_ID=your_key
AWS_SECRET_ACCESS_KEY=your_secret
AWS_REGION=ap-south-1
```

## Usage

```bash
python main.py
```

The pipeline will:

1. Load OHLCV data from S3 (Parquet)
2. Load symbol list from the local CSV file
3. Calculate rolling 60-day cross-sectional correlation and eigenvalue estimates, save to S3
4. For each symbol: compute all features, merge average correlation, calculate final allocation, and upload to S3

## Output

Results are saved to S3 under the configured destination prefix:

- **Per-symbol CSVs** — one file per symbol with all computed features
- **`rolling_correlation_eigenvalue.csv`** — daily average correlation, eigenvalue, and z-score
- **`pairwise_correlation.csv`** — daily pairwise correlations between all symbol pairs

## Dependencies

- pandas, numpy — data manipulation
- pyarrow — Parquet file support
- boto3 — AWS S3 access
- python-dotenv — environment variable loading
