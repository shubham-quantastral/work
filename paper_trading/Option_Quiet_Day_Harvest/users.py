"""Local roster of real accounts to trade -- see config.USERS_FILE.

CSV columns (header required, order-independent, extra columns ignored):

    user_id,client_id,dte4_lots,dte4_hold,dte3_lots,dte3_hold,dte2_lots,dte2_hold,
    dte1_lots,dte1_hold,dte0_lots,trade_if_held_exit_failed,status

  user_id   friendly unique label used as the key in state/harvest_state.json
            and the orders ledger (keep it stable for a given account).
  client_id broker account id passed straight through to the execution system
            on every order for this user.
  dteN_lots number of F&O lots this user trades per condor leg when the gr_n
            gate passes on a DTE N day (multiplied by the contract lot size
            for rupee P&L). Whole number >= 0; 0 = don't trade this user on
            DTE N. Required for N = 0..4.
  dteN_hold how many of dteN_lots are NOT exited at SETTLE_TIME on the entry
            day but held (TP still checked) to SETTLE_TIME on the position's
            expiry day (DTE 0). 0 <= dteN_hold < dteN_lots (0 when dteN_lots
            is 0). Required for N = 1..4; there is no dte0_hold -- every lot
            of a DTE 0 entry exits the same day.
  trade_if_held_exit_failed
            "true" / "false". Only matters when this user's exit of its
            held lots failed (MANUAL_REVIEW) -- at SETTLE_TIME on their
            expiry day, or on a TP/SL hit after the
            previous trading day's SETTLE_TIME: true -> still take today's fresh
            entry; false -> skip this user for today. Optional column
            (blank / absent = false).
  status    "active"  -> traded on the next fresh entry.
            "inactive" -> not entered, but an already-open position for this
                          user is still managed/settled (never abandoned).

A malformed file is a hard error: we would rather stand aside than trade a
half-read roster.
"""

from __future__ import annotations

import csv
import os
from dataclasses import dataclass, field

import config

_VALID_STATUS = {"active", "inactive"}
# DTE variants a user can be configured for; DTE 0 has no hold column.
DTES = (0, 1, 2, 3, 4)
_LOTS_COLS = {dte: f"dte{dte}_lots" for dte in DTES}
_HOLD_COLS = {dte: f"dte{dte}_hold" for dte in DTES if dte > 0}
_REQUIRED_COLS = {"user_id", "client_id", "status", *_LOTS_COLS.values(), *_HOLD_COLS.values()}


@dataclass(frozen=True)
class User:
    user_id: str
    client_id: str
    status: str
    lots_by_dte: dict = field(default_factory=dict)  # {dte: lots}
    hold_by_dte: dict = field(default_factory=dict)  # {dte: held lots}, no DTE 0
    trade_if_held_exit_failed: bool = False

    @property
    def is_active(self) -> bool:
        return self.status == "active"

    def lots_for(self, dte: int) -> int:
        """Lots to sell on a DTE `dte` entry (0 = sit this DTE out)."""
        return int(self.lots_by_dte.get(int(dte), 0))

    def hold_for(self, dte: int) -> int:
        """Of lots_for(dte), how many are held to the expiry day's SETTLE_TIME."""
        return 0 if int(dte) == 0 else int(self.hold_by_dte.get(int(dte), 0))


def users_file_path() -> str:
    """config.USERS_FILE, resolved against this file's directory if relative."""
    path = os.path.expanduser(str(config.USERS_FILE))
    if not os.path.isabs(path):
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), path)
    return path


def _whole(path: str, lineno: int, user_id: str, col: str, raw: str) -> int:
    """A required whole-number >= 0 cell."""
    if raw == "":
        raise ValueError(f"{path}:{lineno}: blank {col} for {user_id!r}")
    try:
        value = int(raw)
    except ValueError:
        raise ValueError(
            f"{path}:{lineno}: {col} {raw!r} for {user_id!r} is not a whole number"
        ) from None
    if value < 0:
        raise ValueError(f"{path}:{lineno}: {col} must be >= 0 for {user_id!r}, got {value}")
    return value


def load_users(path: str | None = None) -> list[User]:
    """Parse and validate the roster CSV. Raises ValueError on any problem."""
    path = path or users_file_path()
    with open(path, newline="") as fh:
        reader = csv.DictReader(fh)
        if reader.fieldnames is None:
            raise ValueError(f"{path}: empty file / no header row")
        header = {c.strip().lower() for c in reader.fieldnames}
        missing = _REQUIRED_COLS - header
        if missing:
            raise ValueError(f"{path}: missing column(s) {sorted(missing)}")

        users: list[User] = []
        seen: set[str] = set()
        for lineno, row in enumerate(reader, start=2):
            row = {(k or "").strip().lower(): (v or "").strip() for k, v in row.items()}
            user_id = row["user_id"]
            client_id = row["client_id"]
            status = row["status"].lower()

            if not user_id:
                raise ValueError(f"{path}:{lineno}: blank user_id")
            if user_id in seen:
                raise ValueError(f"{path}:{lineno}: duplicate user_id {user_id!r}")
            seen.add(user_id)
            if not client_id:
                raise ValueError(f"{path}:{lineno}: blank client_id for {user_id!r}")
            if status not in _VALID_STATUS:
                raise ValueError(
                    f"{path}:{lineno}: status {status!r} for {user_id!r} "
                    f"not one of {sorted(_VALID_STATUS)}"
                )
            lots_by_dte: dict[int, int] = {}
            hold_by_dte: dict[int, int] = {}
            for dte in DTES:
                lots = _whole(path, lineno, user_id, _LOTS_COLS[dte], row[_LOTS_COLS[dte]])
                lots_by_dte[dte] = lots
                if dte == 0:
                    continue
                col = _HOLD_COLS[dte]
                hold = _whole(path, lineno, user_id, col, row[col])
                if lots == 0 and hold != 0:
                    raise ValueError(
                        f"{path}:{lineno}: {col} must be 0 when {_LOTS_COLS[dte]} is 0 "
                        f"for {user_id!r}, got {hold}"
                    )
                if lots > 0 and hold >= lots:
                    raise ValueError(
                        f"{path}:{lineno}: {col} must be < {_LOTS_COLS[dte]} ({lots}) for "
                        f"{user_id!r} -- at least one lot exits the same day, got {hold}"
                    )
                hold_by_dte[dte] = hold

            raw_trade = (row.get("trade_if_held_exit_failed", "") or "false").lower()
            if raw_trade not in ("true", "false"):
                raise ValueError(
                    f"{path}:{lineno}: trade_if_held_exit_failed {raw_trade!r} for {user_id!r} "
                    "must be true or false"
                )

            users.append(User(
                user_id=user_id, client_id=client_id, status=status,
                lots_by_dte=lots_by_dte, hold_by_dte=hold_by_dte,
                trade_if_held_exit_failed=raw_trade == "true",
            ))

    if not users:
        raise ValueError(f"{path}: no data rows")
    return users


def active_users(users: list[User]) -> list[User]:
    return [u for u in users if u.is_active]


def load_roster() -> list[User]:
    """load_users() if the file exists, else an empty roster. An empty
    roster is not a crash -- the caller (nifty_live_option_quiet_day_harvest._run())
    treats it exactly like "roster loaded but nobody active": alert on log
    + Google Chat, write no orders, stand aside for the day."""
    path = users_file_path()
    if not os.path.isfile(path):
        print(f"[users] {path} not found -- no roster to trade today")
        return []
    roster = load_users(path)
    print(
        f"[users] loaded {len(roster)} account(s) from {path} "
        f"({len(active_users(roster))} active)"
    )
    return roster
