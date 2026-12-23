# Option Book backtest — NIFTY 50

Backtest of `Option Book Spec.pdf` (v1.0), NIFTY only:

- **Sleeve 1**: 09:20 ATM short straddle on 0/1 DTE (`sleeve1.py`)
- **Sleeve 2**: multi-timeframe Supertrend (5m/15m/1h/4h) ATM option buy (`sleeve2.py`)
- **Book**: sleeve-1 day P&L + sleeve-2 P&L booked on exit day (`backtest.py`)

All parameters are in `config.py`. Data paths/S3 sources are the same as `../logic_14_Option_buy`
(the local data folder defaults to that project's `backtest_data/`). AWS keys come from `.env`.

```bash
python -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python backtest.py --sync   # only if data is not local yet
.venv/bin/python backtest.py          # cache (first run, ~2 min) + backtest + reports
.venv/bin/python tests.py             # spec §8.4 unit tests
```

Outputs in `results/` (set `RESULTS_TO_S3 = True` to also upload):
`backtest.pdf`, `summary.txt`, `trades.csv`, `sleeve1_nifty_log.csv`, `sleeve2_log.csv`,
`book_daily.csv`, `supertrend_5m.csv`, `slippage_sensitivity.csv`, `reconciliation.csv`,
`data_notes.csv`, `equity.png`.

Deviations from the spec text (all driven by the spec's own reference trades or by data):
- Sleeve-1 ATM reference minute is the 09:20 close (spec says 09:19; only 09:20 reproduces §8.3).
- Lot size from the date schedule (25 → 75 on 2024-11-20 → 65 on 2025-12-30).
- Sleeve-2 signal: futures to 2026-06-18 (continuous + per-contract files), then an option-chain
  parity-forward proxy with a synthetic CE/PE range.
- Sessions with no real ATM quotes (|C−P| > 100, the sparse 2024-12-26 expiry) are skipped.
