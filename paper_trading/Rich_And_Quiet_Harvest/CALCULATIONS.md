# How This Strategy Calculates Values and P&L

Live paper-trading port of the "Rich & Quiet" backtest (Strategy B from the
NIFTY-PremiumHarvest report / Index-Condor-DTE-Suite methodology). Ported
onto the same live execution/quotes plumbing as `Option_Quiet_Day_Harvest`
(see that project's `TICK_DATA_FLOW.md` for how ticks reach the strategy).

## The big picture

Unlike Strategy A (0-DTE, decided and settled same day), Strategy B's signal
is computed at today's close and entered at **tomorrow's** open, then held
2-5 days to expiry (target 3). So every trading day the bot does up to three
things, in this order:

1. **Entry** (`OPEN_TIME`, ~09:16 IST): if yesterday's close computed a
   tradeable signal for today, sell the credit spread.
2. **Management** (`EOD_TIME`, ~15:25 IST): if a position is open (even one
   entered a few minutes ago, today), check expiry / price-stop / take-profit
   / stop-loss.
3. **Signal** (`EOD_TIME`, only if the day ends flat): compute tomorrow's
   candidate trade from today's close.

Because a script run only covers one day, the pending signal and any open
position are persisted to `LOG_DIR/pending_signal.json` and
`LOG_DIR/open_position.json` and picked up by the next day's run.

**Prerequisite:** run `bootstrap_history.py` once before the first live run.
It backfills `LOG_DIR/daily_history.csv` (daily OHLC + ATM IV) from the same
historical S3 data the backtest used, so the gates are meaningful from day
one instead of silently standing aside for months while enough live history
accumulates.

## Step 1: Q1 -- the vega gate (is IV rich?)

```python
atm_iv = today's ATM implied vol   # see "Where ATM IV comes from" below
rv20   = annualized realized vol, 20-day window, off daily closes
vrp    = atm_iv - rv20
iv_rank = percentile of atm_iv within the trailing 120 trading days
```

- **PASS** iff `vrp > 0` AND `iv_rank >= 50`.

**Example:** `atm_iv = 14.0%`, `rv20 = 10.5%` -> `vrp = +3.5%` (rich). If
today's IV sits at the 62nd percentile of the trailing 120 days ->
`iv_rank = 62 >= 50` -> **Q1 PASSES**.

### Where ATM IV comes from (live quotes have no IV field)

The live quotes server only gives `ltp`/`bid`/`ask` (see
`Option_Quiet_Day_Harvest/TICK_DATA_FLOW.md`) -- no Greeks. So at `EOD_TIME`,
`bs_iv.py` inverts Black-Scholes off the live CE/PE LTPs at the strike
nearest the day's close, for whichever NIFTY options expiry is nearest
(`resolve_nearest_expiry`), using a constant 7% risk-free rate
(`config.RISK_FREE_RATE`). The average of the call-implied and put-implied
vol is today's ATM IV, appended to `daily_history.csv` for tomorrow's (and
all future) IV-rank calculations.

## Step 2: Q2 -- the gamma gate (is the tape quiet?)

```python
rv5 = annualized realized vol, 5-day window
```

- **PASS** iff `rv5 < rv20` -- short-term vol below long-term vol means the
  tape is quieting down, not blowing up.

**Example:** `rv5 = 9.0% < rv20 = 10.5%` -> **Q2 PASSES**.

Both gates must pass to trade. If either fails, the bot stands aside for the
day (still logs the full calculation to `rich_and_quiet_signals_all.csv` for
visibility).

## Step 3: Q3 -- CPR bias and strike selection

Computed from **last week's** high/low/close of the daily-bar history (a
weekly `W-FRI` resample):

```python
PP = (H + L + C) / 3        # pivot
TC = (PP + H) / 2           # top of CPR
BC = (PP + L) / 2           # bottom of CPR
S1 = 2*PP - H               # support 1  -- bull-put short strike
R1 = 2*PP - L                # resistance 1 -- bear-call short strike
```

