# Option Book: live trading

Live version of `Option-Book-Strategy-Guide.pdf`, with the same four sleeves: ITM call buying, bull put spread, bear call spread and short strangle. It runs in **T-1 mode**: each decision uses data up to yesterday's close and is executed today at 09:20. The setup is the same as Quiet-Day Harvest: one process per day, `users.csv` roster, state/ledger crash-resume, execution-log fill checks and Google Chat alerts.

## Daily flow (IST)

| time | what happens |
|---|---|
| 09:08 | systemd timer starts the process. On a holiday it exits. |
| start | Builds **today's plan** from S3 history that ends at yesterday's close: POC / ROC / compression scores, RSI(14), ITM signal, entry, stop and 2R. The plan goes to GChat and `trades/option_book_daily_plan.csv`. |
| 09:20 | Runs the ITM exits (stop or 2R decided last night, or the 14th-session time exit), the ITM roll (on the session before expiry) and the ITM entry, then the weekly entries for flat sleeves. |
| 09:30 | Closes weekly structures expiring today, then enters any sleeve that was waiting for that exit. |
| all day | Strangle stop: if either leg trades at 3× or more of its entry price, both legs exit. |
| 15:20 | Short strangle same-day exit: any open strangle is bought back (`STR_EXIT_TIME_IST`; set to `None` to hold to the 09:30 expiry exit as in the PDF). |
| 15:30 | Process exits. It exits earlier if no strangle is open. |

Rules follow the PDF, with the backtest-audit fixes:
- 3/5-day profiles pool raw volume.
- The "15:25 price", the signal-day low and the profiles use raw futures prices (no carry adjustment).
- RSI > 63 at yesterday's close means no new entries.

ITM with 1 lot exits at 2R or the 14th session, whichever comes first. With 2 or more lots it uses the PDF split.

## Inputs

- **Futures history:** `s3://your-s3-bucket/userwise/strategy/satwik/fut_data_index_breeze/NIFTY/continuous_futures_<YYYY>.parquet.gz`, refreshed each evening. If it does not reach yesterday, the plan is marked **stale**: no new entries that day, plus a GChat alert. Time exits, rolls and weekly expiry exits still run.
- **Index daily OHLC:** `prod/nse/ohlcv/ohlcv_idx_parquet/ohlcv_idx.parquet`, used for RSI and the gap.
- **Instruments:** the Kite dump on S3, used for expiries, symbols and lot size.
- **Quotes:** the execution system's quotes websocket (front-month future plus option bands).

## Setup on the EC2 box

1. `python3 -m venv .venv && .venv/bin/pip install -r requirements.txt`
2. Copy `.env` from Quiet-Day Harvest (it holds `GCHAT_WEBHOOK_URL`).
3. Edit `users.csv`: set the real `client_id`, the lots per sleeve, and `status=active`.
4. Check `config.py`:
   - `LOGIC_NUMBER`: the order tag, `logic14` (Quiet-Day uses `logic10`).
   - `LIVE_TRADING_ENABLED`.
   - `NSE_HOLIDAYS`: add the next year's dates before January.
5. Install the systemd units from `deploy/` (instructions are in the service file).

## Files

| file | role |
|---|---|
| `option_book_live.py` | daily process: plan, 09:20 / 09:30 actions, strangle stop, crash-resume |
| `signals.py` | strategy maths (profiles, scores, RSI, Black-76 delta, strike picks) |
| `market_data.py` | S3 history loading and futures bar preparation |
| `users.py` | roster |
| `state_store.py` | lock, `state/book_state.json`, `orders_ledger.csv` |
| `order_router.py` | idempotent order sends (same wire format as Quiet-Day) |
| `fill_check.py` | COMPLETE check against the execution log, plus GChat |
| `replay_test.py` | runs the live code over past days with a fake clock and historical quotes (paper) |

## Outputs

- `trades/option_book_trades.csv`: one row per account per closed position. P&L is estimated from LTPs at send; the execution log has the real fills.
- `trades/option_book_daily_plan.csv`: one row per day with the scores and decisions.
- `state/`: state, ledger and raw order replies, mirrored to S3 under `S3_PATH_PREFIX`.

## Failure handling

- **Entry wings not confirmed COMPLETE:** they are reversed, the shorts are never sold, and the account goes to MANUAL_REVIEW with an alert.
- **Any other send or fill failure:** the account goes to MANUAL_REVIEW with an alert. Nothing is auto-unwound; square off by hand.
- **Position past expiry without an exit, or an ITM call that expired before it was rolled:** MANUAL_REVIEW with an alert.
- **Restart mid-action:** it resumes, and legs already sent are skipped via the ledger.
