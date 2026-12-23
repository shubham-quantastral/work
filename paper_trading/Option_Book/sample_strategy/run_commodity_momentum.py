"""
Commodity futures paper strategy example.

Subscribes to the latest MCX futures for NATURALGAS, CRUDEOIL, and SILVER.
Every timer tick, it checks the 10-minute return:

- positive return: target +1 lot
- negative return: target -1 lot
- zero/no data: target 0

If the target changes, it sends the delta quantity. That squares off any
previous paper position before moving to the new target.

Run:
    python -m sample_strategy.run_commodity_momentum
"""

from __future__ import annotations

from collections import deque
from datetime import datetime, timedelta
from typing import Deque

from sample_strategy import config_sample as cfg
from sample_strategy.strategy_framework import SampleStrategy
from sample_strategy.symbol_utils import Subscription, get_latest_future


UNDERLYINGS = ["NATURALGAS", "CRUDEOIL", "SILVER"]
EXCHANGE = "MCX"
LOOKBACK_MINUTES = 10
LOT_SIZE = 1


class CommodityMomentumStrategy(SampleStrategy):
    def __init__(self):
        super().__init__(cfg)
        self.symbol_to_underlying: dict[str, str] = {}
        self.price_history: dict[str, Deque[tuple[datetime, float]]] = {}
        self.paper_position: dict[str, int] = {}

    def set_universe(self, subscriptions_by_underlying: dict[str, Subscription]) -> None:
        for underlying, (symbol, _symbol_type) in subscriptions_by_underlying.items():
            self.symbol_to_underlying[symbol] = underlying
            self.price_history[symbol] = deque()
            self.paper_position[symbol] = 0

        self.subscribe(list(subscriptions_by_underlying.values()))

    def on_tick(self, symbol: str, data: dict) -> None:
        ltp = data.get("ltp")
        if ltp is None:
            return

        now = datetime.now()
        history = self.price_history.setdefault(symbol, deque())
        history.append((now, float(ltp)))
        self._drop_old_prices(symbol, now)

    def on_timer(self) -> None:
        for symbol in self.symbol_to_underlying:
            signal = self._signal_from_10_min_return(symbol)
            if signal is None:
                print(f"[commodity] {symbol}: waiting for 10-minute price history")
                continue

            return_pct, target_position = signal
            current_position = self.paper_position.get(symbol, 0)
            delta_qty = target_position - current_position

            print(
                f"[commodity] {symbol}: 10m_return={return_pct:+.4f}% "
                f"current={current_position} target={target_position} delta={delta_qty}"
            )

            if delta_qty == 0:
                continue

            self.send_order(
                symbol=symbol,
                qty=delta_qty,
                symbol_type="FUT",
                tag="commodity_10m_momentum",
                client_id=cfg.PAPER_CLIENT_ID,
            )
            self.paper_position[symbol] = target_position

    def _drop_old_prices(self, symbol: str, now: datetime) -> None:
        cutoff = now - timedelta(minutes=LOOKBACK_MINUTES)
        history = self.price_history[symbol]
        # Keep one price at or before the cutoff so the return is measured over
        # at least LOOKBACK_MINUTES instead of only the most recent ticks.
        while len(history) > 2 and history[1][0] <= cutoff:
            history.popleft()

    def _signal_from_10_min_return(self, symbol: str) -> tuple[float, int] | None:
        history = self.price_history.get(symbol)
        if not history or len(history) < 2:
            return None

        now = datetime.now()
        self._drop_old_prices(symbol, now)
        first_time, first_price = history[0]
        _last_time, last_price = history[-1]
        if first_price <= 0:
            return None

        age = now - first_time
        if age < timedelta(minutes=LOOKBACK_MINUTES):
            return None

        return_pct = (last_price - first_price) / first_price * 100.0
        if return_pct > 0:
            return return_pct, LOT_SIZE
        if return_pct < 0:
            return return_pct, -LOT_SIZE
        return return_pct, 0


def build_latest_commodity_futures() -> dict[str, Subscription]:
    subscriptions: dict[str, Subscription] = {}
    for underlying in UNDERLYINGS:
        latest = get_latest_future(underlying, exchange=EXCHANGE)
        subscriptions[underlying] = latest[0]
        print(f"[commodity] {underlying} -> {latest[0][0]}")
    return subscriptions


def main() -> None:
    strategy = CommodityMomentumStrategy()
    strategy.set_universe(build_latest_commodity_futures())
    strategy.run()


if __name__ == "__main__":
    main()

