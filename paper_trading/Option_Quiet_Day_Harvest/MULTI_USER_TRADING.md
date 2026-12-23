# Multi-user live trading

How the Quiet-Day Harvest strategy runs for a roster of real accounts, and
how it survives crashes / reboots.

## The short version

- **One process trades every account.** Quotes are shared, so the signal
  (opening range, gamma gate, chosen strikes, entry premiums) is computed
  **once**. Accounts differ only by `client_id` and lot count.
- Accounts come from a local CSV (`users.csv`). Only `status = active`
  accounts are entered; each trades its own lot count for the day's DTE
  (`dteN_lots`, of which `dteN_hold` are held to expiry day).
- All run state is on local disk under `state/` (also mirrored to S3):
  a lock, one JSON state file, an append-only order ledger, and a raw
  order-response log.
- On every start the process takes the lock, loads the state file, and
  **resumes** from where it left off instead of repeating work. Individual
  order sends are idempotent (keyed by `intent_id`, checked against the
  ledger).
- A send that can't be completed for one account flags **only that account**
  `MANUAL_REVIEW`; every other account continues. Nothing is auto-unwound.

## `users.csv`

Committed template: `users.sample.csv`. The real file is **gitignored**
(it holds live broker ids). Path is `config.USERS_FILE` (relative resolves
against the project directory).

```csv
user_id,client_id,dte4_lots,dte4_hold,dte3_lots,dte3_hold,dte2_lots,dte2_hold,dte1_lots,dte1_hold,dte0_lots,trade_if_held_exit_failed,status
alice,AB1234,8,4,6,3,4,2,3,1,4,false,active
bob,CD5678,2,1,2,1,2,1,1,0,0,false,active
carol,EF9012,8,4,6,3,4,2,3,1,4,false,inactive
```

| column | meaning |
|---|---|
| `user_id` | friendly unique label; the key in `harvest_state.json` and the ledger. **Keep it stable** for a given account. |
| `client_id` | broker account id, passed straight through to the execution system on every order. |
| `dteN_lots` (N = 0..4) | whole number of F&O lots this account trades per leg when the `gr_n` gate passes on a DTE N day (× contract lot size for rupee P&L). `0` = this account sits DTE N out (`skipped` row, reason `no_lots_for_dteN`). Required. |
| `dteN_hold` (N = 1..4) | how many of `dteN_lots` are **not** exited at `SETTLE_TIME` on the entry day but held to `SETTLE_TIME` on the position's expiry day (DTE 0), e.g. DTE 3, 6 lots, 3 held → 3 exit at 14:50 today, 3 at 14:50 on expiry day. `0 ≤ value < dteN_lots` (must be `0` when `dteN_lots` is 0). Required. No `dte0_hold`: a DTE 0 entry exits every lot the same day. |
| `trade_if_held_exit_failed` | `true` / `false`. Only matters when this account's exit of its held lots failed (`MANUAL_REVIEW`) -- at `SETTLE_TIME` on their expiry day, or on a TP/SL hit after the previous trading day's `SETTLE_TIME`: `true` → still take today's fresh entry; `false` → skip the account for today (`skipped` row, reason `held_exit_failed`, Google Chat alert). A failed day-1 `SETTLE_TIME` exit does not trigger it. Optional column; blank / absent = `false`. |
| `status` | `active` → entered on the next fresh entry. `inactive` → not entered, but any position it already holds is still managed and settled. |

A malformed file is a hard error — the strategy stands aside rather than
trade a half-read roster. If `users.csv` is **absent, or present with zero
active accounts**, the strategy alerts (log + Google Chat, via
`fill_check.send_gchat()`) and stands aside for the day — there is no
single-account fallback any more.

## Arming live orders

Two independent gates, both in `config.py`, both required for a real order to
leave the box:

```python
LIVE_TRADING_ENABLED      = True
LIVE_TRADING_CONFIRMATION  = "I_UNDERSTAND_THIS_SENDS_REAL_ORDERS"
```

Otherwise `order_router` logs every order to the ledger as a paper row
(`note=paper`) and sends nothing. The framework's own `LIVE_ORDERS_ENABLED`
stays `False` for good — its `send_order()` is only used here for the
existing per-account paper-trade CSV trail.

