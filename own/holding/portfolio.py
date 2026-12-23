import pandas as pd

import config


class Portfolio:
    def __init__(self, initial_capital: float):
        self.cash = initial_capital
        self.holdings = {}  # symbol -> shares
        self.open_positions = {}  # symbol -> {entry_date, entry_price, entry_charge}
        self.trade_log = []  # one row per closed round-trip trade

    def nav(self, price_row: pd.Series) -> float:
        value = self.cash
        for symbol, shares in self.holdings.items():
            price = price_row.get(symbol)
            if price is not None and not pd.isna(price):
                value += shares * price
        return value

    def _log_closed_trade(self, symbol, exit_date, exit_price, shares, exit_charge, exit_reason):
        entry = self.open_positions.pop(symbol)
        entry_cost = entry["entry_price"] * shares + entry["entry_charge"]
        net_pnl = (exit_price - entry["entry_price"]) * shares - entry["entry_charge"] - exit_charge
        pnl_pct = net_pnl / entry_cost * 100 if entry_cost > 0 else float("nan")
        row = {
            "symbol": symbol,
            "entry_date": entry["entry_date"],
            "exit_date": exit_date,
            "entry_price": entry["entry_price"],
            "exit_price": exit_price,
            "shares": shares,
            "exit_reason": exit_reason,
            "charge": entry["entry_charge"] + exit_charge,
            "pnl": net_pnl,
            "pnl_pct": pnl_pct,
        }
        row.update(entry["entry_diagnostics"])
        self.trade_log.append(row)

    def sell(self, date, symbol, price, reason):
        shares = self.holdings.pop(symbol, 0)
        if shares <= 0:
            return
        gross = shares * price
        charge = gross * config.REBALANCE_CHARGE_PCT
        self.cash += gross - charge
        self._log_closed_trade(symbol, date, price, shares, charge, reason)

    def buy(self, date, symbol, price, cash_allocated, entry_diagnostics: dict = None):
        if cash_allocated <= 0 or price <= 0:
            return
        charge_rate = config.REBALANCE_CHARGE_PCT
        shares = cash_allocated / (price * (1 + charge_rate))
        cost = shares * price
        charge = cost * charge_rate
        self.cash -= cost + charge
        self.holdings[symbol] = self.holdings.get(symbol, 0) + shares
        self.open_positions[symbol] = {
            "entry_date": date, "entry_price": price, "entry_charge": charge, "peak_price": price,
            "entry_diagnostics": {
                name: series.get(symbol) for name, series in (entry_diagnostics or {}).items()
            },
        }

    def apply_trailing_stop_losses(self, date, price_row: pd.Series, stop_loss_pct: float):
        """Sell any holding whose close has fallen `stop_loss_pct` below its
        highest close since entry (the peak is updated first, so a fresh
        high on this same day cannot itself trigger a stop). Freed cash is
        left idle until the next rebalance() call."""
        for symbol in list(self.holdings.keys()):
            price = price_row.get(symbol)
            if price is None or pd.isna(price):
                continue
            entry = self.open_positions.get(symbol)
            if entry is None:
                continue
            entry["peak_price"] = max(entry["peak_price"], price)
            if price <= entry["peak_price"] * (1 - stop_loss_pct):
                self.sell(date, symbol, price, reason="TRAILING_STOP_LOSS")

    def rebalance(self, date, price_row: pd.Series, ranked_top_n: list, entry_diagnostics: dict = None):
        """On a rebalance date, only sell a held position if its return since
        entry is below config.REBALANCE_MIN_RETURN_PCT - a position doing at
        least that well is kept as-is even if it no longer passes the entry
        filters or fell out of the top-N by score. Freed-up cash (from sells
        + existing idle cash) is split equally across the new buy slots
        needed to refill up to TOP_N holdings."""
        held = [s for s in self.holdings if self.holdings[s] > 0]

        keep, sell_list = [], []
        for symbol in held:
            price = price_row.get(symbol)
            if price is None or pd.isna(price):
                keep.append(symbol)  # no valid price to exit at; position is left as-is
                continue
            entry_price = self.open_positions[symbol]["entry_price"]
            if price < entry_price * (1 + config.REBALANCE_MIN_RETURN_PCT):
                sell_list.append(symbol)
            else:
                keep.append(symbol)

        for symbol in sell_list:
            price = price_row.get(symbol)
            self.sell(date, symbol, price, reason="REBALANCE_EXIT")

        remaining_slots = max(config.TOP_N - len(keep), 0)
        new_buys = [s for s in ranked_top_n if s not in keep][:remaining_slots]

        if new_buys:
            cash_per_buy = self.cash / len(new_buys)
            for symbol in new_buys:
                price = price_row.get(symbol)
                if price is None or pd.isna(price):
                    continue
                self.buy(date, symbol, price, cash_per_buy, entry_diagnostics)

    def trade_log_df(self) -> pd.DataFrame:
        return pd.DataFrame(self.trade_log)
