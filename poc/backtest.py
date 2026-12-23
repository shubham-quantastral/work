"""Event-driven daily backtest of the Quarterly Value-Area Breakout (daily adaptation).

Each backtest bar, in order:
  1. mark-to-market equity,
  2. process time exits (position held HOLD_DAYS trading days -> sell at close),
  3. process entries: fresh VAH breakouts fill open slots (<= MAX_POSITIONS),
     ties broken by RS_LOOKBACK_DAYS relative strength vs the benchmark,
     each sized at (equity / POSITION_SIZE_DIVISOR) of the pre-entry equity.
No stop-loss, no profit target (per spec).
"""
import numpy as np
import pandas as pd

import config
from value_area import compute_value_area

BPS = config.COST_BPS_PER_SIDE / 10_000.0


def compute_levels_panel(ohlcv: dict, all_dates: pd.DatetimeIndex):
    """Per-symbol POC/VAH/VAL, recomputed every PROFILE_REFRESH_DAYS bars from a
    trailing PROFILE_WINDOW_DAYS window, forward-filled onto `all_dates`.
    Returns (levels dict {symbol: DataFrame[poc,vah,val,enclosed_pct]},
             long tidy DataFrame for export).
    """
    W = config.PROFILE_WINDOW_DAYS
    R = config.PROFILE_REFRESH_DAYS
    levels, rows = {}, []

    for sym, df in ohlcv.items():
        df = df.reset_index(drop=True)
        recs = []
        for i in range(W - 1, len(df)):
            if (i - (W - 1)) % R != 0:
                continue
            win = df.iloc[i - W + 1: i + 1]
            va = compute_value_area(win["high"], win["low"], win["close"], win["volume"])
            if va is None:
                continue
            recs.append((df["date"].iloc[i], va["poc"], va["vah"], va["val"], va["enclosed_pct"]))

        if not recs:
            levels[sym] = pd.DataFrame(columns=["poc", "vah", "val", "enclosed_pct"],
                                       index=all_dates)
            continue

        lv = pd.DataFrame(recs, columns=["date", "poc", "vah", "val", "enclosed_pct"]).set_index("date")
        lv = lv.reindex(all_dates.union(lv.index)).sort_index().ffill().reindex(all_dates)
        levels[sym] = lv
        tidy = lv.dropna(subset=["vah"]).copy()
        tidy.insert(0, "symbol", sym)
        rows.append(tidy.reset_index().rename(columns={"index": "date"}))

    levels_long = pd.concat(rows, ignore_index=True) if rows else pd.DataFrame(
        columns=["date", "symbol", "poc", "vah", "val", "enclosed_pct"])
    return levels, levels_long


