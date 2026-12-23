import math
import os
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse

load_dotenv()

BAR_SECONDS = 5
SYMBOL = os.getenv("SYMBOL", "EURUSD")
HOST = os.getenv("BRIDGE_HOST", "127.0.0.1")
PORT = int(os.getenv("BRIDGE_PORT", "8765"))

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"

app = FastAPI()


class BarAggregator:
    """Buckets ticks into fixed-width OHLC bars, keyed by symbol."""

    def __init__(self, bar_seconds):
        self.bar_seconds = bar_seconds
        self.bars = {}

    def add_tick(self, symbol, ts, price):
        bucket = math.floor(ts / self.bar_seconds) * self.bar_seconds
        bar = self.bars.get(symbol)
        events = []

        if bar is None or bar["time"] != bucket:
            if bar is not None:
                events.append(dict(bar))
            bar = {"time": bucket, "open": price, "high": price, "low": price, "close": price}
            self.bars[symbol] = bar
        else:
            bar["high"] = max(bar["high"], price)
            bar["low"] = min(bar["low"], price)
            bar["close"] = price

        events.append(dict(bar))
        return events


class ConnectionManager:
    def __init__(self):
        self.active = []

    async def connect(self, ws: WebSocket):
        await ws.accept()
        self.active.append(ws)

    def disconnect(self, ws: WebSocket):
        if ws in self.active:
            self.active.remove(ws)

    async def broadcast(self, message: dict):
        dead = []
        for ws in self.active:
            try:
                await ws.send_json(message)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.disconnect(ws)


aggregator = BarAggregator(BAR_SECONDS)
manager = ConnectionManager()


@app.post("/tick")
async def post_tick(request: Request):
    payload = await request.json()
    symbol = payload.get("symbol", SYMBOL)
    ts = float(payload["time"])
    bid = float(payload["bid"])
    ask = float(payload.get("ask", bid))
    price = (bid + ask) / 2

    for bar in aggregator.add_tick(symbol, ts, price):
        await manager.broadcast({"type": "bar", "symbol": symbol, **bar})

    return {"ok": True}


@app.websocket("/ws")
async def ws_endpoint(websocket: WebSocket):
    await manager.connect(websocket)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        manager.disconnect(websocket)


@app.get("/config")
async def config():
    return {"symbol": SYMBOL, "bar_seconds": BAR_SECONDS}


@app.get("/", response_class=HTMLResponse)
async def index():
    return (FRONTEND_DIR / "index.html").read_text()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host=HOST, port=PORT)
