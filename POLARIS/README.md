# POLARIS — 70/30 hold-band

A long-only NSE strategy implementing `POLARIS 70_30_BAND.pdf`: rank every stock by 63-day
volatility-adjusted momentum, hold 15 momentum names (70%) + 10 low-vol-momentum names (30%)
equal-weight, rebalance every 33 trading days with a wide hold-band on exits, and halve net
exposure with a market-breadth (MBE) gate.

## Strategy overview

1. **Universe** — `symbol.csv`; NSE series duplicates (`-BE/-EQ/-BZ`) are spliced into one line per company (plain symbol's print wins on overlap). Point-in-time **liquid top 750** (NSE Momentum final-strategy PDF Section 1): on every rebalance (from the close before the rebalance day) first drop names whose NSE price band is 2% or 5% (`PRICE_BAND_EXCLUDE`, from the newest `sec_list_DDMMYYYY.csv` under `PRICE_BAND_S3_PREFIX`), then keep the `VOLATILITY_PREFILTER_SIZE` (1500) names with the highest vol63, then among those keep the top `LIQUID_UNIVERSE_SIZE` (750) by `turnover = close × mean(volume, 63d)`, membership frozen until the next rebalance. RS/vol ranks, the low-vol position, entries and MBE breadth are all computed within this universe; a held name that drops out gets no rank and decays out through the hold-band.
2. **Volatility** — `vol63` = sample std of the last 63 daily simple returns (x sqrt(252) to annualise).
3. **Signals** — `RS = 63d return / (vol63 x sqrt(63))`; momentum rank = RS descending; low-vol rank = vol63 ascending; low-vol-momentum position = ordering of `mom_rank + vol_rank` among RS > 0 names not in the momentum sleeve.
4. **Construction** — momentum sleeve 15 names @ 70%/15 = 4.67% each; low-vol sleeve 10 names @ 30%/10 = 3.0% each.
5. **Entry** — on a rebalance day freed slots are filled by the highest-RS names not held (momentum), then the best combined-rank RS > 0 names not held (low-vol). No intra-period entries.
6. **Exit (hold-band)** — a name is dropped only when its 5-day-average rank decays past the band: momentum rank > 60, low-vol position > 30. A missing signal (suspension, delisting, RS <= 0 for low-vol) counts as last place, so such names decay out rather than riding forever.
7. **Rebalance** — every 33 trading days: band exits, refill, reset everyone to sleeve equal weight.
8. **MBE gate** — 5 breadth features (% above 20/50/200-day SMA, 4.5% up/down thrust ratio, net new 52w highs - lows), each z-scored over 252 days, averaged, 10-day EMA. Checked daily on yesterday's score: go to 0.5x when score <= -0.5, back to 1.0x only when > -0.2. `MBE_EXECUTION="index_hedge"` (default) keeps the stocks and shorts NIFTY for (1 - exposure) x NAV at `HEDGE_COST_BPS` per switch/resize; `"scale_holdings"` sells the stocks down instead. `MBE_ENABLED=False` runs the ungated variant.
9. **Timing & costs** — every signal uses data up to yesterday's close, trades at today's close; 15 bps on stock notional.

## Repository layout

| File | Purpose |
|---|---|
| `config.py` | All strategy parameters, data source paths, and output locations. |
| `data_loader.py` | Loads the universe CSV and constituent/index OHLC from S3 (parquet); collapses series duplicates. |
| `dataset.py` | Universe -> close pivot -> top-1500 vol63 -> top-750 by turnover -> vol63 / RS / ranks (`Dataset`). |
| `ranker.py` | vol63, RS, cross-sectional ranks, 5-day-average rank. |
| `rs_score.py` | Close/volume pivots on the index trading calendar. |
| `mbe.py` | MBE breadth score and the daily hysteresis exposure gate. |
| `backtest.py` | Two-sleeve hold-band backtest, MBE hedge leg, lifecycle/trade-log tracking. |
| `metrics.py` | CAGR, Sharpe, drawdown, down-beta, IS/OOS Sharpe, turnover per rebalance, cost drag. |
| `report.py` | Multi-page PDF tearsheet. |
| `main.py` | Entry point: exports the RS matrix only. |
| `run_backtest.py` | Entry point: full backtest, metrics, report, exports. |
| `s3_utils.py` | S3 helpers. |

## Setup

```bash
pip install -r requirements.txt
```

Create a `.env` file (loaded via `python-dotenv`) with AWS credentials for S3 access, e.g.:

```
AWS_ACCESS_KEY_ID=...
AWS_SECRET_ACCESS_KEY=...
AWS_REGION=...
```

Data (constituent and index OHLC) is read from parquet files on S3 (`config.S3_SOURCE_FILE_PATH`, `config.S3_SOURCE_BACK_UP_FILE_PATH`); outputs are written to S3 (`config.S3_PATH_TO_SAVE`), and optionally also saved locally under `result/` if `config.SAVE_FILE_LOCALLY = True`.

## Usage

**Export the RS file** (stock × date matrix of vol-adjusted 63d momentum):

```bash
python main.py
```

**Run the full backtest** (equity curve, trade log, orders log, PDF report):

```bash
python run_backtest.py
```

Outputs are written under `result/backtest/` (if `SAVE_FILE_LOCALLY`) and uploaded to S3, named with a tag derived from the universe CSV name (e.g. `symbol_70_30_band_equity_curve.csv`).

## Key configuration (`config.py`)

- `START_DATE` / `BACKTEST_START_DATE` / `OOS_START_DATE` — data history start (warmup for the 252d MBE z-score), backtest start (spec: 2022-07-12), holdout start for the OOS Sharpe.
- `EXCLUDE_SME`, `SME_SUFFIXES` — drop NSE SME listings (`-SM/-ST`) from the universe.
- `PRICE_BAND_FILTER_ENABLED`, `PRICE_BAND_S3_PREFIX`, `PRICE_BAND_FILENAME_FORMAT`, `PRICE_BAND_EXCLUDE` — price-band filter on the rebalance universe (newest file by the date in its name; bands 2 / 5 dropped).
- `MOM_MAX_ANN_VOL` — skip new momentum entries with annualised vol63 above this (0.65; `None` = off).
- `SERIES_SUFFIXES`, `VOLATILITY_PREFILTER_SIZE`, `LIQUID_UNIVERSE_SIZE`, `LIQUIDITY_LOOKBACK_DAYS` — universe (1500 by vol63 -> 750 by turnover / 63d, re-picked every rebalance).
- `VOL_LOOKBACK_DAYS`, `MOMENTUM_LOOKBACK_DAYS` — signal windows (63/63).
- `MOM_SLEEVE_SIZE/WEIGHT`, `LOWVOL_SLEEVE_SIZE/WEIGHT` — 15 @ 70%, 10 @ 30%.
- `HOLD_BAND_AVG_DAYS`, `MOM_EXIT_RANK`, `LOWVOL_EXIT_RANK` — hold-band (5d avg, 60 / 30).
- `REBALANCE_EVERY_N_DAYS` (33), `TRANSACTION_COST_BPS` (15).
- `MBE_*`, `HEDGE_COST_BPS` — breadth gate (-0.5 / -0.2, 0.5x, 10d EMA) and its execution.

## Output files

- `rs_score_<tag>.csv` — RS matrix (stock × date).
- `<tag>_equity_curve.csv` — daily portfolio value, cash, sleeve counts, MBE score + breadth readings, gate exposure, hedge notional/P&L, net exposure, NIFTY close.
- `<tag>_trade_log.csv` — one row per round-trip (sleeve, entry → exit, P&L, exit reason).
- `<tag>_current_holdings.csv` — open positions with sleeve, RS, RS rank / 5d avg, low-vol position / 5d avg, annualised vol, days to next rebalance (plus the hedge leg, if on).
- `<tag>_rebalance_holdings.csv` — post-rebalance book on every rebalance day: sleeve, NEW_ENTRY/HELD, entry date, quantity, price, value, weight %, unrealized P&L, RS / rank / 5d avg, low-vol position, annualised vol (plus the hedge leg, if on).
- `<tag>_rebalance_universe.csv` — the ranked liquid universe each rebalance saw (yesterday's signals), sorted by RS rank: RS, 5d-avg rank, annualised vol, vol rank, low-vol position, close, and which sleeve holds it / NEW_ENTRY / HELD / EXITED.
- `<tag>_orders.csv` — one row per execution leg (entry/trim/topup/band exit/hedge).
- `<tag>_polaris_backtest_report.pdf` — summary metrics, equity/drawdown chart, MBE score/exposure chart, monthly returns heatmap, PnL distribution, top stocks by PnL.
