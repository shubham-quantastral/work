"""Multi-user live order routing for Quiet-Day Harvest.

The sample_strategy framework's own live path is fire-and-forget -- it sends
one text frame and only ``print()``s whatever comes back. For real multi-user
trading we need to (a) send one order per user with that user's ``client_id``,
(b) keep the raw reply, and (c) be idempotent across restarts. This module
owns all three. The framework's ``send_order()`` is still called elsewhere,
purely for its paper-trade CSV trail.

Wire protocol (unchanged from the framework): a single text frame
``f"{client_id},{qty},{symbol},{symbol_type},{tag}"`` over ``ws://HOST:PORT/``,
positive qty = BUY, negative = SELL. For options the execution system wants
qty in actual contract units, not lots, so qty magnitude = ``lots * lot_size``
(e.g. 2 lots of a 65 lot-size option -> qty 130). Exactly one reply frame is
read back. Its structure is not yet known -- it is logged verbatim to
``state/order_responses.log`` for later parsing.

The ``tag`` field we send is ``config.LOGIC_NUMBER`` (a fixed label
identifying this strategy's logic version) -- the execution system's own
order log CSVs (``<EXECUTION_LOG_DIR>/<date>/<date>.order_updates.csv`` etc.,
see ``fill_check.py``) echo it back in their ``tag`` column. Since the tag is
no longer unique per leg, ``fill_check.py`` matches rows on
(tag, client_id, symbol) and takes the most recent one by timestamp.
"""

from __future__ import annotations

import time
from typing import Optional

import config
import state_store

# Must match sample_strategy.strategy_framework.LIVE_ORDER_CONFIRMATION_TEXT.
LIVE_CONFIRMATION_TEXT = "I_UNDERSTAND_THIS_SENDS_REAL_ORDERS"


class OrderResult:
    PAPER = "PAPER"                # router not armed -> logged, nothing sent
    ALREADY_SENT = "ALREADY_SENT"  # a prior run/attempt already placed this leg
    SENT = "SENT"                  # frame delivered, a reply was read
    SEND_ERROR = "SEND_ERROR"      # all attempts failed -> caller flags user


class OrderRouter:
    def __init__(
        self,
        host: str,
        port: int,
        *,
        live_enabled: bool,
        confirmation: str,
        timeout: float = 10.0,
        retries: int = 2,
        expect_reply: bool = True,
    ):
        self.uri = f"ws://{host}:{port}/"
        self.live_enabled = bool(live_enabled)
        self.confirmation = str(confirmation)
        self.timeout = float(timeout)
        self.retries = int(retries)
        self.expect_reply = bool(expect_reply)
        self._ws = None

    # ------------------------------------------------------------------
    def is_armed(self) -> bool:
        """True only when a real order would actually leave the box."""
        return self.live_enabled and self.confirmation == LIVE_CONFIRMATION_TEXT

    def arming_banner(self) -> str:
        if self.is_armed():
            return f"[order_router] LIVE ORDERS ARMED -> {self.uri}"
        why = "LIVE_TRADING_ENABLED is False" if not self.live_enabled else "confirmation text mismatch"
        return f"[order_router] paper only ({why}); orders are logged, not sent"

    # ------------------------------------------------------------------
    def _connect(self) -> None:
        from websockets.sync.client import connect  # needs websockets >= 13

        self._ws = connect(self.uri, open_timeout=self.timeout)

    def _close(self) -> None:
        try:
            if self._ws is not None:
                self._ws.close()
        except Exception:
            pass
        self._ws = None

    def _send_recv(self, message: str) -> str:
        """Send one frame. If expect_reply, block for one reply frame and
        return it; otherwise return "" (fire-and-forget)."""
        if self._ws is None:
            self._connect()
        try:
            self._ws.send(message)
            return str(self._ws.recv(timeout=self.timeout)) if self.expect_reply else ""
        except Exception:
            # One in-place reconnect before bubbling up to the retry loop.
            self._close()
            self._connect()
            self._ws.send(message)
            return str(self._ws.recv(timeout=self.timeout)) if self.expect_reply else ""

    def close(self) -> None:
        self._close()

    # ------------------------------------------------------------------
    def place(
        self,
        *,
        trading_date: str,
        phase: str,               # state_store.ENTRY / state_store.EXIT
        user,                     # users.User
        leg_role: str,            # one of state_store.LEG_ROLES
        symbol: str,
        symbol_type: str,
        side: str,                # "BUY" / "SELL"
        lots: int,
        lot_size: int,
        ltp: Optional[float],
    ) -> str:
        """Place (or skip, or paper-log) one leg for one user. Returns an
        ``OrderResult.*`` string. Never raises -- a hard failure comes back
        as ``SEND_ERROR`` so the caller can isolate that user."""
        intent = state_store.intent_id(trading_date, user.user_id, phase, leg_role)

        if state_store.already_sent(intent):
            print(f"[order_router] ALREADY_SENT {intent} -- skipping (idempotent)")
            return OrderResult.ALREADY_SENT

        units = int(lots) * int(lot_size)
        qty = units if side == "BUY" else -units
        row = dict(
            trading_date=trading_date, phase=phase, user_id=user.user_id,
            client_id=user.client_id, intent_id=intent, symbol=symbol,
            symbol_type=symbol_type, side=side, lots=int(lots),
            lot_size=int(lot_size), qty=qty,
            target_ltp="" if ltp is None else ltp,
        )

        if not self.is_armed():
            state_store.append_ledger({**row, "send_status": state_store.SEND_SENT, "note": "paper"})
            print(
                f"[order_router] PAPER {side} {lots} lot(s) (qty={units}) {symbol} {symbol_type} "
                f"client_id={user.client_id} intent={intent}"
            )
            return OrderResult.PAPER

        # tag = config.LOGIC_NUMBER, not our intent_id -- see module docstring.
        message = f"{user.client_id},{qty},{symbol},{symbol_type},{config.LOGIC_NUMBER}"
        attempts = self.retries + 1
        last_exc: Optional[Exception] = None
        for attempt in range(1, attempts + 1):
            try:
                raw = self._send_recv(message)
                note = f"attempt={attempt}" if self.expect_reply else "no-reply-mode"
                if raw:
                    state_store.append_response(intent, raw)
                state_store.append_ledger({
                    **row, "send_status": state_store.SEND_SENT,
                    "raw_response": raw.replace("\n", " ")[:500], "note": note,
                })
                print(
                    f"[order_router] LIVE {side} {lots} lot(s) (qty={units}) {symbol} client_id={user.client_id}"
                    + (f" -> {raw!r}" if raw else " (sent, no reply expected)")
                )
                return OrderResult.SENT
            except Exception as exc:  # noqa: BLE001 - deliberately broad
                last_exc = exc
                print(f"[order_router] send error (attempt {attempt}/{attempts}) for {intent}: {exc!r}")
                self._close()
                if attempt < attempts:
                    time.sleep(min(attempt, 3))

        state_store.append_ledger({
            **row, "send_status": state_store.SEND_ERROR, "raw_response": "",
            "note": f"{type(last_exc).__name__}: {last_exc}",
        })
        print(f"[order_router] SEND_ERROR {intent} after {self.retries + 1} attempt(s): {last_exc!r}")
        return OrderResult.SEND_ERROR
