# How Tick Data Flows in This Strategy

Simple explanation of how live prices get from the quotes server into the
strategy code, using this project's own symbols as examples.

## The one rule that matters

**You must subscribe to a symbol *before* `run()` starts. There is no way to
add more symbols once it's running.** If you didn't subscribe to it at the
start, you will never get a tick for it, no matter how long you wait.

## The 4-step flow

### 1. Register what you want (`subscribe()`)

This just saves a list in memory. It does **not** talk to the server yet.

```python
strategy.subscribe([
    ("NIFTY26JULFUT", "FUT"),          # the future, used as live spot proxy
    ("NIFTY25071424500CE", "CE"),      # one call option strike
    ("NIFTY25071424500PE", "PE"),      # one put option strike
])
```

Valid `symbol_type` values on this quotes server: `EQ`, `FUT`, `OPT`, `CE`,
`PE`. There is **no** `"INDEX"` type — that's why the strategy tracks the
NIFTY future's price instead of subscribing to the raw index.

Symbols are always the **tradingsymbol string** (e.g. `"NIFTY26JULFUT"`),
never the Kite `instrument_token` number (e.g. `256265`). The server rejects
raw tokens outright.

### 2. `run()` sends the real subscribe request

Only when you call `strategy.run()` does the code actually open the
websocket and tell the server "send me ticks for these symbols":

```json
{"action": "subscribe", "symbols": ["NIFTY26JULFUT", "NIFTY25071424500CE", "NIFTY25071424500PE"],
 "symbol_types": ["FUT", "CE", "PE"]}
```

The server replies with an ACK confirming what it accepted:

```json
{"status": "success", "message": "Subscribed to 3 symbol(s)", "data": {"subscribed": [...], "errors": []}}
```

### 3. Ticks arrive and get cached

From then on, every time a price changes, the server pushes a message like:

```json
{"type": "quote_update", "symbol": "NIFTY26JULFUT", "symbol_type": "FUT",
 "data": {"ltp": 24019.9, "bid": 24015.5, "ask": 24017.0, ...}}
```

The framework stores the latest one for each symbol in memory
(`self._latest_quotes["NIFTY26JULFUT"] = {...}`) and calls your `on_tick()`.

### 4. Read the latest price whenever you need it

```python
ltp = self.get_ltp("NIFTY26JULFUT")   # -> 24019.9 (or None if no tick yet)
```

This doesn't make a network call — it just reads whatever the most recent
tick delivered.

## Worked example from this strategy

```
Startup (before market open):
  subscribe([
    ("NIFTY26JULFUT", "FUT"),                       <- spot proxy
    ("NIFTY25071424000CE", "CE"), ("NIFTY25071424000PE", "PE"),
    ("NIFTY25071424050CE", "CE"), ("NIFTY25071424050PE", "PE"),
    ... every strike within +-5% of an estimated spot ...
  ])
  run()   # subscribe message sent, ticks start flowing for ALL of the above

09:15-09:45 (opening range):
  on_tick("NIFTY26JULFUT", {"ltp": 24540}) -> opening_high updated
  on_tick("NIFTY26JULFUT", {"ltp": 24470}) -> opening_low updated
  (ticks for option strikes also arrive, just not used yet)

09:45 (entry time):
  spot = get_ltp("NIFTY26JULFUT")            # e.g. 24500
  atm  = round_strike(spot)                  # 24500
  call_ltp = get_ltp(strike_map[(24500, "CE")])   # looks up "NIFTY25071424500CE"
  put_ltp  = get_ltp(strike_map[(24500, "PE")])   # looks up "NIFTY25071424500PE"
  gr = opening_range / (call_ltp + put_ltp)
  -> decide: stand aside, or sell the iron condor

15:20 (settle time):
  S = get_ltp("NIFTY26JULFUT")   # settle analytically off this price
```

Note that strikes far from the true ATM were still subscribed and ticking
the whole time — they were pre-subscribed "just in case" back at startup,
since there was no way to know the exact ATM strike before 09:45, and no way
to subscribe to it after the fact.

## Why it has to work this way

`SampleStrategy.run_async()` opens the websocket and sends the subscribe
message once, then starts listening for ticks and running the timer loop.
There's no method to send a second subscribe message later. So every symbol
the strategy could possibly need all day has to be decided and subscribed
upfront, before a single tick has arrived.
