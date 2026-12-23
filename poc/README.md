# Quarterly Value-Area Breakout — POC backtest

Backtest of the *"Quarterly Value-Area Breakout"* leveraged-ETF momentum system
(see `Quarterly Value-Area Breakout.pdf`).

## ⚠️ Timeframe deviation (read this first)

The published strategy runs on **1-hour bars**. The only data available is the
**EOD (daily) OHLCV** store, so this POC runs the *identical logic on daily bars*:

| Spec (hourly)                                   | This POC (daily)                                  |
|------------------------------------------------|--------------------------------------------------|
| volume profile from intraday bars              | profile from daily (H+L+C)/3 & daily volume       |
| entry = hourly close crosses above VAH         | entry = **daily** close crosses above VAH         |
| ranking = 200 **hourly**-bar RS vs SPY         | ranking = `RS_LOOKBACK_DAYS` (=30) trading-day RS |
| hold 21 trading days                           | unchanged                                         |

Everything else is per spec: 63-day / quarter profile window, refresh every 5
trading days, 40 histogram bins, 70% value area, long-only, max 3 positions,
equal weight = equity/3, no stop-loss, no profit target, 5 bps/side cost.

**Results will not reproduce the PDF's track record** — treat this as a
daily-frequency approximation.

## Data source

- Universe ETFs + `SPY` benchmark: `s3://.../mohnish/eod_data/us/ohlcv/etf_adjusted/{sym}.parquet.gz`
  (adjusted daily OHLCV, one file per symbol).
- The user-supplied `.../usa/ohlcv/equity_adjusted` prefix holds **individual
  equities only** — none of the 21 leveraged ETFs nor SPY are in it — so
  `config.S3_SOURCE_FILE_PATH` points at `etf_adjusted`. Both paths are kept in
  `config.py`.

## Universe — `symbols.csv`

The 21 long / bullish leveraged ETFs from section 2 of the spec:
`TQQQ QLD SPXL UPRO SSO SOXL TNA UGL DGP AGQ UCO BOIL NUGT JNUG GUSH ERX NVDL AAPU GGLL AMZU TSLL`.
(Single-stock ETFs NVDL/AAPU/GGLL/AMZU/TSLL only list from 2022, so they simply
produce no signals before then.)

## Run

```bash
pip install pandas numpy pyarrow boto3 matplotlib python-dotenv
# AWS creds in ./.env  (AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY / AWS_REGION)
python run.py
```

## Config — `config.py`

Every parameter lives there. Key ones: `CALCULATION_START_DATE` (2018-01-01),
`BACKTEST_START_DATE` (2020-01-01), `S3_PATH_TO_SAVE`, `INITIAL_CAPITAL`
($10,000), `PROFILE_WINDOW_DAYS`, `PROFILE_REFRESH_DAYS`, `HIST_BINS`,
`VALUE_AREA_PCT`, `RS_LOOKBACK_DAYS`, `MAX_POSITIONS`, `HOLD_DAYS`,
`COST_BPS_PER_SIDE`.

## Outputs

Written to `./result/` (local) and `S3_PATH_TO_SAVE` (S3):

| file | contents |
|------|----------|
| `equity_curve.csv`        | daily cash / positions value / equity / # positions / holdings |
| `trade_log.csv`           | one row per round-trip (`status` = closed / open) |
| `orders.csv`              | one row per execution leg (BUY / SELL) |
| `signals.csv`             | every VAH breakout detected + action (ENTER / SKIP_NO_SLOT / SKIP_NO_CASH) |
| `value_area_levels.csv`   | POC / VAH / VAL time series per symbol |
| `current_holdings.csv`    | open positions at the last backtest date |
| `yearly_returns.csv`      | calendar-year return + intra-year max drawdown |
| `benchmark_equity.csv`    | SPY buy & hold on the same window |
| `metrics.json`            | headline performance metrics |
| `run_manifest.json`       | full config + universe load report + metrics |
| `backtest_report.pdf`     | summary + equity/drawdown + yearly/trade-dist charts |

## Files

`config.py` · `symbols.csv` · `s3_io.py` (S3 read/write) ·
`data_loader.py` (universe + OHLCV panels) · `value_area.py` (POC/VAH/VAL) ·
`rs.py` (relative strength) · `backtest.py` (event loop) · `metrics.py` ·
`report.py` · `run.py` (orchestration).

## Modelling notes / caveats

- The profile active on bar *t* is computed from the trailing 63 bars **up to and
  including t** (causal, no lookahead) — so the breakout bar's own high feeds the
  histogram and can nudge VAH up slightly, making the trigger marginally
  conservative.
- Position sizing uses total equity (cash + MTM) / 3 at the pre-entry snapshot;
  each entry is capped at available cash so cash never goes negative.
- Time exit fires on the first bar ≥ `HOLD_DAYS` trading days after entry; if the
  name is untradeable that bar it rolls to the next.
- No survivorship adjustment beyond what the adjusted data already encodes; the
  universe is fixed (the 21 named ETFs).