> **Test-account bring-up.** Put one row in `users.csv`
> (`test,99999,1,active`), arm both gates, and run against the live
> execution system. Every reply frame the execution system sends on the
> order websocket is written verbatim to `state/order_responses.log`,
> tagged with its `intent_id`. That log is what we use to learn the real
> reply format (broker order id / fill / rejection) and then parse it into
> the ledger in a follow-up change. Until then the ledger records intent +
> the LTP at send time; realised fills are not tracked programmatically.

## State files (`state/`, gitignored, mirrored to S3)

| file | what it is | synced to S3? |
|---|---|---|
| `harvest.lock` | `{pid, host, started_utc}`. Singleton guard: a second launch whose sibling pid is alive exits; a lock whose pid is dead is stolen (`STALE_LOCK_STOLEN`). Released in a `finally`. | no — host-local |
| `harvest_state.json` | the whole run — see below. Written atomically (temp file + `os.replace`). | yes |
| `orders_ledger.csv` | append-only, **one row per order send attempt**. The idempotency source of truth on restart. Never rewritten. | yes |
| `order_responses.log` | every raw frame received on the order websocket: `ts_utc \t intent_id \t <raw text>`. | yes |
| `harvest_state_YYYYMMDD.json` | yesterday's finished state, archived when the next new day's run starts. | yes |
| `harvest_held.json` | the previous trading day's run while it still holds overnight lots, moved out of `harvest_state.json` at the next day's start so it can be exited (TP / SL, or `SETTLE_TIME` on its expiry day) while each later day's own run proceeds. Same shape; left with `run_phase = SETTLED` once closed. | yes |

**S3 location:** `s3://<S3_BUCKET>/<S3_PATH_PREFIX>/<STATE_S3_SUBPATH>/` (default
`STATE_S3_SUBPATH = "state"`, in `config.py`).

**Crash / reboot with the disk intact:** the process just reads `state/` on
local disk and resumes — no S3 involved.

**Replaced or wiped box:** on startup `state_store.restore_from_s3()` runs
*before* the lock is taken. For each synced file that is **missing locally**
it pulls the copy from S3; a file already on local disk is left as-is (local
wins). So a fresh instance picks up an open position instead of starting a
fresh entry. Restore failures are logged and non-fatal.

### `harvest_state.json` shape

```jsonc
{
  "trading_date": "2026-08-31",
  "run_phase": "PENDING_ENTRY | ENTERED | PENDING_SETTLE | SETTLED | SKIPPED",
  "expiry": "2026-09-02", "dte": 2, "lot_size": 75,
  "signal": {                    // computed ONCE, shared by all accounts
    "decision": "trade | skip", "reason_skip": "",
    "spot_at_entry": ..., "opening_range": ..., "atm_straddle": ..., "gr_n": ...,
    "short_put_K": ..., "long_put_K": ..., "short_call_K": ..., "long_call_K": ...,
    "short_put_sym": ..., "...": "...",
    "p_sp": ..., "p_lp": ..., "p_sc": ..., "p_lc": ...,
    "credit_pts": ..., "entry_cost_pts": ...,
    // the same-day lots' wider wings (WING_OFFSET_SAMEDAY), same shorts:
    "long_put_sameday_K": ..., "long_call_sameday_K": ..., "long_put_sameday_sym": ..., "...": "...",
    "p_lp_sameday": ..., "p_lc_sameday": ..., "credit_sameday_pts": ..., "entry_cost_sameday_pts": ...,
    // filled at settlement:
    "spot_at_settle": ..., "settle_val_pts": ..., "cost_pts": ..., "pnl_pts": ...
  },
  "users": {
    "alice": {
      "client_id": "AB1234", "lots": 2, "lot_size_at_entry": 75,
      "lots_hold": 1,
      "open": {"sameday_put": 1, "sameday_call": 1, "hold_put": 1, "hold_call": 1},  // open lots per unit
      "exiting": {"sameday_call": {"phase": "EXIT", "lots": 1, "...": "..."}},       // in-flight exits per unit
      "phase": "PENDING_ENTRY | ENTERED | SKIPPED | SETTLED | MANUAL_REVIEW",
      "entry_orders": {"short_put": "PAPER|SENT|SEND_ERROR|ALREADY_SENT", "...": "..."},
      "exit_orders":  { "..." : "..." },
      "pnl_pts": 12.3, "pnl_rs": 1845.0, "last_error": ""
    }
  }
}
```

