"""
Standalone CLI to manually send a single entry or exit order through the
sample_strategy framework (SampleStrategy.send_order()).

Prerequisite:
    The main execution system must already be running on HOST:PORT as
    configured in config.py (HOST/PORT overridden below, same as
    nifty_live_option_quiet_day_harvest.py does for other config_sample values).

Usage:
    python3 test.py entry --client-id 999999999 --symbol NIFTY24JUL25000CE --symbol-type CE --qty -75
    python3 test.py exit  --client-id 999999999 --symbol NIFTY24JUL25000CE --symbol-type CE --qty 75

Positive --qty means BUY, negative --qty means SELL (same convention as
SampleStrategy.send_order()).

WARNING: this script forces live order sending on (see the config_sample
overrides below) -- every entry/exit call here sends a REAL order to the
execution system, it does not paper-log only.

Every raw reply from the execution system is also appended to
state/order_responses.log (state_store.append_response) -- the same local
audit file order_router.py writes for production sends -- tagged with a
"MANUAL:..." intent id so it's easy to tell manual test sends apart from
the strategy's own.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from datetime import datetime, timezone

import websockets

import config
import state_store

if config.SAMPLE_STRATEGY_PATH:
    sys.path.insert(0, os.path.expanduser(config.SAMPLE_STRATEGY_PATH))

from sample_strategy import config_sample as cfg  # noqa: E402
from sample_strategy.strategy_framework import SampleStrategy  # noqa: E402

# config.py is the single source of truth for where the execution system
# lives; override config_sample's own HOST/PORT so this script always talks
# to the same box/port as the main strategy, even if they ever diverge.
cfg.HOST = config.HOST
cfg.PORT = config.PORT

# Force real order sending, scoped to this process only (config_sample.py on
# disk stays untouched so run_sample.py / run_commodity_momentum.py are
# unaffected). Matches strategy_framework.LIVE_ORDER_CONFIRMATION_TEXT.
cfg.LIVE_ORDERS_ENABLED = True
cfg.LIVE_ORDERS_CONFIRMATION = "I_UNDERSTAND_THIS_SENDS_REAL_ORDERS"


class ManualOrderStrategy(SampleStrategy):
    def __init__(self):
        super().__init__(cfg)

    async def _send_live_order(self, symbol, qty, symbol_type, tag, client_id):
        """
        Overrides SampleStrategy._send_live_order() to additionally capture
        the raw reply into state/order_responses.log -- the base version
        only print()s it, leaving no local record to check afterwards. Also
        sidesteps the base version's self._order_ws.closed check (removed
        in newer websockets releases): a fresh instance never reuses an old
        connection, so a plain None check is enough here.
        """
        message = f"{client_id},{qty},{symbol},{symbol_type},{tag}"
        intent = f"MANUAL:{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}:{tag}:{client_id}:{symbol}"
        raw = ""
        try:
            if self._order_ws is None:
                self._order_ws = await websockets.connect(self.order_uri)
            await self._order_ws.send(message)
            raw = await asyncio.wait_for(self._order_ws.recv(), timeout=10)
            print(f"[SampleStrategy] LIVE order response: {raw}")
        except Exception as exc:
            raw = f"ERROR: {exc!r}"
            print(f"[SampleStrategy] ERROR sending live order: {exc}")
            self._order_ws = None
        finally:
            state_store.append_response(intent, raw)
            print(f"[test.py] Logged raw response to state/order_responses.log (intent={intent})")


async def _send(action: str, symbol: str, qty: int, symbol_type: str, tag: str | None, client_id: str) -> None:
    strategy = ManualOrderStrategy()
    strategy._loop = asyncio.get_running_loop()

    # send_order() below always prints its own "PAPER ..." line no matter
    # what -- that's just the framework's fixed audit-log wording, it does
    # NOT mean the order stayed paper-only. Print an unambiguous banner of
    # our own so it's clear this is a real send.
    if strategy._live_orders_allowed():
        print(f"[test.py] LIVE MODE -- sending a REAL order to {strategy.order_uri}")
    else:
        print("[test.py] PAPER-ONLY MODE -- no live order will be sent")

    strategy.send_order(
        symbol,
        qty=qty,
        symbol_type=symbol_type,
        tag=tag or f"manual_{action}",
        client_id=client_id,
    )

    # send_order() schedules the live-order send (if enabled) as a background
    # task; wait for it here so the script doesn't exit before it completes.
    # _send_live_order()'s own websockets.connect() has no timeout (only its
    # recv() does), so bound the whole wait ourselves -- otherwise a slow/
    # unresponsive execution system hangs this script forever instead of
    # erroring out.
    pending = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
    if pending:
        try:
            await asyncio.wait_for(asyncio.gather(*pending, return_exceptions=True), timeout=20)
        except asyncio.TimeoutError:
            print(
                "[test.py] TIMED OUT waiting for the live order send/response "
                "(execution system unresponsive?). Check "
                "EXECUTION_LOG_DIR/<YYYYMMDD>/<YYYYMMDD>.order_updates.csv on "
                "that box to see if the order actually landed."
            )
            for t in pending:
                t.cancel()

    await _cleanup(strategy)


async def _cleanup(strategy: SampleStrategy) -> None:
    # Avoid strategy._close(): it checks self._order_ws.closed, an attribute
    # some websockets versions on EC2 have replaced with a .state enum.
    # .close() is idempotent, so calling it unconditionally is safe.
    if strategy._order_ws is not None:
        try:
            await strategy._order_ws.close()
        except Exception:
            pass
    for fh in (strategy._trade_file, strategy._tick_file):
        if fh:
            fh.flush()
            fh.close()


def _run_entry(args: argparse.Namespace) -> None:
    asyncio.run(_send("entry", args.symbol, args.qty, args.symbol_type, args.tag, args.client_id))


def _run_exit(args: argparse.Namespace) -> None:
    asyncio.run(_send("exit", args.symbol, args.qty, args.symbol_type, args.tag, args.client_id))


def _add_common_args(sub: argparse.ArgumentParser) -> None:
    sub.add_argument("--client-id", required=True, help="Broker client id to send the order under")
    sub.add_argument("--symbol", required=True, help="Trading symbol, e.g. NIFTY24JUL25000CE")
    sub.add_argument("--symbol-type", default="CE", help="CE / PE / FUT / EQ (default: CE)")
    sub.add_argument("--qty", type=int, required=True, help="Positive = BUY, negative = SELL")
    sub.add_argument("--tag", default=None, help="Order tag (default: manual_entry / manual_exit)")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Manually send a single entry/exit order via the sample strategy framework"
    )
    subparsers = parser.add_subparsers(dest="action", required=True)

    entry_parser = subparsers.add_parser("entry", help="Send an order to open a position")
    _add_common_args(entry_parser)
    entry_parser.set_defaults(func=_run_entry)

    exit_parser = subparsers.add_parser("exit", help="Send an order to close a position")
    _add_common_args(exit_parser)
    exit_parser.set_defaults(func=_run_exit)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
