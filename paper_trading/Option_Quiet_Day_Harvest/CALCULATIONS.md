# How This Strategy Calculates Values and P&L

Simple, step-by-step walkthrough of every number the strategy computes,
with one worked example carried through from entry to settlement.

## The big picture

1. Watch the first 30 minutes (09:15-09:45) to measure how much the market
   already moved.
2. Compare that move to the option premium available (`gr`, the "gamma
   ratio"). A big early move relative to premium = too risky to sell
   options today = **stand aside**.
3. Otherwise, sell a 4-leg iron condor (collect premium, defined risk).
4. Hold until 15:20, then settle using a formula (no need to check option
   prices again).
5. P&L = premium collected - what the position is worth at settle - costs.

## Step 1: Opening range

```python
opening_range = opening_high - opening_low
```

Just the high minus the low of the future's price between 09:15 and 09:45.

**Example:** high = 24,540, low = 24,470 -> `opening_range = 70`

## Step 2: ATM straddle

At 09:45, round the spot to the nearest strike (`STRIKE_STEP = 50`) to get
the at-the-money (ATM) strike, then add that strike's call + put price:

```python
atm = round(spot / 50) * 50
atm_straddle = call_price_at_atm + put_price_at_atm
```

**Example:** spot = 24,500 -> atm = 24,500. Call = 110, Put = 105 ->
`atm_straddle = 215`

## Step 3: gr_n (the gamma signal) — the DTE-normalized gate

```python
dte_eff = max(dte, 0.3)
gr_n = (opening_range * dte_eff ** 0.5) / atm_straddle
```

The straddle scales with `sqrt(time)`, so comparing the raw opening range
straight against it under-fires at higher DTE (the same 0.55 raw cutoff
passes ~98% of days at 4-DTE — effectively no gate). Multiplying by
`sqrt(DTE_eff)` normalizes the ratio to a per-day expected move, so one
threshold means the same thing at 0, 1 and 4 DTE. `DTE_eff = max(DTE, 0.3)`
floors 0-DTE so it lands back on the originally validated raw gate there.

**Example** (0-DTE, so `dte_eff = 0.3`): `gr_n = 70 * sqrt(0.3) / 215 = 0.18`

- If `gr_n > 0.30` (`config.GR_THRESHOLD`) -> too much of the day's move
  already happened relative to a normal day's move -> **STAND ASIDE**, no
  trade today.
- Otherwise -> proceed to the entry validity checks, then sell the iron
  condor.

Our example (`0.18`) is below 0.30, so we sell.

## Step 4: Pick the 4 strikes

The short strikes are a small percentage offset from ATM, rounded to the
nearest strike step. The wings are a fixed number of index points
(`WING_OFFSET`) beyond each short strike, so every spread is exactly
`WING_OFFSET` wide:

```python
short_put_K  = round_strike(atm * (1 - SHORT_OFFSET))   # SHORT_OFFSET = 0.006
short_call_K = round_strike(atm * (1 + SHORT_OFFSET))
long_put_K   = short_put_K  - WING_OFFSET               # WING_OFFSET  = 200 points
long_call_K  = short_call_K + WING_OFFSET
```

That is the wing for the lots held overnight (`users.csv` `dteN_hold`). The
lots exited the same day (`dteN_lots - dteN_hold`, i.e. every lot on DTE 0)
buy wider wings off the same short strikes, `WING_OFFSET_SAMEDAY` (500)
points beyond:

```python
long_put_sameday_K  = short_put_K  - WING_OFFSET_SAMEDAY
long_call_sameday_K = short_call_K + WING_OFFSET_SAMEDAY
```

So each account holds two condors sharing the shorts -- "hold" and
"sameday" -- each with its own credit (`credit_pts` / `credit_sameday_pts`),
its own exit legs, and each of its two sides (put spread / call spread)
takes its own TP / SL -- see Exits below.

**Example** (atm = 24,500):
- short_put_K  = 24,350   (sell this put)
- long_put_K   = 24,150   (buy this put — the "wing", caps the downside)
- short_call_K = 24,650   (sell this call)
- long_call_K  = 24,850   (buy this call — the wing on the upside)
- long_put_sameday_K  = 23,850, long_call_sameday_K = 25,150 (the same-day
  lots' wings)

Before entering, validity checks can still skip the trade: all four strikes
must be listed (all six, with the same-day wings), both condors' net credit
must be positive, and each short leg's premium
must be >= `MIN_SHORT_PREMIUM` points.

## Step 5: Credit received

```python
credit = (short_put_price - long_put_price) + (short_call_price - long_call_price)
```

You collect money for the strikes you sell, and pay a little for the wings
you buy for protection. The difference is your credit.

**Example:** short put = 48, long put = 18, short call = 45, long call = 15
`credit = (48 - 18) + (45 - 15) = 30 + 30 = 60 points`

This is booked at entry (09:45) and doesn't change afterwards.

## Step 6: Settlement value (at 15:20)

At settle time, the code does **not** look at the options' own live prices
(they can be stale or zero right before expiry). Instead it computes what
each leg is worth mathematically, using only the final spot price `S`:

```python
w = short_call_K - short_put_K   # wing width

put_val  = clip(short_put_K - S, 0, w) - clip(long_put_K - S, 0, w)
call_val = clip(S - short_call_K, 0, w) - clip(S - long_call_K, 0, w)
V = put_val + call_val
```

`clip(x, 0, w)` just means "x, but never below 0 and never above w." This
mirrors how index options actually cash-settle: intrinsic value only, based
on the final settlement price.

**Example A — quiet day:** S = 24,580 (stays between the two short strikes,
24,350 and 24,650) -> both spreads finish worthless -> `V = 0`. This is the
best case: you keep the full credit.

**Example B — big move:** S = 24,900 (breaks above the call side)
```
call_val = clip(24900-24650, 0, 300) - clip(24900-24850, 0, 300)
         = 250 - 50 = 200
```
The position now owes 200 points — capped at `long_call_K - short_call_K`
= `WING_OFFSET` = 200 no matter how far past the wing the market runs, because the long
call/put you bought caps the loss. That cap is the entire point of buying
the wings.

## Step 7: Costs

Every leg has brokerage + STT + exchange fees + SEBI charges + GST (see
`costs.py`). Roughly ~0.4 points per leg, so ~1.5-5 points for all 4 legs of
the condor round-trip (entry + exit).

## Step 8: Final P&L

```python
pnl_pts = credit - V - cost_pts
pnl_rs  = pnl_pts * LOT_SIZE * NUM_LOTS
```

**Example A (quiet day):** `pnl_pts = 60 - 0 - 5 = 55 points`
`pnl_rs = 55 * 65 * 1 = Rs 3,575`

**Example B (big move):** `pnl_pts = 60 - 200 - 5 = -145 points`
`pnl_rs = -145 * 65 * 1 = -Rs 9,425` — a loss, but bounded by the wing
width no matter how far the market moves.

## One-line summary

> Collect credit for selling near-the-money options. At expiry, figure out
> what those options are actually worth using only the final price — not
> their own live quotes. P&L is whatever's left of the credit after
> subtracting that value and the trading costs.

## Exits: take-profit, stop-loss, settle, overnight hold

Every position is managed the same way whatever its DTE. DTE picks the
expiry, feeds the gate's `DTE_eff`, and picks each account's lot counts
(`users.csv` `dteN_lots` / `dteN_hold`, e.g. DTE 3: 6 lots, 3 held).

- Each condor's put spread and call spread is its own **unit** -- so an
  account has up to 4: `sameday_put`, `sameday_call`, `hold_put`,
  `hold_call`, each with its own credit (`short premium - wing premium`).
- Every `TP_CHECK_INTERVAL_SEC`, off live leg LTPs, separately for each
  unit, `buyback = short - wing`:
  - `buyback <= TP x unit credit` -> exit **all** of that unit's open lots
    (`closed_tp`); the other units keep running. `TP` is
    `TP_CAPTURE_FRACTION_SAMEDAY` (0.50) for the sameday units and
    `TP_CAPTURE_FRACTION_HOLD` (0.20) for the hold units.
  - only if `STOPLOSS_ENABLED`: `buyback >= (1 + STOPLOSS_PCT) x unit
    credit` -> exit that unit's open lots (`closed_sl`).
  - Several units hit at once: one exits now, the next on the following
    tick, so two exit batches never close the same short strike together.
- At `SETTLE_TIME`: the sameday units still open exit (`closed_settle`, or
  `closed_settle_partial` for accounts that still hold lots). On DTE 0 that
  is every lot. TP/SL keeps running on the hold units until `END_TIME`.
- Later trading days: the held lots keep TP/SL from `OPENING_START` and are
  exited (each hold unit still open) at `SETTLE_TIME` on their own expiry
  day (`closed_dte0`, or
  `closed_tp_held` / `closed_sl_held`). Each day's own gate check and entry
  run as usual in the same process, so held lots from several days stack;
  each condor is managed on its own, one exit batch at a time.
- NSE holidays (`config.NSE_HOLIDAYS`): the strategy does nothing at all,
  and they are skipped when counting DTE.

Each exit is priced at the live leg LTPs at the moment it's sent:
`pnl_pts = credit - buyback - entry_cost - exit_cost`. If a leg quote is
missing, the condor's intrinsic value off the future's LTP is used instead,
with no exit cost. Each exit writes one result row per account for exactly
the lots it closed, with `pnl_rs = pnl_pts x lot_size x those lots`.
