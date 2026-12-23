# Option Weekly POC — backtester

Independent backtester for the two strategies in `Option Weekly POC ratio.pdf` (v1, 14-Dec-2026).
It is for research only and never places orders.

| Strategy | File | What it does |
|---|---|---|
| 1. Weekly POC-retest ratio (NIFTY) | `weekly.py` | A weekly volume-profile setup, then a 15-min retest of the POC. Opens a +2 ITM (0.60Δ) / −1 ATM put ratio in the next-week expiry and converts to 2:2 when the trigger high is touched. Exits at 15:15 on expiry day. |
| 2. Quarterly value-migration ratio (NIFTY, BANKNIFTY) | `quarterly.py` | A breakout from the Q−1 value area while value migrates from Q−2 to Q−1. Monthly options ratio with a 5 × candle target, 2:2 conversion at the far edge, monthly rolls and a time stop at the end of Q+1. Also has a `futures` switch for the short side (section 7). |

Shared modules: `levels.py` (40-bin volume profile, Black-76 IV and delta, strike selection), `data.py` (S3 sync, front-month futures, Upstox chains, lots, monthly calendar), `book.py` (fills, costs, capital, section 4.5 metrics), `report.py` (CSVs, reconciliation, PDF), `reference.py` (the spec's reference trades).
All parameters live in `config.py`.

## Run

```bash
python backtest.py --sync                # futures (continuous + per-contract), Upstox chains, index -> backtest_data/
python backtest.py                       # both strategies, both data modes, reports, upload to S3
python backtest.py --sweep               # + parameter sweeps (clean data) -> results/clean/parameter_sweep.csv
python backtest.py --strategy weekly --modes clean --set weekly.conversion=close15 --set weekly.exit_time=10:30
python backtest.py --no-upload
```

Results go to `results/<mode>/<run>/`, and also to `s3://your-s3-bucket/userwise/strategy/shubham/option_weekly_poc/result/`:

- `summary.txt`: every section 4.5 metric. That is trades, win %, net, PF, return on capital (total and per year), max DD in ₹ and % of capital, recovery days (or days underwater), return/MDD (total and per year), win and loss streaks with the worst losing run, net without the best 3 trades, and net by year. It also has the slippage stress at 0.1 / 0.25 / 0.5 %, the split by index and side, the result without proxy-data trades, and BANKNIFTY actual versus flat-30 lots.
- `trades.csv`, `fills.csv`: one row per trade (levels, trigger, legs, events, flags) and one row per fill.
- `reconciliation.csv`: compares each trade with the spec's reference trades (sections 5 and 6). Status is EXACT, WITHIN TOL, MISMATCH, MISSING or EXTRA.
- `daily_equity.csv`, `equity.png`, `backtest.pdf`: daily mark-to-market equity, drawdown, monthly and yearly views, best and worst trades, the reconciliation table and the trade log.
- `weekly_levels.csv`, `weekly_setups.csv`, `quarterly_levels_<IDX>.csv`, `data_notes.csv`.
- `futures_vs_options/`: section 7, the short side traded as a short future (near month rolled, or the 3rd-month contract held). Shows carry earned, roll costs and margin, against the option ratio.
- `results/README.txt`: an overview of every run.

## Data modes (`config.FUT_SOURCE`)

- `continuous` uses the Breeze continuous futures file as it is. This is the prototype's data, and it reproduces the reference levels and trades exactly.
- `clean` uses the same file, except on days where it skips a day or holds a far-month contract. There it uses the per-contract front month instead. This affects NIFTY on 5 days and BANKNIFTY on 14 days in Feb–Mar 2026.

## Known data limits

- Futures 1-min data ends on 2026-06-18 (continuous file: 2026-03-27). Later days use a proxy built from the option chain. It is the put-call-parity forward of the front monthly, with option volume rescaled to the futures daily volume. It has no intrabar high or low. Every trade that touches the proxy is flagged `proxy_levels`.
- Upstox option data starts in Oct-2024. The BANKNIFTY monthly files reach back to Jul/Aug-2024.
- BANKNIFTY "actual" lots are inferred from the volumes in each chain: 15 → 30 (Feb-25) → 35 (Jul-25) → 30 (Jan-26). The flat-30 reference figure is reported next to them.

## Weekly stop loss + time target (added 2026-12-19, not in the spec)

Config `WEEKLY`: `stop="va"`, `stop_trigger="touch"|"close"`, `hold_hours=N` (all off by default, so the
reference run and reconciliation are unchanged).

- Stop: short (puts) exits when NIFTY futures go above the **previous week's VAH**, long (calls) below the
  **previous week's VAL**. Rolling: each minute uses the profile of the week before that minute's week, so a
  trade still open next week uses this week's VAH/VAL. Acts one minute after the breaching 1-min bar.
- Target: exit `hold_hours` trading hours after entry (session minutes, rolls into the next day), never
  later than the expiry-day exit.
- The default run writes `weekly_sl_2h`, `weekly_sl_3h`, `weekly_sl_4h`, `weekly_sl_expiry` (both sides)
  and `weekly_stop_target_comparison.csv` per data mode. Single run:
  `python backtest.py --strategy weekly --set weekly.stop=va --set weekly.hold_hours=3 --set weekly.sides=short,long`