`lots` and `lot_size_at_entry` are **captured at entry**; a later `users.csv`
edit or a SEBI lot-size revision never reprices an open position.

## `run_phase` lifecycle

```
fresh run ─► PENDING_ENTRY ─► (signal = skip) ─► SKIPPED   ── done for the day
                           └► (signal = trade, orders placed)
                                  ─► PENDING_SETTLE   TP / SL every TP_CHECK_INTERVAL_SEC (all lots)
                                        ├─ TP / SL hit, or SETTLE_TIME with nothing held ─► SETTLED
                                        └─ SETTLE_TIME, DTE ≥ 1, some dteN_hold > 0
                                              ─► HELD   TP / SL on the held lots until END_TIME
next trading day:  HELD ─► moved to harvest_held.json ─► TP / SL from OPENING_START every day,
                          exit at SETTLE_TIME on its expiry day ─► SETTLED
                   (same process: today's own PENDING_ENTRY run goes ahead as above)
```

Per account, `open_lots` tracks what is still open, and `phase` goes
`ENTERED → HELD → SETTLED` (or straight to `SETTLED`). While an exit batch
is awaiting fills, the account is `PENDING_SETTLE` with the exit recorded in
`exiting`, so a crash mid-exit is resumed on relaunch. Exit fills are polled
without blocking, so a held-lot exit (TP / SL) never pauses the 09:15–09:45
opening-range capture. The 09:45 entry waits for any held-lot exit to finish
confirming, and on expiry day the held lots and that day's own position
exit at `SETTLE_TIME` one batch at a time.

On start:

| state on disk | action |
|---|---|
| none | fresh run: resolve expiry/DTE, build the option universe, seed `users` from the active roster |
| `run_phase` ∈ {SETTLED, SKIPPED}, `trading_date` = today | nothing to do, exit 0 |
| `run_phase` ∈ {SETTLED, SKIPPED}, older day | archive it, fall through to a fresh run |
| `run_phase` ∈ {ENTERED, PENDING_SETTLE, HELD}, older day | move it to `harvest_held.json` (exit held lots at `SETTLE_TIME` on its expiry day), then carry on as if no state were on disk. A legacy `ENTERED` multi-day position is exited the same way. |
| `run_phase` ∈ {ENTERED, PENDING_SETTLE, HELD}, `trading_date` = today | resume managing today's position (TP / SL / settle / held lots) |
| `harvest_held.json` with `run_phase = HELD` | managed in the same process as whichever of the rows above applies. If today has no run of its own (already done, no matching expiry, no active accounts), a manage-only process exits it. |
| `run_phase` = PENDING_ENTRY, `trading_date` = today | resume the fresh run: rebuild the universe, recompute the signal only if it wasn't already recorded, then (re)place per-account orders — idempotently |
| `run_phase` = PENDING_ENTRY, older day | archive it, fresh run |

The opening range (`opening_high` / `opening_low`) is checkpointed into
`signal` on every change during the 09:15–09:45 window, so a crash inside or
just after that window doesn't lose it.

## Idempotency

Every leg send has an `intent_id`:

```
{trading_date}:{user_id}:{ENTRY|EXIT|EXIT_PARTIAL|EXIT_HOLD}:{short_put|long_put|short_call|long_call}
```

`trading_date` is the position's **entry** date, also for the later-day
`EXIT_HOLD`. `EXIT` = full exit (TP / SL / settle), `EXIT_PARTIAL` = the
`SETTLE_TIME` exit of `dteN_lots - dteN_hold`, `EXIT_HOLD` = the held
lots. Fills are always looked up in *today's* execution-system log. Each
check carries the newest existing row timestamp for that symbol at send
time, so an earlier order's `COMPLETE` row (entry, or the partial exit)
can't confirm the new one.

