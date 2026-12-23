"""
Run a minimal sample strategy.

Prerequisite:
    The main execution system must already be running on localhost:8765.

Run:
    python -m sample_strategy.run_sample
"""

from __future__ import annotations

from sample_strategy import config_sample as cfg
from sample_strategy.strategy_framework import SampleStrategy
from sample_strategy.symbol_utils import get_stock_list


class MyStrategy(SampleStrategy):
    """
    Example researcher strategy.

    Replace on_tick() and on_timer() with your own intraday logic.
    """

    def __init__(self):
        super().__init__(cfg)
        self._sent_once: set[str] = set()

    def on_tick(self, symbol, data):
        ltp = data.get("ltp")
        if ltp is not None:
            print(f"[tick] {symbol} ltp={ltp}")

    def on_timer(self):
        """
        Runs every cfg.FREQUENCY_SECONDS between cfg.START_TIME and cfg.END_TIME.
        This example logs one paper BUY if RELIANCE moves above a sample level.
        """
        symbol = "RELIANCE"
        ltp = self.get_ltp(symbol)
        if ltp is None:
            print(f"[timer] Waiting for {symbol} quote...")
            return

        print(f"[timer] {symbol} ltp={ltp}")
        if ltp > 2500 and symbol not in self._sent_once:
            self.send_order(
                symbol,
                qty=1,
                symbol_type="EQ",
                tag="sample_threshold",
                client_id=cfg.PAPER_CLIENT_ID,
            )
            self._sent_once.add(symbol)


def build_subscriptions():
    """
    Choose one subscription style.

    Stock list:
        return get_stock_list(["RELIANCE", "INFY"], exchange="NSE")

    Options range:
        from sample_strategy.symbol_utils import get_options_chain

        return get_options_chain(
            underlying="NIFTY",
            expiry="2026-07-30",
            strike_from=25000,
            strike_to=25500,
            option_type=None,
        )

    Specific future:
        from sample_strategy.symbol_utils import get_future

        return get_future("NIFTY", expiry="2026-07-30")
    """
    return get_stock_list(cfg.SYMBOLS, exchange=cfg.DEFAULT_STOCK_EXCHANGE)


def main():
    strategy = MyStrategy()
    strategy.subscribe(build_subscriptions())
    strategy.run()


if __name__ == "__main__":
    main()

