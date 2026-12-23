"""Fill confirmation against the execution system's own order log
(<EXECUTION_LOG_DIR>/<YYYYMMDD>/<YYYYMMDD>.order_updates.csv, matched on
tag = LOGIC_NUMBER + client_id + symbol, newest row after the send), plus the
Google Chat sender. Same rules as Quiet-Day Harvest: COMPLETE and
pending_qty == 0 is a clean fill; anything else (or no row) is not."""
from __future__ import annotations

import csv
import os
import time
from typing import Optional

import config

try:
    import requests
except Exception:  # pragma: no cover
    requests = None

OK_STATUS = "COMPLETE"


def _csv_path(trading_date: str) -> str:
    d = trading_date.replace("-", "")
    return os.path.join(config.EXECUTION_LOG_DIR, d, f"{d}.order_updates.csv")


def read_updates(trading_date: str) -> list[dict]:
    path = _csv_path(trading_date)
    if not os.path.isfile(path):
        return []
    with open(path, newline="") as fh:
        return list(csv.DictReader(fh))


def _latest(rows, *, client_id, symbol, after_ts=""):
    m = [r for r in rows if r.get("tag") == config.LOGIC_NUMBER and r.get("client_id") == str(client_id)
         and r.get("symbol") == symbol and r.get("timestamp", "") > after_ts]
    return max(m, key=lambda r: r.get("timestamp", "")) if m else None


def latest_ts(trading_date: str, client_id: str, symbol: str) -> str:
    row = _latest(read_updates(trading_date), client_id=client_id, symbol=symbol)
    return row.get("timestamp", "") if row else ""


def leg_ok(row: Optional[dict]) -> bool:
    if row is None:
        return False
    try:
        pending = float(row.get("pending_qty") or 0)
    except ValueError:
        pending = 0.0
    return (row.get("status") or "").strip() == OK_STATUS and pending == 0


def poll_until_complete(trading_date: str, pending: dict, *, deadline: float | None = None) -> tuple[dict, dict]:
    """pending: {user_id: [check, ...]} (check: client_id, symbol, after_ts, ...).
    Polls until every check of a user is clean or the deadline passes.
    Returns (confirmed {uid: checks_with_row}, timed_out {uid: checks_with_row})."""
    deadline = config.FILL_CHECK_DELAY_SEC if deadline is None else deadline
    remaining, done = dict(pending), {}
    t0 = time.monotonic()
    while remaining:
        rows = read_updates(trading_date)
        for uid in list(remaining):
            res = [{**c, "row": _latest(rows, client_id=c["client_id"], symbol=c["symbol"],
                                        after_ts=c.get("after_ts", ""))} for c in remaining[uid]]
            if all(leg_ok(c["row"]) for c in res):
                done[uid] = res
                del remaining[uid]
        if not remaining or time.monotonic() - t0 >= deadline:
            break
        time.sleep(config.FILL_POLL_SEC)
    rows = read_updates(trading_date)
    timed_out = {uid: [{**c, "row": _latest(rows, client_id=c["client_id"], symbol=c["symbol"],
                                            after_ts=c.get("after_ts", ""))} for c in checks]
                 for uid, checks in remaining.items()}
    return done, timed_out


def describe(checks: list[dict]) -> str:
    lines = []
    for c in checks:
        row = c.get("row")
        if row is None:
            lines.append(f"  • {c['role']} {c['symbol']} -- no order_updates row found")
        elif not leg_ok(row):
            lines.append(f"  • {c['role']} {c['symbol']} -- status={row.get('status')} "
                         f"pending_qty={row.get('pending_qty')} filled_qty={row.get('filled_qty')} "
                         f"msg={row.get('message')}")
    return "\n".join(lines)


def send_gchat(text: str) -> None:
    print(f"[gchat] {text}")
    url = getattr(config, "GCHAT_WEBHOOK_URL", "") or ""
    if not url or requests is None:
        return
    try:
        requests.post(url, json={"text": text}, timeout=10)
    except Exception as exc:  # noqa: BLE001
        print(f"[fill_check] WARN: Google Chat send failed: {exc!r}")
