"""
Small credential-free strategy framework for researchers.

The framework connects to the already-running execution system:
- ws://HOST:PORT/quotes for quote subscription and ticks
- ws://HOST:PORT/ for optional live order forwarding

By default, send_order() only writes a paper-trade row.
"""

from __future__ import annotations

import asyncio
import csv
import json
import os
import signal
from datetime import datetime, time
from types import ModuleType
from typing import Any, Optional

import websockets

from sample_strategy import config_sample as default_config
from sample_strategy.symbol_utils import Subscription


LIVE_ORDER_CONFIRMATION_TEXT = "I_UNDERSTAND_THIS_SENDS_REAL_ORDERS"


class SampleStrategy:
    """
    Base class for simple intraday research strategies.

    Override on_tick() and/or on_timer() in a subclass. Call subscribe() with a
    list of (tradingsymbol, symbol_type) tuples, then run().
    """

    def __init__(self, config: ModuleType = default_config):
        self.config = config
        self.host = getattr(config, "HOST", "localhost")
        self.port = int(getattr(config, "PORT", 8765))
        self.max_symbols = int(getattr(config, "MAX_SYMBOLS", 2000))
        self.live_orders_enabled = bool(getattr(config, "LIVE_ORDERS_ENABLED", False))
        self.live_orders_confirmation = str(getattr(config, "LIVE_ORDERS_CONFIRMATION", ""))
        self.client_id = str(getattr(config, "CLIENT_ID", "999999999"))
        self.paper_client_id = str(getattr(config, "PAPER_CLIENT_ID", "999999999"))
        self.default_order_tag = str(getattr(config, "DEFAULT_ORDER_TAG", "sample_strategy"))
        self.log_trades = bool(getattr(config, "LOG_TRADES", True))
        self.log_ticks = bool(getattr(config, "LOG_TICKS", False))
        self.log_dir = str(getattr(config, "LOG_DIR", "./paper_trades"))
        self.frequency_seconds = float(getattr(config, "FREQUENCY_SECONDS", 60))

        self.quotes_uri = f"ws://{self.host}:{self.port}/quotes"
        self.order_uri = f"ws://{self.host}:{self.port}/"

        self._subscriptions: list[Subscription] = []
        self._latest_quotes: dict[str, dict[str, Any]] = {}
        self._stop_event: Optional[asyncio.Event] = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._order_ws: Optional[Any] = None
        self._trade_writer: Optional[csv.writer] = None
        self._trade_file: Optional[Any] = None
        self._tick_writer: Optional[csv.writer] = None
        self._tick_file: Optional[Any] = None

    # ------------------------------------------------------------------
    # User-facing hooks
    # ------------------------------------------------------------------

    def on_tick(self, symbol: str, data: dict[str, Any]) -> None:
        """
        Called on every quote_update message.

        Override this in your strategy.
        """

    def on_timer(self) -> None:
        """
        Called every FREQUENCY_SECONDS between START_TIME and END_TIME.

        Override this in your strategy.
        """

    # ------------------------------------------------------------------
    # Subscription and quote access
    # ------------------------------------------------------------------

    def subscribe(self, symbols: list[Subscription]) -> None:
        """
        Register symbols to subscribe when run() starts.

        Args:
            symbols: list of (tradingsymbol, symbol_type) tuples.
        """
        if len(symbols) > self.max_symbols:
            raise ValueError(
                f"Cannot subscribe {len(symbols)} symbols. MAX_SYMBOLS={self.max_symbols}."
            )

        cleaned: list[Subscription] = []
        seen: set[Subscription] = set()
        for symbol, symbol_type in symbols:
            item = (str(symbol).strip().upper(), str(symbol_type).strip().upper())
            if not item[0] or not item[1]:
                raise ValueError(f"Invalid subscription item: {(symbol, symbol_type)}")
            if item not in seen:
                seen.add(item)
                cleaned.append(item)

        self._subscriptions = cleaned
        print(f"[SampleStrategy] Registered {len(cleaned)} subscriptions")

    def get_quote(self, symbol: str) -> Optional[dict[str, Any]]:
        """Return the latest quote data for a symbol, if available."""
        return self._latest_quotes.get(symbol.strip().upper())

    def get_ltp(self, symbol: str) -> Optional[float]:
        """Return the latest LTP for a symbol, if available."""
        quote = self.get_quote(symbol)
        if not quote:
            return None
        ltp = quote.get("ltp")
        return float(ltp) if ltp is not None else None

    # ------------------------------------------------------------------
    # Orders
    # ------------------------------------------------------------------

    def send_order(
        self,
        symbol: str,
        qty: int,
        symbol_type: str = "EQ",
        tag: Optional[str] = None,
        client_id: Optional[str] = None,
    ) -> None:
        """
        Log a paper trade and optionally forward a live order.

        Positive qty means BUY. Negative qty means SELL. With the default
        config this never sends a live order.
        """
        qty = int(qty)
        if qty == 0:
            print(f"[SampleStrategy] Skipping order for {symbol}: qty is 0")
            return

        symbol = symbol.strip().upper()
        symbol_type = symbol_type.strip().upper()
        order_tag = tag or self.default_order_tag
        order_client_id = str(client_id or self.paper_client_id)
        direction = "BUY" if qty > 0 else "SELL"
        ltp = self.get_ltp(symbol)

        if self.log_trades:
            self._log_paper_trade(
                symbol,
                symbol_type,
                direction,
                qty,
                ltp,
                order_tag,
                order_client_id,
            )

        print(
            f"[SampleStrategy] PAPER {direction} {abs(qty)} {symbol} "
            f"{symbol_type} client_id={order_client_id} "
            f"ltp={ltp if ltp is not None else ''} tag={order_tag}"
        )

        if not self._live_orders_allowed():
            return

        if self._loop is None:
            raise RuntimeError("Live orders can only be sent while the strategy is running.")

        live_client_id = str(client_id or self.client_id)
        self._loop.create_task(
            self._send_live_order(symbol, qty, symbol_type, order_tag, live_client_id)
        )

    def _live_orders_allowed(self) -> bool:
        """
        Keep production order routing available but hard to enable by accident.
        """
        if not self.live_orders_enabled:
            return False

        if self.live_orders_confirmation != LIVE_ORDER_CONFIRMATION_TEXT:
            print(
                "[SampleStrategy] LIVE_ORDERS_ENABLED=True but confirmation text is missing. "
                "Order was paper-logged only."
            )
            return False

        return True

    async def _send_live_order(
        self,
        symbol: str,
        qty: int,
        symbol_type: str,
        tag: str,
        client_id: str,
    ) -> None:
        message = f"{client_id},{qty},{symbol},{symbol_type},{tag}"
        try:
            if self._order_ws is None or self._order_ws.closed:
                self._order_ws = await websockets.connect(self.order_uri)
            await self._order_ws.send(message)
            response = await asyncio.wait_for(self._order_ws.recv(), timeout=10)
            print(f"[SampleStrategy] LIVE order response: {response}")
        except Exception as exc:
            print(f"[SampleStrategy] ERROR sending live order: {exc}")
            self._order_ws = None

    # ------------------------------------------------------------------
    # Logging
    # ------------------------------------------------------------------

    def _ensure_log_dir(self) -> None:
        os.makedirs(self.log_dir, exist_ok=True)

    def _trade_log_path(self) -> str:
        return os.path.join(self.log_dir, f"{datetime.now():%Y%m%d}_paper_trades.csv")

    def _tick_log_path(self) -> str:
        return os.path.join(self.log_dir, f"{datetime.now():%Y%m%d}_ticks.csv")

    def _ensure_trade_writer(self) -> csv.writer:
        if self._trade_writer is None:
            self._ensure_log_dir()
            path = self._trade_log_path()
            is_new = not (os.path.isfile(path) and os.path.getsize(path) > 0)
            self._trade_file = open(path, "a", newline="", buffering=1)
            self._trade_writer = csv.writer(self._trade_file)
            if is_new:
                self._trade_writer.writerow(
                    [
                        "timestamp",
                        "client_id",
                        "symbol",
                        "symbol_type",
                        "direction",
                        "qty",
                        "ltp",
                        "tag",
                    ]
                )
        return self._trade_writer

    def _ensure_tick_writer(self) -> csv.writer:
        if self._tick_writer is None:
            self._ensure_log_dir()
            path = self._tick_log_path()
            is_new = not (os.path.isfile(path) and os.path.getsize(path) > 0)
            self._tick_file = open(path, "a", newline="", buffering=1)
            self._tick_writer = csv.writer(self._tick_file)
            if is_new:
                self._tick_writer.writerow(
                    ["timestamp", "symbol", "symbol_type", "ltp", "bid", "ask", "volume_traded"]
                )
        return self._tick_writer

    def _log_paper_trade(
        self,
        symbol: str,
        symbol_type: str,
        direction: str,
        qty: int,
        ltp: Optional[float],
        tag: str,
        client_id: str,
    ) -> None:
        writer = self._ensure_trade_writer()
        writer.writerow(
            [
                datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                client_id,
                symbol,
                symbol_type,
                direction,
                abs(qty),
                "" if ltp is None else ltp,
                tag,
            ]
        )

    def _log_tick(self, symbol: str, symbol_type: str, data: dict[str, Any]) -> None:
        writer = self._ensure_tick_writer()
        writer.writerow(
            [
                datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                symbol,
                symbol_type,
                data.get("ltp", ""),
                data.get("bid", ""),
                data.get("ask", ""),
                data.get("volume_traded", ""),
            ]
        )

    # ------------------------------------------------------------------
    # Runtime
    # ------------------------------------------------------------------

    def run(self) -> None:
        """Run until END_TIME, Ctrl+C, or stop() is called."""
        asyncio.run(self.run_async())

    async def run_async(self) -> None:
        if not self._subscriptions:
            raise RuntimeError("No subscriptions registered. Call subscribe() before run().")

        self._loop = asyncio.get_running_loop()
        self._stop_event = asyncio.Event()

        self._install_signal_handlers()
        quotes_task = asyncio.create_task(self._quotes_listener())
        timer_task = asyncio.create_task(self._timer_loop())

        try:
            await self._stop_event.wait()
        finally:
            quotes_task.cancel()
            timer_task.cancel()
            await asyncio.gather(quotes_task, timer_task, return_exceptions=True)
            await self._close()
            print("[SampleStrategy] Stopped")

    def stop(self) -> None:
        """Request a graceful stop."""
        if self._stop_event:
            self._stop_event.set()

    async def _quotes_listener(self) -> None:
        symbols = [symbol for symbol, _ in self._subscriptions]
        symbol_types = [symbol_type for _, symbol_type in self._subscriptions]

        while self._stop_event and not self._stop_event.is_set():
            try:
                async with websockets.connect(self.quotes_uri, ping_interval=20, ping_timeout=10) as ws:
                    await ws.send(
                        json.dumps(
                            {
                                "action": "subscribe",
                                "symbols": symbols,
                                "symbol_types": symbol_types,
                            }
                        )
                    )
                    ack = await asyncio.wait_for(ws.recv(), timeout=10)
                    print(f"[SampleStrategy] Subscribe ACK: {ack}")

                    async for raw in ws:
                        if self._stop_event and self._stop_event.is_set():
                            break
                        self._handle_quote_message(raw)
            except asyncio.CancelledError:
                break
            except Exception as exc:
                if self._stop_event and self._stop_event.is_set():
                    break
                print(f"[SampleStrategy] Quotes WS error: {exc}; reconnecting in 5s...")
                await asyncio.sleep(5)

    def _handle_quote_message(self, raw: str) -> None:
        try:
            message = json.loads(raw)
        except json.JSONDecodeError:
            return

        if message.get("type") != "quote_update":
            return

        symbol = str(message.get("symbol", "")).strip().upper()
        symbol_type = str(message.get("symbol_type", "")).strip().upper()
        data = message.get("data") or {}
        if not symbol or not isinstance(data, dict):
            return

        self._latest_quotes[symbol] = data
        if self.log_ticks:
            self._log_tick(symbol, symbol_type, data)
        try:
            self.on_tick(symbol, data)
        except Exception as exc:
            print(f"[SampleStrategy] ERROR in on_tick({symbol}): {exc}")

    async def _timer_loop(self) -> None:
        start_at = self._time_from_config("START_TIME")
        end_at = self._time_from_config("END_TIME")

        while self._stop_event and not self._stop_event.is_set():
            now = datetime.now()
            if now.time() < start_at:
                next_start = datetime.combine(now.date(), start_at)
                await self._sleep_until(next_start)
                continue

            if now.time() > end_at:
                print("[SampleStrategy] END_TIME reached")
                self.stop()
                return

            try:
                self.on_timer()
            except Exception as exc:
                print(f"[SampleStrategy] ERROR in on_timer(): {exc}")

            await self._sleep_seconds(self.frequency_seconds)

    def _time_from_config(self, key: str) -> time:
        raw = str(getattr(self.config, key))
        return datetime.strptime(raw, "%H:%M:%S").time()

    async def _sleep_until(self, when: datetime) -> None:
        seconds = max(0.0, (when - datetime.now()).total_seconds())
        await self._sleep_seconds(seconds)

    async def _sleep_seconds(self, seconds: float) -> None:
        if not self._stop_event:
            return
        try:
            await asyncio.wait_for(self._stop_event.wait(), timeout=max(0.0, seconds))
        except asyncio.TimeoutError:
            pass

    def _install_signal_handlers(self) -> None:
        if self._loop is None:
            return

        def _request_stop() -> None:
            print("\n[SampleStrategy] Shutdown signal received...")
            self.stop()

        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                self._loop.add_signal_handler(sig, _request_stop)
            except NotImplementedError:
                signal.signal(sig, lambda _sig, _frame: _request_stop())

    async def _close(self) -> None:
        if self._order_ws and not self._order_ws.closed:
            await self._order_ws.close()
        for fh in (self._trade_file, self._tick_file):
            if fh:
                fh.flush()
                fh.close()

