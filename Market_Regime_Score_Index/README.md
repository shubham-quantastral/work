# Market Regime Score (MRS)

Pipeline to compute SuperTrend features on hourly and daily timeframes for NSE stocks.

## Project Structure

```
.
├── config.py                  # All configuration constants
├── .env                       # AWS credentials (not committed)
├── nifty_stock_universe.csv   # Universe of NSE stocks (Symbol column)
├── main.py                    # Entry point — orchestrates all steps
├── create_1h.py               # Fetches 5-min S3 data and resamples to 1H
├── hourly_feature.py          # Computes SuperTrend on 1H data
├── daily_feature.py           # Fetches daily S3 data and computes SuperTrend
├── one_hour_folder/           # Output: per-symbol 1H OHLCV + features CSVs
├── one_day_folder/            # Output: per-symbol daily OHLCV + features CSVs
└── missing_symbols_report.csv # Symbols absent from 5-min or daily S3 data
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

4. **missing_symbols_report.csv** — Created at the end; columns:
   - `Symbol`
   - `Missing_in_5min_S3` — `True` if not found in the 5-min S3 prefix
   - `Missing_in_daily_S3` — `True` if not found in the daily parquet

## SuperTrend Logic

Uses Wilder's smoothing (EWM) for ATR. Direction: `1` = price above SuperTrend (bullish), `-1` = price below (bearish).