- `spot > TC` -> **bullish** -> sell a bull-put spread at `S1` (hedge ~1% below)
- `spot < BC` **and** confirmed downtrend (close < 50-DMA and 50-DMA falling)
  -> **bearish** -> sell a bear-call spread at `R1` (hedge ~1% above)
- otherwise -> **neutral** -> iron condor (bull-put at `S1` + bear-call at `R1`)

**Example:** prior week H=24,600 L=24,300 C=24,500 -> `PP=24,467`,
`TC=24,533`, `BC=24,383`. Today's spot 24,600 > TC -> **bullish** -> sell the
24,450 put (S1 rounded), buy the 24,200 hedge (~1% below).

## Step 4: Resolving the entry expiry

Given tomorrow's entry date, `resolve_expiry_by_calendar_dte()` picks the
upcoming NIFTY options expiry whose **calendar-day** distance from the entry
date is closest to `DTE_TARGET=3`, within `[DTE_MIN=2, DTE_MAX=5]` --
calendar days, not trading days (this matches the backtest's
`find_chain_expiry` exactly; it differs from Strategy A's trading-day DTE).
If none exists in that window, `trade_signal = False` even if Q1/Q2 passed.

## Step 5: Entry (next day's open)

At `OPEN_TIME`, the bot looks up live premiums for the strikes chosen
yesterday and sells the spread:

```python
credit = p_short - p_hedge                          # bull_put / bear_call
credit = (p_put_short - p_put_hedge) + (p_call_short - p_call_hedge)  # iron_condor
```

If credit <= 0, or quotes are still missing by `ENTRY_CUTOFF_TIME`, the entry
is skipped for that day (logged, pending signal cleared, no position opened)
-- nothing is forced through at a bad price.

**Example:** sell 24,450 put @ 60, buy 24,200 put @ 32 -> `credit = 28 pts`.
`tp_trigger = 0.40 x 28 = 11.2`, `sl_trigger = 2.00 x 28 = 56.0`.

## Step 6: Daily management (every day at EOD, including entry day)

```python
if today >= expiry_date:
    settle intrinsically off spot (no live trade -- cash-settled)
elif price_stop_breached:       # spot through the short strike(s)
    close at live spread value
elif spread_value <= tp_trigger:
    close (take_profit)
elif spread_value >= sl_trigger:
    close (premium_stop)
else:
    hold -- never closed on a fixed calendar day otherwise
```

`spread_value` at expiry is intrinsic only (clip-based, same formula as
Strategy A's settlement -- see `Option_Quiet_Day_Harvest/CALCULATIONS.md`);
on every other exit it's the real live spread value from current CE/PE LTPs.

## Step 7: Costs

Same NSE premium-based cost model as Strategy A (`costs.py`, ~0.4 points per
leg). Entry cost is charged once at entry; a real exit (price-stop/TP/SL)
also charges an exit cost off the REAL exit premiums (more accurate than the
backtest, which approximates exit cost with entry premiums since it has no
live fills to read); an expiry settlement charges entry cost only, since
nothing is actually traded to close a cash-settled expiry.

## Step 8: Final P&L

```python
pnl_pts = credit_pts - spread_value - cost_pts
pnl_rs  = pnl_pts * lot_size * NUM_LOTS
```

**Example (take-profit):** credit=28, spread_value=10 (bought back cheap),
cost=0.5 -> `pnl_pts = 28 - 10 - 0.5 = 17.5` -> `pnl_rs = 17.5 * 75 = Rs 1,312`.

**Counter-case (stop-loss):** spot gaps down through 24,450 same week;
price-stop fires at spread_value=180 -> `pnl_pts = 28 - 180 - 0.6 = -152.6` ->
`pnl_rs = -Rs 11,445` -- bounded by the hedge width (250 pts) no matter how
far the market runs, same as Strategy A's wing cap.

## One-line summary

> Every close, check if IV is rich (Q1) and the tape is quiet (Q2); if both
> pass, use last week's CPR to pick a direction and strikes (Q3), and sell
> that spread at tomorrow's open. Hold to expiry unless it hits its
> take-profit, stop-loss, or a price-based stop first -- checked once a day,
> never rolled, never closed on a fixed calendar day otherwise.
