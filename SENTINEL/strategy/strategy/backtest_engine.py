"""Full-rebalance-to-equal-weight backtest with an MBE-Z breadth regime gate
and a 20MA-turnover liquidity filter.

Consumes the score_pivot / close_pivot / turnover_pivot / mbe_breadth that
run_strategy.py just read fresh from S3 (usa_feature_calc's output) and
writes the four output logs + emits the pieces report.py needs, all to S3.
"""
import gc
import logging

import numpy as np
import pandas as pd

from strategy import config, s3_io

log = logging.getLogger("sentinel.strategy.backtest_engine")

COST_RATE = config.COST_BPS / 10_000.0


def _target_symbols(dt, score_pivot, close_ffill, turnover_ffill, regime):
    if regime == "risk_off":
        return []
    close_today = close_ffill[dt]
    score_today = score_pivot[dt]
    turnover_today = turnover_ffill[dt]

    has_score = turnover_today.index.isin(score_today.dropna().index)
    liquid_universe = (
        turnover_today[has_score].dropna().sort_values(ascending=False).index[: config.TOP_N_UNIVERSE]
    )
    is_liquid = close_today.index.isin(liquid_universe)

    eligible_price = close_today.between(config.LOWEST_PRICE, config.HIGHEST_PRICE)
    eligible = eligible_price & close_today.notna() & is_liquid
    candidates = score_today[eligible].sort_values(ascending=False)
    return candidates.index[: config.TOP_N_HOLDINGS].tolist()


