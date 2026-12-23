# Sample Strategy Framework

This folder contains a small credential-free framework for researchers to build
and test intraday strategies in paper-trading mode.

The strategy connects to the already-running execution system for live quotes:

- Quote WebSocket: `ws://localhost:8765/quotes`
- Optional order WebSocket: `ws://localhost:8765/`

Broker credentials, Kite login, and order routing stay inside the main
execution system. Do not put credentials in this folder.

## What You Can Do

- Subscribe to NSE/BSE stocks.
- Subscribe to options in a strike range.
- Subscribe to a future for a specific expiry.
- Run strategy logic on every tick with `on_tick()`.
- Run timer-based logic between `START_TIME` and `END_TIME`.
- Log paper trades to CSV with `send_order()`.
- Keep tick logging off by default, with a config flag to enable it.

## Safety Defaults

The sample is paper-first:

- `LIVE_ORDERS_ENABLED = False` by default.
- `send_order()` always writes a paper trade when `LOG_TRADES = True`.
- Live orders require both `LIVE_ORDERS_ENABLED = True` and an exact confirmation
  string in `LIVE_ORDERS_CONFIRMATION`.
- Researchers should leave live orders disabled.
- Every order uses a tag. If no tag is passed, `DEFAULT_ORDER_TAG` is used.
- Paper orders use `PAPER_CLIENT_ID = "999999999"` when no `client_id` is passed.
- Subscriptions are capped by `MAX_SYMBOLS` in `config_sample.py`.

## Required Setup

1. Make sure the main execution system is running.

   The sample assumes quotes are available at `localhost:8765`.

2. Configure the AWS profile used for reading the instruments parquet.

   Default profile:

   ```bash
   aws configure --profile shubham
   ```

   The code reads:

   ```python
   AWS_PROFILE_NAME = "shubham"
   INSTRUMENTS_S3_URI = "s3://your-s3-bucket/prod/india/common/instruments_kite_all_symbols_today.parquet"
   ```

3. Run from the repository root:

   ```bash
   python -m sample_strategy.run_sample
   ```

   Commodity futures momentum example:

   ```bash
   python -m sample_strategy.run_commodity_momentum
   ```

## Configuration

Edit `config_sample.py`:

```python
HOST = "localhost"
PORT = 8765

AWS_PROFILE_NAME = "shubham"
MAX_SYMBOLS = 2000

SYMBOLS = ["RELIANCE", "INFY", "TCS"]
DEFAULT_STOCK_EXCHANGE = "NSE"

START_TIME = "09:20:00"
END_TIME = "15:15:00"
FREQUENCY_SECONDS = 60

LOG_TRADES = True
LOG_TICKS = False
LOG_DIR = "./paper_trades"

LIVE_ORDERS_ENABLED = False
LIVE_ORDERS_CONFIRMATION = ""
CLIENT_ID = "999999999"
PAPER_CLIENT_ID = "999999999"
DEFAULT_ORDER_TAG = "sample_strategy"
```

## Write Your Own Strategy

Subclass `SampleStrategy` and override `on_tick()` and/or `on_timer()`.

```python
from sample_strategy import config_sample as cfg
from sample_strategy.strategy_framework import SampleStrategy
from sample_strategy.symbol_utils import get_stock_list


class MyStrategy(SampleStrategy):
    def on_tick(self, symbol, data):
        print(symbol, data.get("ltp"))

    def on_timer(self):
        ltp = self.get_ltp("RELIANCE")
        if ltp and ltp > 2500:
            self.send_order(
                "RELIANCE",
                qty=1,
                symbol_type="EQ",
                tag="reliance_threshold",
                client_id=cfg.PAPER_CLIENT_ID,
            )


strategy = MyStrategy(cfg)
strategy.subscribe(get_stock_list(["RELIANCE", "INFY"], exchange="NSE"))
strategy.run()
```

Positive quantity means BUY. Negative quantity means SELL.

```python
self.send_order("RELIANCE", qty=1, symbol_type="EQ", tag="buy_signal")
self.send_order("RELIANCE", qty=-1, symbol_type="EQ", tag="sell_signal")
self.send_order("RELIANCE", qty=1, symbol_type="EQ", tag="client_signal", client_id="999999999")
```

If `tag` is not passed, `DEFAULT_ORDER_TAG` is used.
If `client_id` is not passed, paper trades use `PAPER_CLIENT_ID`, which defaults
to `999999999`.

## Subscription Examples

Stocks:

```python
from sample_strategy.symbol_utils import get_stock_list

subscriptions = get_stock_list(["RELIANCE", "INFY"], exchange="NSE")
```

Options in a strike range:

```python
from sample_strategy.symbol_utils import get_options_chain

subscriptions = get_options_chain(
    underlying="NIFTY",
    expiry="2026-07-30",
    strike_from=25000,
    strike_to=25500,
    option_type=None,  # CE and PE
)
```

Specific future:

```python
from sample_strategy.symbol_utils import get_future

subscriptions = get_future("NIFTY", expiry="2026-07-30")
```

All futures for an underlying:

```python
from sample_strategy.symbol_utils import get_all_futures

subscriptions = get_all_futures("NIFTY")
```

Latest future for a commodity:

```python
from sample_strategy.symbol_utils import get_latest_future

subscriptions = get_latest_future("NATURALGAS", exchange="MCX")
```

## Commodity Momentum Example

`run_commodity_momentum.py` is a paper-trading example for MCX commodities.

It subscribes to the latest futures for:

- `NATURALGAS`
- `CRUDEOIL`
- `SILVER`

Every timer tick, it checks the 10-minute return for each future:

- If the 10-minute return is positive, target position is `+1` lot.
- If the 10-minute return is negative, target position is `-1` lot.
- If the signal flips, it sends only the delta quantity needed to square off the
  previous paper position and move to the new target.

Example: if the current paper position is `+1` and the target becomes `-1`, the
strategy sends `qty=-2`. That closes the long and opens one short in the paper
log.

Run it with:

```bash
python -m sample_strategy.run_commodity_momentum
```

## Paper Trade Logs

Paper trades are written to:

```text
./paper_trades/YYYYMMDD_paper_trades.csv
```

Columns:

```text
timestamp,client_id,symbol,symbol_type,direction,qty,ltp,tag
```

The log does not include broker credentials, tokens, or account secrets.

## Production Handoff

Researchers should keep this folder in paper mode. After testing, share the
strategy logic and paper-trade results with the production owner. The production
owner can review the tags, symbols, and risk controls before enabling live order
routing in a controlled environment.

