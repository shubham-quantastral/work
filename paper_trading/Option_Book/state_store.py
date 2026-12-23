"""Crash-safe persistence (local disk is the source of truth, S3 a mirror):

    book.lock          {pid, host, started_utc} -- singleton guard (not synced)
    book_state.json    open positions per sleeve, the ITM signal, today's plan
    orders_ledger.csv  append-only, one row per order send attempt; the
                       idempotency source of truth on restart
    order_responses.log raw replies from the execution system
"""
from __future__ import annotations

import csv
import json
import os
import socket
from datetime import datetime, timezone

import config

try:
    import s3_utils
except Exception:  # pragma: no cover
    s3_utils = None

# per-user phase inside a position
PENDING = "PENDING"            # entry action in flight
ENTERED = "ENTERED"
CLOSED = "CLOSED"
MANUAL_REVIEW = "MANUAL_REVIEW"

SEND_SENT = "SENT"
SEND_ERROR = "SEND_ERROR"

LOCK_FILE = "book.lock"
STATE_FILE = "book_state.json"
LEDGER_FILE = "orders_ledger.csv"
RESPONSES_FILE = "order_responses.log"
_SYNCED = (STATE_FILE, LEDGER_FILE, RESPONSES_FILE)

_LEDGER_FIELDS = [
    "ts_utc", "trading_date", "position_id", "action", "user_id", "client_id", "intent_id",
    "symbol", "symbol_type", "side", "lots", "lot_size", "qty", "ltp",
    "send_status", "raw_response", "note",
]


def _utcnow() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def state_dir() -> str:
    path = os.path.expanduser(str(config.STATE_DIR))
    if not os.path.isabs(path):
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), path)
    return path


def _p(name: str) -> str:
    return os.path.join(state_dir(), name)


def _sync(path: str) -> None:
    if s3_utils is None or not os.path.isfile(path) or not getattr(config, "S3_SYNC", True):
        return
    try:
        s3_utils.upload_file(path, f"{config.STATE_S3_SUBPATH}/{os.path.basename(path)}")
    except Exception as exc:  # pragma: no cover
        print(f"[state_store] WARN: S3 sync of {os.path.basename(path)} failed: {exc}")


def sync_all() -> None:
    for name in _SYNCED:
        _sync(_p(name))


def restore_from_s3() -> None:
    """Pull synced files missing locally (fresh / replaced box). Local wins."""
    if s3_utils is None or not getattr(config, "S3_SYNC", True):
        return
    os.makedirs(state_dir(), exist_ok=True)
    for name in _SYNCED:
        if os.path.exists(_p(name)):
            continue
        try:
            if s3_utils.download_file(f"{config.STATE_S3_SUBPATH}/{name}", _p(name)):
                print(f"[state_store] restored {name} from S3")
        except Exception as exc:  # pragma: no cover
            print(f"[state_store] WARN: S3 restore of {name} failed: {exc}")


# ------------------------------------------------------------------ lock
def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def acquire_lock() -> None:
    os.makedirs(state_dir(), exist_ok=True)
    path = _p(LOCK_FILE)
    if os.path.isfile(path):
        try:
            held = json.load(open(path))
        except Exception:
            held = {}
        pid = int(held.get("pid", -1))
        if pid == os.getpid():
            return
        if pid > 0 and _pid_alive(pid):
            raise RuntimeError(f"another option_book run holds {path} (pid={pid}). Exiting.")
        print(f"[state_store] STALE_LOCK_STOLEN: {path} (pid={pid} not running)")
    with open(path, "w") as fh:
        json.dump({"pid": os.getpid(), "host": socket.gethostname(), "started_utc": _utcnow()}, fh)


def release_lock() -> None:
    path = _p(LOCK_FILE)
    try:
        if os.path.isfile(path) and int(json.load(open(path)).get("pid", -1)) == os.getpid():
            os.remove(path)
    except Exception as exc:  # pragma: no cover
        print(f"[state_store] WARN: could not release lock: {exc}")


# ------------------------------------------------------------------ state
def new_state() -> dict:
    return {"positions": {"ITM": None, "ITMP": None, "BPS": None, "BCS": None, "STR": None},
            "itm_signal": None, "itmp_signal": None, "plan": None, "closed": []}


def load_state() -> dict:
    path = _p(STATE_FILE)
    if not os.path.isfile(path):
        return new_state()
    with open(path) as fh:
        state = json.load(fh)
    for k, v in new_state().items():  # keys added since the file was written (e.g. the ITM put sleeve)
        state.setdefault(k, v)
    for sl in new_state()["positions"]:
        state["positions"].setdefault(sl, None)
    return state


def save_state(state: dict, *, sync: bool = True) -> None:
    os.makedirs(state_dir(), exist_ok=True)
    path = _p(STATE_FILE)
    tmp = f"{path}.tmp.{os.getpid()}"
    with open(tmp, "w") as fh:
        json.dump(state, fh, indent=2, default=str)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)
    if sync:
        _sync(path)


# ------------------------------------------------------------------ ledger
def intent_id(position_id: str, user_id: str, action: str, role: str) -> str:
    return f"{position_id}:{user_id}:{action}:{role}"


def _read_ledger() -> list[dict]:
    path = _p(LEDGER_FILE)
    if not os.path.isfile(path):
        return []
    with open(path, newline="") as fh:
        return list(csv.DictReader(fh))


def already_sent(intent: str) -> bool:
    return any(r.get("intent_id") == intent and r.get("send_status") == SEND_SENT for r in _read_ledger())


def append_ledger(row: dict) -> None:
    os.makedirs(state_dir(), exist_ok=True)
    path = _p(LEDGER_FILE)
    is_new = not (os.path.isfile(path) and os.path.getsize(path) > 0)
    clean = {k: row.get(k, "") for k in _LEDGER_FIELDS}
    clean["ts_utc"] = clean["ts_utc"] or _utcnow()
    with open(path, "a", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=_LEDGER_FIELDS, extrasaction="ignore")
        if is_new:
            w.writeheader()
        w.writerow(clean)
    _sync(path)


def append_response(intent: str, raw: str) -> None:
    os.makedirs(state_dir(), exist_ok=True)
    path = _p(RESPONSES_FILE)
    with open(path, "a") as fh:
        fh.write(f"{_utcnow()}\t{intent}\t{raw}\n")
    _sync(path)
