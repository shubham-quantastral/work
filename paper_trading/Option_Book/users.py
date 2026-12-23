"""Roster of accounts to trade -- config.USERS_FILE.

CSV columns (header required, order-independent):

    user_id,client_id,itm_lots,bps_lots,bcs_lots,str_lots,status[,itmp_lots]

  user_id    stable label, key in book_state.json and the orders ledger.
  client_id  broker account id sent with every order.
  itm_lots   lots for the ITM call sleeve (1 = exit at 2R or the 14th session,
             whichever first; >= 2 = PDF split: half exit at 2R, rest at the
             14th session). 0 = sleeve off for this account.
  itmp_lots  lots for the ITM put sleeve (same split rule as itm_lots).
             Optional column: missing or blank = 0 (sleeve off).
  bps_lots / bcs_lots / str_lots
             lots for bull put spread / bear call spread / short strangle.
             0 = sleeve off.
  status     active -> takes new entries. inactive -> no new entries, but open
             positions are still managed and closed.

A malformed file is a hard error: better to stand aside than trade a
half-read roster.
"""
from __future__ import annotations

import csv
import os
from dataclasses import dataclass

import config

SLEEVES = ("ITM", "ITMP", "BPS", "BCS", "STR")
_LOT_COLS = {s: f"{s.lower()}_lots" for s in SLEEVES}
_OPTIONAL_COLS = {"itmp_lots"}     # added later: an older roster without it keeps the sleeve off
_REQUIRED = {"user_id", "client_id", "status", *_LOT_COLS.values()} - _OPTIONAL_COLS


@dataclass(frozen=True)
class User:
    user_id: str
    client_id: str
    status: str
    lots: dict

    @property
    def is_active(self) -> bool:
        return self.status == "active"

    def lots_for(self, sleeve: str) -> int:
        return int(self.lots.get(sleeve, 0))


def users_file_path() -> str:
    path = os.path.expanduser(str(config.USERS_FILE))
    if not os.path.isabs(path):
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), path)
    return path


def load_users(path: str | None = None) -> list[User]:
    path = path or users_file_path()
    with open(path, newline="") as fh:
        reader = csv.DictReader(fh)
        if reader.fieldnames is None:
            raise ValueError(f"{path}: empty file / no header row")
        missing = _REQUIRED - {c.strip().lower() for c in reader.fieldnames}
        if missing:
            raise ValueError(f"{path}: missing column(s) {sorted(missing)}")
        out, seen = [], set()
        for lineno, row in enumerate(reader, start=2):
            row = {(k or "").strip().lower(): (v or "").strip() for k, v in row.items()}
            uid, cid, status = row["user_id"], row["client_id"], row["status"].lower()
            if not uid:
                raise ValueError(f"{path}:{lineno}: blank user_id")
            if uid in seen:
                raise ValueError(f"{path}:{lineno}: duplicate user_id {uid!r}")
            seen.add(uid)
            if not cid:
                raise ValueError(f"{path}:{lineno}: blank client_id for {uid!r}")
            if status not in ("active", "inactive"):
                raise ValueError(f"{path}:{lineno}: status {status!r} must be active/inactive")
            lots = {}
            for s, col in _LOT_COLS.items():
                if col in _OPTIONAL_COLS and not row.get(col):
                    lots[s] = 0
                    continue
                try:
                    v = int(row[col])
                except ValueError:
                    raise ValueError(f"{path}:{lineno}: {col} {row[col]!r} is not a whole number") from None
                if v < 0:
                    raise ValueError(f"{path}:{lineno}: {col} must be >= 0")
                lots[s] = v
            out.append(User(uid, cid, status, lots))
    return out


def load_roster() -> list[User]:
    path = users_file_path()
    if not os.path.isfile(path):
        print(f"[users] {path} not found -- no roster")
        return []
    roster = load_users(path)
    print(f"[users] {len(roster)} account(s), {sum(u.is_active for u in roster)} active")
    return roster
