"""Crash-safe persistence for the multi-user Quiet-Day Harvest run.

Everything lives under ``config.STATE_DIR`` and is also mirrored to S3 (best
effort -- local disk is the source of truth, S3 is a disaster-recovery copy):

    harvest.lock          JSON {pid, host, started_utc} -- singleton guard.
    harvest_state.json    the whole run: resolved expiry/DTE, the ONE shared
                          signal, and a per-user execution map. Written
                          atomically (temp file + os.replace).
    harvest_held.json     {"positions": [...]} -- every earlier day's run
                          still holding overnight lots (run_phase HELD),
                          moved here on the next trading day's start and
                          kept until exited (TP, or SETTLE_TIME on its
                          expiry day) alongside that day's own fresh
                          run. Each entry has the same shape as
                          harvest_state.json; it stays (run_phase SETTLED)
                          until its expiry has passed, then is archived.
    orders_ledger.csv     append-only, one row per order send attempt. The
                          idempotency source of truth on restart.
    order_responses.log   every raw frame the execution system sent back on
                          the order websocket, tagged with its intent_id.

The process is not a daemon -- cron / systemd relaunches it. On every start
``main()`` calls :func:`restore_from_s3` (pull any state file missing locally,
e.g. on a replaced box), then :func:`acquire_lock`, then :func:`load_state`,
and resumes from ``run_phase`` / the ledger rather than repeating work.

S3 mirror location: ``s3://<S3_BUCKET>/<S3_PATH_PREFIX>/<config.STATE_S3_SUBPATH>/``.
"""

from __future__ import annotations

import csv
import json
import os
import socket
from datetime import datetime, timezone
from typing import Optional

import config

try:  # S3 mirror is optional -- never let a sync failure break persistence.
    import s3_utils
except Exception:  # pragma: no cover - boto3/creds missing in some dev envs
    s3_utils = None

# --- run_phase (whole run) -------------------------------------------------
PENDING_ENTRY = "PENDING_ENTRY"
ENTERED = "ENTERED"          # legacy: pre-overnight-hold multi-day carry-forward
PENDING_SETTLE = "PENDING_SETTLE"  # entered today; managed (TP/SL/settle) until SETTLE_TIME
HELD = "HELD"                # SETTLE_TIME done; some accounts still hold overnight lots
SETTLED = "SETTLED"
SKIPPED = "SKIPPED"

# --- per-user phase ------------------------------------------------------
USER_PENDING_ENTRY = "PENDING_ENTRY"
USER_ENTERED = "ENTERED"
USER_SKIPPED = "SKIPPED"
USER_PENDING_SETTLE = "PENDING_SETTLE"  # an exit batch is in flight (see us["exiting"])
USER_HELD = "HELD"                     # sameday units closed; hold units ("open") held overnight
USER_SETTLED = "SETTLED"
USER_MANUAL_REVIEW = "MANUAL_REVIEW"

# --- order phases / leg roles -----------------------------------------------
ENTRY = "ENTRY"
EXIT = "EXIT"                  # a unit's full exit (TP / SL / SETTLE_TIME), entry day
EXIT_PARTIAL = "EXIT_PARTIAL"  # SETTLE_TIME exit of a sameday unit while hold lots remain
EXIT_HOLD = "EXIT_HOLD"        # exit of the held overnight lots
LEG_ROLES = ("short_put", "long_put", "short_call", "long_call")
# The sameday units (WING_OFFSET_SAMEDAY wings) use these with a
# "_sameday" suffix, so their orders never share an intent_id with the hold units'.

SEND_SENT = "SENT"
SEND_ERROR = "SEND_ERROR"

_LEDGER_FIELDS = [
    "ts_utc", "trading_date", "phase", "user_id", "client_id", "intent_id",
    "symbol", "symbol_type", "side", "lots", "lot_size", "qty", "target_ltp",
    "send_status", "raw_response", "note",
]


def _utcnow() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ------------------------------------------------------------------ paths
def state_dir() -> str:
    path = os.path.expanduser(str(config.STATE_DIR))
    if not os.path.isabs(path):
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), path)
    return path


def _p(name: str) -> str:
    return os.path.join(state_dir(), name)


LOCK_FILE = "harvest.lock"
STATE_FILE = "harvest_state.json"
LEDGER_FILE = "orders_ledger.csv"
RESPONSES_FILE = "order_responses.log"
HELD_FILE = "harvest_held.json"


# Files mirrored to / restored from S3. The lock is host-local -- never synced.
_SYNCED_FILES = (STATE_FILE, LEDGER_FILE, RESPONSES_FILE, HELD_FILE)


def _ensure_dir() -> None:
    os.makedirs(state_dir(), exist_ok=True)


def _s3_key(name: str) -> str:
    return f"{config.STATE_S3_SUBPATH}/{name}"


def _sync(path: str) -> None:
    """Best-effort push of one state artefact to S3."""
    if s3_utils is None or not os.path.isfile(path):
        return
    try:
        s3_utils.upload_file(path, _s3_key(os.path.basename(path)))
    except Exception as exc:  # pragma: no cover
        print(f"[state_store] WARN: S3 sync of {os.path.basename(path)} failed: {exc}")


def sync_all() -> None:
    for name in _SYNCED_FILES:
        _sync(_p(name))


