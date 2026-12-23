"""One live send per (position, user, action, leg), idempotent on intent_id.
Same wire protocol as Quiet-Day Harvest: a text frame
``client_id,qty,symbol,symbol_type,tag`` on ws://HOST:PORT/, qty in contract
units (lots x lot size), positive = BUY, negative = SELL, tag = LOGIC_NUMBER."""
from __future__ import annotations

import time
from typing import Optional

import config
import state_store

LIVE_CONFIRMATION_TEXT = "I_UNDERSTAND_THIS_SENDS_REAL_ORDERS"


class OrderResult:
    PAPER = "PAPER"
    ALREADY_SENT = "ALREADY_SENT"
    SENT = "SENT"
    SEND_ERROR = "SEND_ERROR"


class OrderRouter:
    def __init__(self, host, port, *, live_enabled, confirmation, timeout=10.0, retries=1, expect_reply=False):
        self.uri = f"ws://{host}:{port}/"
        self.live_enabled = bool(live_enabled)
        self.confirmation = str(confirmation)
        self.timeout = float(timeout)
        self.retries = int(retries)
        self.expect_reply = bool(expect_reply)
        self._ws = None

    def is_armed(self) -> bool:
        return self.live_enabled and self.confirmation == LIVE_CONFIRMATION_TEXT

    def arming_banner(self) -> str:
        if self.is_armed():
            return f"[order_router] LIVE ORDERS ARMED -> {self.uri}"
        return "[order_router] paper only; orders are logged, not sent"

    def _connect(self):
        from websockets.sync.client import connect

        self._ws = connect(self.uri, open_timeout=self.timeout)

    def _close(self):
        try:
            if self._ws is not None:
                self._ws.close()
        except Exception:
            pass
        self._ws = None

    def _send_recv(self, message: str) -> str:
        if self._ws is None:
            self._connect()
        try:
            self._ws.send(message)
            return str(self._ws.recv(timeout=self.timeout)) if self.expect_reply else ""
        except Exception:
            self._close()
            self._connect()
            self._ws.send(message)
            return str(self._ws.recv(timeout=self.timeout)) if self.expect_reply else ""

    def close(self):
        self._close()

    def place(self, *, trading_date: str, position_id: str, action: str, user_id: str, client_id: str,
              role: str, symbol: str, symbol_type: str, side: str, lots: int, lot_size: int,
              ltp: Optional[float]) -> str:
        intent = state_store.intent_id(position_id, user_id, action, role)
        if state_store.already_sent(intent):
            print(f"[order_router] ALREADY_SENT {intent} -- skipping")
            return OrderResult.ALREADY_SENT
        units = int(lots) * int(lot_size)
        qty = units if side == "BUY" else -units
        row = dict(trading_date=trading_date, position_id=position_id, action=action, user_id=user_id,
                   client_id=client_id, intent_id=intent, symbol=symbol, symbol_type=symbol_type,
                   side=side, lots=int(lots), lot_size=int(lot_size), qty=qty,
                   ltp="" if ltp is None else ltp)
        if not self.is_armed():
            state_store.append_ledger({**row, "send_status": state_store.SEND_SENT, "note": "paper"})
            print(f"[order_router] PAPER {side} {lots} lot(s) (qty={units}) {symbol} client_id={client_id} intent={intent}")
            return OrderResult.PAPER

        message = f"{client_id},{qty},{symbol},{symbol_type},{config.LOGIC_NUMBER}"
        last_exc = None
        for attempt in range(1, self.retries + 2):
            try:
                raw = self._send_recv(message)
                if raw:
                    state_store.append_response(intent, raw)
                state_store.append_ledger({**row, "send_status": state_store.SEND_SENT,
                                           "raw_response": raw.replace("\n", " ")[:500],
                                           "note": f"attempt={attempt}"})
                print(f"[order_router] LIVE {side} {lots} lot(s) (qty={units}) {symbol} client_id={client_id}")
                return OrderResult.SENT
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                print(f"[order_router] send error (attempt {attempt}) for {intent}: {exc!r}")
                self._close()
                if attempt <= self.retries:
                    time.sleep(min(attempt, 3))
        state_store.append_ledger({**row, "send_status": state_store.SEND_ERROR,
                                   "note": f"{type(last_exc).__name__}: {last_exc}"})
        return OrderResult.SEND_ERROR
