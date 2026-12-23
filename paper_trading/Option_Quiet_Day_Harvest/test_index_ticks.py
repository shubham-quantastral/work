"""
Standalone diagnostic: the quotes server rejects symbol_type="INDEX" outright
(valid types are EQ/FUT/OPT/CE/PE -- see the Subscribe ACK "errors" list from
the first run of this script). This version instead resolves the current
NIFTY futures contract via symbol_utils.get_latest_future() and subscribes to
that with symbol_type="FUT", as a live spot proxy.

Must be run on the same machine as the main execution system (it connects to
ws://HOST:PORT/quotes from config.py, i.e. localhost:8765 by default).

Run:
    python test_index_ticks.py
Stop with Ctrl+C.
"""

import asyncio
import json
import os
import sys

import websockets

import config

if config.SAMPLE_STRATEGY_PATH:
    sys.path.insert(0, os.path.expanduser(config.SAMPLE_STRATEGY_PATH))

from sample_strategy.symbol_utils import get_latest_future  # noqa: E402


async def main() -> None:
    future_subs = get_latest_future(config.UNDERLYING, exchange=config.OPTION_EXCHANGE)
    print(f"[test] resolved future subscription: {future_subs}")

    uri = f"ws://{config.HOST}:{config.PORT}/quotes"
    symbols = [s for s, _ in future_subs]
    symbol_types = [t for _, t in future_subs]

    print(f"[test] connecting to {uri}")
    async with websockets.connect(uri, ping_interval=20, ping_timeout=10) as ws:
        await ws.send(
            json.dumps({"action": "subscribe", "symbols": symbols, "symbol_types": symbol_types})
        )
        ack = await asyncio.wait_for(ws.recv(), timeout=10)
        print(f"[test] Subscribe ACK: {ack}")

        print("[test] listening for ticks... (Ctrl+C to stop)\n")
        seen: set[tuple[str, str]] = set()
        async for raw in ws:
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                print(f"[test] non-JSON message: {raw}")
                continue

            if msg.get("type") != "quote_update":
                continue

            sym = str(msg.get("symbol", "")).strip().upper()
            styp = str(msg.get("symbol_type", "")).strip().upper()
            key = (sym, styp)
            first = key not in seen
            seen.add(key)

            tag = "  <-- FIRST TICK for this combo" if first else ""
            print(f"[test] {sym} ({styp}): {msg.get('data')}{tag}")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