def restore_from_s3() -> None:
    """Pull any synced state file that is missing locally back down from S3.
    Call this once at startup, before acquire_lock()/load_state(), so a
    replaced or wiped box resumes the open position instead of re-entering.
    A file already present on local disk is left untouched (local wins)."""
    if s3_utils is None:
        return
    _ensure_dir()
    for name in _SYNCED_FILES:
        local = _p(name)
        if os.path.exists(local):
            continue
        try:
            if s3_utils.download_file(_s3_key(name), local):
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
    """Refuse to start if another live process already owns today's run.
    A lock whose pid is dead is treated as stale and stolen."""
    _ensure_dir()
    path = _p(LOCK_FILE)
    if os.path.isfile(path):
        try:
            held = json.load(open(path))
        except Exception:
            held = {}
        pid = int(held.get("pid", -1))
        if pid == os.getpid():
            return  # re-entrant: this process already holds the lock
        if pid > 0 and _pid_alive(pid):
            raise RuntimeError(
                f"another quiet_day_harvest run holds {path} "
                f"(pid={pid}, host={held.get('host')}, since {held.get('started_utc')}). "
                "Exiting."
            )
        print(f"[state_store] STALE_LOCK_STOLEN: {path} (pid={pid} not running)")

    with open(path, "w") as fh:
        json.dump(
            {"pid": os.getpid(), "host": socket.gethostname(), "started_utc": _utcnow()},
            fh,
            indent=2,
        )


def release_lock() -> None:
    path = _p(LOCK_FILE)
    try:
        if os.path.isfile(path):
            held = json.load(open(path))
            if int(held.get("pid", -1)) == os.getpid():
                os.remove(path)
    except Exception as exc:  # pragma: no cover
        print(f"[state_store] WARN: could not release lock: {exc}")


# ------------------------------------------------------------------ state
def _load_json(name: str) -> Optional[dict]:
    path = _p(name)
    if not os.path.isfile(path):
        return None
    with open(path) as fh:
        return json.load(fh)


def _save_json(name: str, obj: dict, sync: bool) -> None:
    _ensure_dir()
    path = _p(name)
    tmp = f"{path}.tmp.{os.getpid()}"
    with open(tmp, "w") as fh:
        json.dump(obj, fh, indent=2, default=str)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)
    if sync:
        _sync(path)


def load_state() -> Optional[dict]:
    return _load_json(STATE_FILE)


def save_state(state: dict, *, sync: bool = True) -> None:
    """Atomically persist `state`. `sync=False` skips the S3 mirror -- use it
    for high-frequency in-window checkpoints (e.g. the opening range) where
    only crash-recovery on the same box matters."""
    _save_json(STATE_FILE, state, sync)


def load_held() -> list[dict]:
    """Every earlier day's run in harvest_held.json -- still holding
    overnight lots, or finished (run_phase SETTLED) but not yet archived."""
    obj = _load_json(HELD_FILE)
    if obj is None:
        return []
    if "positions" in obj:
        return obj["positions"]
    return [obj]  # pre-stacking file: a single position


def save_held(positions: list[dict], *, sync: bool = True) -> None:
    _save_json(HELD_FILE, {"positions": positions}, sync)


def archive_held_position(pos: dict) -> None:
    """Keep a copy of a held position (for audit) before it is dropped
    from harvest_held.json."""
    _save_json(f"harvest_held_{pos['trading_date'].replace('-', '')}.json", pos, True)


def clear_state() -> None:
    """Archive the finished run's state so a later same-day relaunch does not
    re-manage it, and the next fresh run starts clean."""
    path = _p(STATE_FILE)
    if os.path.isfile(path):
        archived = _p(f"harvest_state_{datetime.now():%Y%m%d}.json")
        os.replace(path, archived)
        _sync(archived)


def new_state(trading_date: str, expiry: str, dte: int, lot_size: int, roster) -> dict:
    return {
        "trading_date": trading_date,
        "run_phase": PENDING_ENTRY,
        "expiry": expiry,
        "dte": dte,
        "lot_size": lot_size,
        "signal": {},
        "users": {
            u.user_id: {
                "client_id": u.client_id,
                "lots": u.lots_for(dte),
                "lots_hold": u.hold_for(dte),
                "open": {},  # {unit: open lots}, set at entry
                "lot_size_at_entry": lot_size,
                "phase": USER_PENDING_ENTRY,
                "entry_orders": {},
                "exit_orders": {},
                "pnl_pts": None,
                "pnl_rs": None,
                "last_error": "",
            }
            for u in roster
        },
    }


# ------------------------------------------------------------------ ledger
def intent_id(trading_date: str, user_id: str, phase: str, leg_role: str) -> str:
    return f"{trading_date}:{user_id}:{phase}:{leg_role}"


def _read_ledger() -> list[dict]:
    path = _p(LEDGER_FILE)
    if not os.path.isfile(path):
        return []
    with open(path, newline="") as fh:
        return list(csv.DictReader(fh))


def already_sent(intent: str) -> bool:
    """True if a prior attempt for this intent_id reached the execution
    system (send_status == SENT). Used to make restarts idempotent."""
    return any(
        r.get("intent_id") == intent and r.get("send_status") == SEND_SENT
        for r in _read_ledger()
    )


def append_ledger(row: dict) -> None:
    _ensure_dir()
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
    """Record one raw order-websocket reply frame verbatim."""
    _ensure_dir()
    path = _p(RESPONSES_FILE)
    with open(path, "a") as fh:
        fh.write(f"{_utcnow()}\t{intent}\t{raw}\n")
    _sync(path)
