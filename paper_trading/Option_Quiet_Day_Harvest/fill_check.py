"""Post-send fill/status reconciliation against the execution system's own
order log CSVs, plus a Google Chat alert for anything that isn't cleanly
filled.

This is a monitoring layer only -- it never touches state_store phases and
never retries or unwinds anything. It answers one question: for each leg we
told order_router to send, does the execution system's *own* record of that
order (matched by config.LOGIC_NUMBER + client_id + symbol, see
order_router.py's wire ``tag``) show ``status == COMPLETE`` and
``pending_qty == 0``?

Call check_intents()/wait_then_alert() once per batch of sends (all entry
legs for all users, or all exit legs for all users) -- see
place_entry_all_users() / start_exit() in nifty_live_option_quiet_day_harvest.py.
The execution system flushes its own CSVs on its own ~30s interval
(config.FILL_CHECK_DELAY_SEC), so reading any sooner risks reading a fill
that simply hasn't been written yet and false-alarming.
"""

from __future__ import annotations

import csv
import os
import time
from typing import Optional

import config

try:  # alerting must never be a hard dependency of the strategy
    import requests
except Exception:  # pragma: no cover
    requests = None

OK_STATUS = "COMPLETE"


def _csv_path(trading_date: str) -> str:
    # "2026-09-02" -> "20260902", matching the <YYYYMMDD>/<YYYYMMDD>.*.csv
    # layout on the execution box.
    d = trading_date.replace("-", "")
    return os.path.join(config.EXECUTION_LOG_DIR, d, f"{d}.order_updates.csv")


def read_updates(trading_date: str) -> list[dict]:
    """All rows from today's order_updates.csv. Returns [] if the execution
    system hasn't created/flushed the file yet -- never raises."""
    path = _csv_path(trading_date)
    if not os.path.isfile(path):
        return []
    with open(path, newline="") as fh:
        return list(csv.DictReader(fh))


def _latest(rows: list[dict], *, client_id: str, symbol: str, after_ts: str = "") -> Optional[dict]:
    """The most recent row (by timestamp) for this (tag, client_id, symbol).
    tag is always config.LOGIC_NUMBER now (a fixed label, not per-leg), so a
    leg gets one row per broker callback *plus* one row per other order for
    the same client_id/symbol under this logic -- an earlier row can still
    show pending_qty > 0 even after the leg has since completed.

    `after_ts` (see latest_ts()) drops rows at or before that timestamp, so
    an earlier order's COMPLETE row for the same symbol (e.g. today's entry
    when checking today's exit) can't pass for the new order."""
    matches = [
        r for r in rows
        if r.get("tag") == config.LOGIC_NUMBER
        and r.get("client_id") == str(client_id)
        and r.get("symbol") == symbol
        and r.get("timestamp", "") > after_ts
    ]
    if not matches:
        return None
    return max(matches, key=lambda r: r.get("timestamp", ""))


def latest_ts(trading_date: str, client_id: str, symbol: str) -> str:
    """Timestamp of the newest existing row for (client_id, symbol), or "".
    Read just before sending a new order for that symbol and pass it back as
    the check's "after_ts"."""
    row = _latest(read_updates(trading_date), client_id=client_id, symbol=symbol)
    return row.get("timestamp", "") if row else ""


def leg_ok(row: Optional[dict]) -> bool:
    """True only if we found a row and it reads as cleanly filled. A missing
    row (execution system hasn't written it, or the tag/client_id/symbol
    didn't match anything) counts as NOT ok -- status unknown is exactly
    what should get flagged."""
    if row is None:
        return False
    status = (row.get("status") or "").strip()
    try:
        pending_qty = float(row.get("pending_qty") or 0)
    except ValueError:
        pending_qty = 0.0
    return status == OK_STATUS and pending_qty == 0


def check_intents(trading_date: str, checks: list[dict]) -> list[dict]:
    """checks: [{"intent_id", "client_id", "symbol", "user_id", "leg_role"}, ...]
    Returns the subset that failed leg_ok(), each with the matched row (or
    None) attached under "row" for the alert message."""
    rows = read_updates(trading_date)
    failed = []
    for c in checks:
        row = _latest(rows, client_id=c["client_id"], symbol=c["symbol"], after_ts=c.get("after_ts", ""))
        if not leg_ok(row):
            failed.append({**c, "row": row})
    return failed


def wait_then_alert(trading_date: str, checks: list[dict], *, delay: Optional[float] = None) -> None:
    """Block for config.FILL_CHECK_DELAY_SEC (or `delay`), then re-check every
    leg in `checks` against the execution system's own log and send one
    Google Chat message per user listing any legs that aren't cleanly
    status=COMPLETE / pending_qty=0. No-op if `checks` is empty (e.g. a
    paper-only run, where nothing was actually sent to the execution
    system)."""
    if not checks:
        return
    time.sleep(config.FILL_CHECK_DELAY_SEC if delay is None else delay)

    failed = check_intents(trading_date, checks)
    if not failed:
        print(f"[fill_check] {len(checks)} leg(s) confirmed {OK_STATUS}")
        return
    alert_failed(trading_date, failed)