Before sending, `order_router` scans `orders_ledger.csv` for that
`intent_id` with `send_status = SENT`. If found → `ALREADY_SENT`, skipped.
So re-running entry or settlement after a crash never double-sends a leg.
On top of that, the per-account `phase` in `harvest_state.json` short-circuits
whole accounts that are already `ENTERED` / `SETTLED`.

## Real-life scenarios

| scenario | what happens |
|---|---|
| Two cron fires / double launch | second process sees a live pid in `harvest.lock` and exits |
| Hard kill leaves a stale lock | next start sees the pid is dead, logs `STALE_LOCK_STOLEN`, takes the lock |
| Restart before entry time | `run_phase = PENDING_ENTRY`; the timer idles to `ENTRY_TIME`; opening range restored from the checkpoint |
| Restart after the signal, before any order | `signal` is persisted; the per-account loop runs |
| Restart mid-entry (some legs / accounts already sent) | ledger `intent_id` check skips what's `SENT`; the rest are sent |
| Restart after a full entry, before settle | `run_phase = ENTERED` / `PENDING_SETTLE` → entry skipped, go straight to manage / settle |
| Restart after settle | `run_phase = SETTLED` for today → exit 0, no action |
| Order send error / execution ws drop for one account | retried up to `ORDER_MAX_RETRIES`, then `SEND_ERROR` → that account → `MANUAL_REVIEW`; other accounts unaffected; at settle we do **not** auto-exit it (position state unknown), just write a `manual_review` result row |
| Execution system down at startup | every account's sends fail → all `MANUAL_REVIEW`, state persisted, process exits non-zero so systemd / alerting notices and relaunches |
| Missing option quote at entry | shared skip path — one `skipped` result row per active account |
| Missing leg quote at a TP / SL check | hold, retry at the next `TP_CHECK_INTERVAL_SEC` |
| Missing leg quote at an exit (settle / expiry-day held exit) | exit still sent; P&L priced at intrinsic value off the future |
| Account flipped to `inactive` while holding a position | still managed and settled (`SETTLING_INACTIVE` logged); never abandoned |
| Account made `active` after entry time on a later run | `LATE_ADD_SKIPPED` — not entered mid-cycle |
| `lots` / contract lot size changed after entry | entry and exit use the values captured in `harvest_state.json` at entry |
| Partial / unconfirmed fill | not detectable yet (the execution system gives no fill feedback we parse). The raw reply is in `order_responses.log` as the audit trail; the account stays `ENTERED`. |
| Crash during settlement writes | exit legs are `intent_id`-idempotent; the next run completes settlement and writes the result rows |

## Results CSV

`paper_trades/<date>_quiet_day_harvest_results.csv` and the common
`quiet_day_harvest_results_all.csv` carry **one row per account per exit**
(one per day for a skip), with `user_id, client_id, lots` prepended. On an
exit row, `lots` is the number of lots **that exit closed** (e.g. 3 on the
14:50 partial of a DTE 3 entry, 3 on the expiry day's 14:50 row), and `pnl_rs` is for those
lots. The row goes into the file of the day the exit happened. The shared
signal columns repeat on each row so every row is self-contained. `status`
is one of `skipped`, `closed_tp`, `closed_sl`, `closed_settle`,
`closed_settle_partial`, `closed_dte0`, `closed_tp_held`,
`closed_sl_held`, `manual_review`.

## Deploy

See `deploy/harvest.service` and `deploy/harvest.timer`:

- `harvest.timer` starts the service every weekday at 03:35 UTC (≈09:05 IST),
  `Persistent=true` to catch a missed start after downtime.
- `harvest.service` has `Restart=on-failure` (within-day crash recovery) and
  is also `enable`d so a reboot brings it back. A clean exit at `END_TIME`
  (code 0) does not restart; a start after `END_TIME` resolves nothing and
  exits cleanly.

## Files

| file | role |
|---|---|
| `users.py` | load + validate the roster |
| `state_store.py` | lock, atomic JSON state, order ledger, raw-response log, S3 mirror |
| `order_router.py` | one live send per (account, leg), raw-reply capture, ledger idempotency |
| `nifty_live_option_quiet_day_harvest.py` | one signal, per-account entry / settle loop, crash-resume in `main()` |
| `config.py` | `USERS_FILE`, `STATE_DIR`, `LIVE_TRADING_*`, `ORDER_*` |