def run_backtest_engine(score_pivot: pd.DataFrame, close_pivot: pd.DataFrame,
                         turnover_pivot: pd.DataFrame, mbe_breadth: pd.DataFrame):
    dates = sorted(d for d in score_pivot.columns if d >= pd.Timestamp(config.BACKTEST_START_DATE))
    close_ffill = close_pivot.reindex(columns=dates).T.ffill().T
    score_pivot = score_pivot.reindex(columns=dates)
    turnover_ffill = turnover_pivot.reindex(columns=dates).T.ffill().T
    del close_pivot, turnover_pivot
    gc.collect()

    regime_by_date = mbe_breadth.set_index("date")["regime"].to_dict()
    mbe_z_by_date = mbe_breadth.set_index("date")["mbe_z"].to_dict()

    rebalance_dates = set(dates[:: config.REBALANCE_EVERY_N_DAYS])
    log.info("Backtest: %d trading days, %d rebalances, capital=%s, universe top-%d by turnover",
              len(dates), len(rebalance_dates), config.CAPITAL, config.TOP_N_UNIVERSE)

    cash = float(config.CAPITAL)
    # symbol -> dict(shares, entry_date, total_buy_notional, total_buy_shares,
    #                total_sell_notional, total_cost)
    holdings = {}

    order_rows = []
    trade_rows = []
    equity_rows = []

    def close_position(symbol, dt, price, reason):
        nonlocal cash
        pos = holdings[symbol]
        notional = pos["shares"] * price
        cost = notional * COST_RATE
        cash += notional - cost
        pos["total_cost"] += cost

        total_pnl = (pos["total_sell_notional"] + notional) - pos["total_buy_notional"] - pos["total_cost"]
        avg_entry_price = pos["total_buy_notional"] / pos["total_buy_shares"]
        trade_rows.append({
            "symbol": symbol,
            "entry_date": pos["entry_date"],
            "avg_entry_price": avg_entry_price,
            "exit_date": dt,
            "exit_price": price,
            "shares": pos["shares"],
            "pnl": total_pnl,
            "return_pct": total_pnl / pos["total_buy_notional"],
            "holding_days": (dt - pos["entry_date"]).days,
        })
        order_rows.append({
            "date": dt, "symbol": symbol, "action": "exit",
            "shares": pos["shares"], "price": price, "notional": notional, "cost": cost,
        })
        del holdings[symbol]

    n_rebalances_done = 0
    for dt in dates:
        if dt in rebalance_dates:
            regime = regime_by_date.get(dt, "unknown")
            target = set(_target_symbols(dt, score_pivot, close_ffill, turnover_ffill, regime))
            held = set(holdings.keys())
            n_rebalances_done += 1
            log.info("Rebalance %d/%d %s: regime=%s target=%d held=%d",
                      n_rebalances_done, len(rebalance_dates), dt.date(), regime, len(target), len(held))

            for symbol in held - target:
                close_position(symbol, dt, close_ffill.at[symbol, dt], "dropped")

            if target:
                nav_pre = cash + sum(holdings[s]["shares"] * close_ffill.at[s, dt] for s in holdings)
                target_notional = config.TARGET_WEIGHT * nav_pre

                for symbol in target:
                    price = close_ffill.at[symbol, dt]
                    if not np.isfinite(price) or price <= 0:
                        continue
                    if symbol not in holdings:
                        shares = target_notional / price
                        cost = target_notional * COST_RATE
                        cash -= target_notional + cost
                        holdings[symbol] = {
                            "shares": shares, "entry_date": dt,
                            "total_buy_notional": target_notional, "total_buy_shares": shares,
                            "total_sell_notional": 0.0, "total_cost": cost,
                        }
                        order_rows.append({
                            "date": dt, "symbol": symbol, "action": "entry",
                            "shares": shares, "price": price, "notional": target_notional, "cost": cost,
                        })
                    else:
                        pos = holdings[symbol]
                        current_notional = pos["shares"] * price
                        diff = target_notional - current_notional
                        if abs(diff) < 1e-6 * nav_pre:
                            continue
                        cost = abs(diff) * COST_RATE
                        pos["total_cost"] += cost
                        if diff > 0:
                            add_shares = diff / price
                            pos["shares"] += add_shares
                            pos["total_buy_notional"] += diff
                            pos["total_buy_shares"] += add_shares
                            cash -= diff + cost
                            action = "topup"
                        else:
                            sold_notional = -diff
                            pos["shares"] -= sold_notional / price
                            pos["total_sell_notional"] += sold_notional
                            cash += sold_notional - cost
                            action = "trim"
                        order_rows.append({
                            "date": dt, "symbol": symbol, "action": action,
                            "shares": abs(diff) / price, "price": price, "notional": abs(diff), "cost": cost,
                        })

        held_value = sum(holdings[s]["shares"] * close_ffill.at[s, dt] for s in holdings)
        nav = cash + held_value
        equity_rows.append({
            "date": dt, "nav": nav, "cash": cash,
            "gross_exposure": (held_value / nav) if nav else 0.0,
            "mbe_z": mbe_z_by_date.get(dt, np.nan),
            "regime": regime_by_date.get(dt, "unknown"),
            "n_holdings": len(holdings),
        })

    last_dt = dates[-1]
    holdings_rows = []
    for symbol, pos in holdings.items():
        last_price = close_ffill.at[symbol, last_dt]
        avg_entry_price = pos["total_buy_notional"] / pos["total_buy_shares"]
        holdings_rows.append({
            "symbol": symbol, "shares": pos["shares"], "entry_date": pos["entry_date"],
            "entry_price": avg_entry_price, "last_price": last_price,
            "weight": (pos["shares"] * last_price) / equity_rows[-1]["nav"],
            "unrealized_pnl": pos["shares"] * (last_price - avg_entry_price),
        })

    orders_df = pd.DataFrame(order_rows)
    trades_df = pd.DataFrame(trade_rows)
    equity_df = pd.DataFrame(equity_rows)
    holdings_df = pd.DataFrame(holdings_rows)

    log.info("Backtest done: %d orders, %d closed trades, %d open positions, final NAV=%.2f",
              len(orders_df), len(trades_df), len(holdings_df), equity_df["nav"].iloc[-1])

    out_base = s3_io.join_key(config.S3_PATH_TO_SAVE, config.BACKTEST_OUTPUT_FOLDER)
    s3_io.save_df_to_s3(orders_df, s3_io.join_key(out_base, config.ORDERS_LOG_FILENAME))
    s3_io.save_df_to_s3(trades_df, s3_io.join_key(out_base, config.TRADE_LOG_FILENAME))
    s3_io.save_df_to_s3(equity_df, s3_io.join_key(out_base, config.EQUITY_CURVE_FILENAME))
    s3_io.save_df_to_s3(holdings_df, s3_io.join_key(out_base, config.CURRENT_HOLDINGS_FILENAME))

    gc.collect()
    return orders_df, trades_df, equity_df, holdings_df