def alert_failed(trading_date: str, failed: list[dict], *, note: str = "") -> None:
    """Send one Google Chat message per user listing every leg in `failed`
    (each needs "user_id", "leg_role", "symbol", "intent_id", "row" -- the
    shape check_intents() returns). `note` is appended to the header line,
    e.g. to say whether a reverse trade was also sent for these legs."""
    by_user: dict[str, list[dict]] = {}
    for f in failed:
        by_user.setdefault(f["user_id"], []).append(f)

    suffix = f" -- {note}" if note else ""
    for user_id, legs in by_user.items():
        lines = [
            f"⚠️ Quiet-Day Harvest: {len(legs)} leg(s) not confirmed filled "
            f"for *{user_id}* ({trading_date}){suffix}"
        ]
        for f in legs:
            row = f["row"]
            if row is None:
                lines.append(
                    f"  • {f['leg_role']} {f['symbol']} ({f['intent_id']}) -- "
                    "no matching order_updates.csv row found"
                )
            else:
                lines.append(
                    f"  • {f['leg_role']} {f['symbol']} ({f['intent_id']}) -- "
                    f"status={row.get('status')} pending_qty={row.get('pending_qty')} "
                    f"filled_qty={row.get('filled_qty')} msg={row.get('message')}"
                )
        text = "\n".join(lines)
        print(f"[fill_check] ALERT:\n{text}")
        send_gchat(text)


def poll_until_complete(
    trading_date: str,
    pending: dict,
    on_group_complete,
    *,
    frequency: Optional[float] = None,
    deadline: Optional[float] = None,
) -> dict:
    """Watch several groups of legs at once against the execution system's
    own order_updates.csv, polling every `frequency` seconds (default
    config.FREQUENCY_SECONDS) for up to `deadline` seconds total (default
    config.FILL_CHECK_DELAY_SEC).

    `pending`: {group_key: [check, ...]}, each check a dict with at least
    "client_id" and "symbol" (see check_intents()). As soon as *every* check
    in a group reads leg_ok() on the same poll, that group is removed and
    handed to `on_group_complete(group_key, checks_with_row)` immediately --
    callers use this to react per group (e.g. fire the next wave of orders
    for that one user) without waiting on the rest of the batch or on the
    full deadline.

    Returns whatever is left unresolved once the deadline elapses (or `{}` if
    everything resolved first) -- the groups that never confirmed COMPLETE,
    keyed the same way, values unchanged from what was passed in.
    """
    frequency = config.FREQUENCY_SECONDS if frequency is None else frequency
    deadline = config.FILL_CHECK_DELAY_SEC if deadline is None else deadline

    remaining = dict(pending)
    elapsed = 0.0
    while True:
        poll_once(trading_date, remaining, on_group_complete)
        if not remaining or elapsed >= deadline:
            break
        time.sleep(frequency)
        elapsed += frequency
    return remaining


def poll_once(trading_date: str, remaining: dict, on_group_complete) -> None:
    """One non-blocking pass of poll_until_complete(): read order_updates.csv
    once, hand every fully-confirmed group to `on_group_complete` and remove
    it from `remaining` (mutated in place). Callers that must not block
    (e.g. the strategy's timer loop) call this on each tick themselves and
    own the deadline."""
    if not remaining:
        return
    rows = read_updates(trading_date)
    for group_key in list(remaining):
        checks = remaining[group_key]
        resolved = [
            (c, _latest(rows, client_id=c["client_id"], symbol=c["symbol"], after_ts=c.get("after_ts", "")))
            for c in checks
        ]
        if all(leg_ok(row) for _, row in resolved):
            del remaining[group_key]
            on_group_complete(group_key, [{**c, "row": row} for c, row in resolved])


def send_gchat(text: str) -> None:
    """Post `text` to config.GCHAT_WEBHOOK_URL. Public -- also used by
    nifty_live_option_quiet_day_harvest.py for non-fill alerts (e.g. an empty roster),
    so this module doubles as the one shared Google Chat sender."""
    url = getattr(config, "GCHAT_WEBHOOK_URL", "") or ""
    if not url:
        print("[fill_check] GCHAT_WEBHOOK_URL not set -- alert logged above only")
        return
    if requests is None:
        print("[fill_check] WARN: `requests` package not installed -- cannot send Google Chat alert")
        return
    try:
        requests.post(url, json={"text": text}, timeout=10)
    except Exception as exc:  # noqa: BLE001 - alerting must never crash the strategy
        print(f"[fill_check] WARN: Google Chat send failed: {exc!r}")