def run_backtest(ohlcv, panels, all_dates, rs_panel, benchmark_close):
    close_p = panels["close"].ffill()
    raw_close = panels["close"]           # un-ffilled: NaN => symbol not trading yet
    levels, levels_long = compute_levels_panel(ohlcv, all_dates)

    start = pd.Timestamp(config.BACKTEST_START_DATE)
    end = pd.Timestamp(config.BACKTEST_END_DATE) if config.BACKTEST_END_DATE else all_dates.max()
    bt_dates = [d for d in all_dates if start <= d <= end]

    cash = float(config.INITIAL_CAPITAL)
    positions = {}          # symbol -> dict(shares, entry_date, entry_i, entry_price, notional)
    trades, orders, signals, equity_rows = [], [], [], []

    universe = list(ohlcv.keys())

    for i, d in enumerate(bt_dates):
        px = {s: close_p.at[d, s] for s in universe if s in close_p.columns and np.isfinite(close_p.at[d, s])}

        def mtm():
            return cash + sum(p["shares"] * px.get(s, p["entry_price"]) for s, p in positions.items())

        # ---- 1. exits (time stop) ----------------------------------------
        for s in list(positions.keys()):
            p = positions[s]
            if i - p["entry_i"] < config.HOLD_DAYS:
                continue
            price = px.get(s)
            if price is None or not np.isfinite(price):
                continue  # untradeable today, try next bar
            proceeds = p["shares"] * price
            cost = proceeds * BPS
            cash += proceeds - cost
            gross = proceeds - p["notional"]
            net = gross - cost - p["entry_cost"]
            trades.append({
                "symbol": s, "status": "closed",
                "entry_date": p["entry_date"], "exit_date": d,
                "days_held": i - p["entry_i"],
                "entry_price": round(p["entry_price"], 6), "exit_price": round(price, 6),
                "shares": round(p["shares"], 6), "notional": round(p["notional"], 2),
                "pnl": round(net, 2),
                "return_pct": round(net / p["notional"], 6) if p["notional"] else 0.0,
                "cost": round(p["entry_cost"] + cost, 2),
                "exit_reason": "TIME_EXIT",
            })
            orders.append({"date": d, "symbol": s, "side": "SELL", "reason": "TIME_EXIT",
                           "shares": round(p["shares"], 6), "price": round(price, 6),
                           "cost": round(cost, 2)})
            del positions[s]

        # ---- 2. entries (VAH breakout) ---------------------------------
        free = config.MAX_POSITIONS - len(positions)
        if free > 0:
            prev_d = bt_dates[i - 1] if i > 0 else None
            candidates = []
            for s in universe:
                if s in positions:
                    continue
                lv = levels.get(s)
                if lv is None:
                    continue
                vah = lv.at[d, "vah"] if d in lv.index else np.nan
                if not np.isfinite(vah):
                    continue
                c_now = raw_close.at[d, s] if s in raw_close.columns else np.nan
                if not np.isfinite(c_now):
                    continue
                # previous close: last finite raw close strictly before d
                if prev_d is None:
                    continue
                c_prev = raw_close.at[prev_d, s] if s in raw_close.columns else np.nan
                if not np.isfinite(c_prev):
                    continue
                crossed = (c_prev <= vah) and (c_now > vah)
                if not crossed:
                    continue
                rs = rs_panel.at[d, s] if (d in rs_panel.index and s in rs_panel.columns) else np.nan
                signals.append({"date": d, "symbol": s, "vah": round(float(vah), 6),
                                "close_prev": round(float(c_prev), 6), "close": round(float(c_now), 6),
                                "rs": round(float(rs), 6) if np.isfinite(rs) else None,
                                "action": None})
                candidates.append((s, float(c_now), rs))

            # rank by RS desc; NaN RS last
            candidates.sort(key=lambda t: (-(t[2]) if np.isfinite(t[2]) else np.inf))
            equity_pre = mtm()
            size = equity_pre / config.POSITION_SIZE_DIVISOR
            taken = 0
            for s, price, rs in candidates:
                if taken >= free:
                    _mark_signal(signals, d, s, "SKIP_NO_SLOT")
                    continue
                # leave room for the entry cost so cash cannot go negative
                notional = min(size, cash / (1.0 + BPS))
                if notional <= 1e-6 or notional < 0.01 * equity_pre:
                    _mark_signal(signals, d, s, "SKIP_NO_CASH")
                    continue
                shares = notional / price
                cost = notional * BPS
                cash -= notional + cost
                positions[s] = {"shares": shares, "entry_date": d, "entry_i": i,
                                "entry_price": price, "notional": notional, "entry_cost": cost}
                orders.append({"date": d, "symbol": s, "side": "BUY", "reason": "VAH_BREAKOUT",
                               "shares": round(shares, 6), "price": round(price, 6),
                               "cost": round(cost, 2)})
                _mark_signal(signals, d, s, "ENTER")
                taken += 1

        # ---- 3. record equity ----------------------------------------
        pos_val = sum(p["shares"] * px.get(s, p["entry_price"]) for s, p in positions.items())
        equity_rows.append({"date": d, "cash": round(cash, 2), "positions_value": round(pos_val, 2),
                            "equity": round(cash + pos_val, 2), "n_positions": len(positions),
                            "holdings": ",".join(sorted(positions.keys()))})

    # ---- close-out open positions in the trade log (marked 'open') ------
    last_d = bt_dates[-1]
    for s, p in positions.items():
        price = px.get(s, p["entry_price"])
        gross = p["shares"] * price - p["notional"]
        trades.append({
            "symbol": s, "status": "open",
            "entry_date": p["entry_date"], "exit_date": last_d,
            "days_held": len(bt_dates) - 1 - p["entry_i"],
            "entry_price": round(p["entry_price"], 6), "exit_price": round(price, 6),
            "shares": round(p["shares"], 6), "notional": round(p["notional"], 2),
            "pnl": round(gross - p["entry_cost"], 2),
            "return_pct": round((gross - p["entry_cost"]) / p["notional"], 6) if p["notional"] else 0.0,
            "cost": round(p["entry_cost"], 2),
            "exit_reason": "OPEN_AT_END",
        })

    equity_df = pd.DataFrame(equity_rows).set_index("date")
    trades_df = pd.DataFrame(trades)
    orders_df = pd.DataFrame(orders)
    signals_df = pd.DataFrame(signals)

    # benchmark buy & hold on the same window
    b = benchmark_close.reindex(equity_df.index).ffill()
    bench_equity = config.INITIAL_CAPITAL * (b / b.iloc[0]) if len(b) and np.isfinite(b.iloc[0]) else None

    current_holdings = pd.DataFrame([
        {"symbol": s, "entry_date": p["entry_date"], "entry_price": round(p["entry_price"], 6),
         "shares": round(p["shares"], 6), "notional": round(p["notional"], 2),
         "last_price": round(px.get(s, p["entry_price"]), 6),
         "market_value": round(p["shares"] * px.get(s, p["entry_price"]), 2),
         "unrealized_pnl": round(p["shares"] * px.get(s, p["entry_price"]) - p["notional"], 2),
         "days_held": len(bt_dates) - 1 - p["entry_i"]}
        for s, p in positions.items()
    ])

    return {
        "equity_df": equity_df,
        "trades_df": trades_df,
        "orders_df": orders_df,
        "signals_df": signals_df,
        "levels_long": levels_long,
        "bench_equity": bench_equity,
        "current_holdings": current_holdings,
    }


def _mark_signal(signals, d, s, action):
    for rec in reversed(signals):
        if rec["date"] == d and rec["symbol"] == s and rec["action"] is None:
            rec["action"] = action
            return
