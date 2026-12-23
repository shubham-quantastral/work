from collections import deque

import numpy as np
import pandas as pd

import config
from mbe import compute_mbe

MOM = "momentum"
LOWVOL = "lowvol_momentum"


def _update_lifecycle(lifecycles, round_trips, symbol, date, day_index, reason,
                       shares_before, shares_after, fill_price, fee, allocated, sleeve):
    """Tracks each stock's entry->exit lifecycle (with weighted-avg cost basis across any
    interim REBALANCE_TRIM/TOPUP legs) and emits one round-trip row per closed position."""
    lot = lifecycles.get(symbol)

    if lot is None:
        lifecycles[symbol] = {
            "entry_date": date, "entry_index": day_index, "entry_price": fill_price,
            "cost_basis": shares_after * fill_price, "shares": shares_after,
            "allocated": allocated if allocated is not None else shares_after * fill_price,
            "realized_pnl": 0.0, "fees": fee, "sleeve": sleeve,
        }
        return

    if shares_after <= 1e-6:
        avg_cost = lot["cost_basis"] / lot["shares"] if lot["shares"] else fill_price
        realized_leg = (fill_price - avg_cost) * shares_before
        total_fees = lot["fees"] + fee
        total_pnl = lot["realized_pnl"] + realized_leg - total_fees
        allocated_amt = lot["allocated"]
        round_trips.append({
            "symbol": symbol,
            "sleeve": lot["sleeve"],
            "entry_date": lot["entry_date"],
            "entry_price": round(lot["entry_price"], 4),
            "exit_date": date,
            "exit_price": round(fill_price, 4),
            "shares": round(shares_before, 4),
            "allocated": round(allocated_amt, 2),
            "pnl": round(total_pnl, 2),
            "pnl_pct": round(100 * total_pnl / allocated_amt, 2) if allocated_amt else 0.0,
            "days_held": day_index - lot["entry_index"],
            "exit_reason": reason,
        })
        del lifecycles[symbol]
        return

    if shares_after > shares_before:
        added_shares = shares_after - shares_before
        lot["cost_basis"] += added_shares * fill_price
        lot["shares"] = shares_after
        lot["fees"] += fee
    else:
        avg_cost = lot["cost_basis"] / lot["shares"] if lot["shares"] else fill_price
        trimmed_shares = shares_before - shares_after
        lot["realized_pnl"] += (fill_price - avg_cost) * trimmed_shares
        lot["cost_basis"] = avg_cost * shares_after
        lot["shares"] = shares_after
        lot["fees"] += fee


def _make_trader(shares: dict, orders_log: list, round_trips: list, lifecycles: dict, cash_box: list):
    """Closure executing a stock trade to reach `target_shares`, applying slippage and the flat
    transaction-cost fee on notional, while also updating the round-trip lifecycle tracker."""

    def trade_to(date, day_index, symbol, target_shares, price, reason, sleeve, allocated=None):
        current = shares.get(symbol, 0.0)
        delta = target_shares - current
        if abs(delta) < 1e-6:
            return

        if delta > 0:
            fill_price = price * (1 + config.SLIPPAGE_BPS / 10_000)
            side = "BUY"
        else:
            fill_price = price * (1 - config.SLIPPAGE_BPS / 10_000)
            side = "SELL"

        traded_shares = abs(delta)
        notional = traded_shares * fill_price
        fee = notional * config.TRANSACTION_COST_BPS / 10_000

        cash_box[0] += (-notional - fee) if side == "BUY" else (notional - fee)

        if target_shares <= 1e-6:
            shares.pop(symbol, None)
        else:
            shares[symbol] = target_shares

        orders_log.append({
            "date": date, "symbol": symbol, "sleeve": sleeve, "side": side, "reason": reason,
            "shares": round(traded_shares, 4), "fill_price": round(fill_price, 4),
            "notional": round(notional, 2), "fee": round(fee, 2),
        })

        _update_lifecycle(lifecycles, round_trips, symbol, date, day_index, reason,
                           current, target_shares, fill_price, fee, allocated, sleeve)

    return trade_to


def _portfolio_value(shares: dict, cash: float, mtm_prices: pd.Series) -> float:
    return cash + sum(shares[s] * mtm_prices[s] for s in shares if pd.notna(mtm_prices.get(s)))


def _exit_price(symbol, trade_prices, mtm_prices, reason):
    """Today's close, or the last available mark if the name didn't trade today."""
    price = trade_prices.get(symbol)
    if pd.notna(price):
        return price, reason
    return mtm_prices.get(symbol), f"{reason}_STALE"


def _lowvol_positions(rs: pd.Series, mom_rank: pd.Series, vol_rank: pd.Series, exclude: set) -> pd.Series:
    """Spec 3c: combined = momentum-rank + volatility-rank, among RS > 0 names not already in the
    momentum sleeve; lowest sum = position #1 (ties -> calmer name first). Every other name
    (RS <= 0, no signal, or in the momentum sleeve) is assigned position = candidates + 1, so a
    held name that loses RS > 0 decays out through the 5-day-average band."""
    combined = mom_rank + vol_rank
    eligible = (rs > 0) & combined.notna() & ~combined.index.isin(list(exclude))
    ordering = pd.DataFrame({"combined": combined[eligible], "vol_rank": vol_rank[eligible]})
    ordered = ordering.sort_values(["combined", "vol_rank"], kind="stable").index
    positions = pd.Series(np.arange(1, len(ordered) + 1, dtype=float), index=ordered)
    return positions.reindex(rs.index, fill_value=float(len(ordered) + 1))


def run_backtest(dataset) -> tuple[pd.DataFrame, ...]:
    """POLARIS 70/30 hold-band backtest (70/30 spec Sections 4-8).

    Two equal-weight sleeves -- 15 momentum names (70%) + 10 low-vol-momentum names (30%) --
    rebalanced every REBALANCE_EVERY_N_DAYS. On a rebalance a held name is dropped only once its
    5-day-average rank has decayed past the hold-band (momentum rank > 60, low-vol position > 30);
    survivors ride, freed slots are refilled from the current leaders, and everything is reset
    to its sleeve's equal weight. No intra-period entries or exits. On top, the MBE breadth gate
    (checked daily) halves net exposure -- by default via a short NIFTY hedge leg, so the stock
    sleeves stay put.

    Execution-faithful timing: every signal uses data up to YESTERDAY's close (`.shift(1)`) and
    trades at TODAY's close.

    Returns (equity_curve, trade_log[round-trips], orders_log[execution legs],
    current_holdings[open positions as of the last backtest date],
    rebalance_holdings[post-rebalance book on every rebalance day],
    rebalance_universe[ranked universe on every rebalance day, sorted by RS rank]).
    """
    close_pivot = dataset.close_pivot
    valuation_pivot = close_pivot.ffill()  # mark-to-market carries the last traded price through gaps
    index_close = dataset.index_close
    symbols = close_pivot.columns

    mbe_df = compute_mbe(close_pivot, dataset.liquidity_mask)
    exposure_series = mbe_df["exposure"]  # already lagged one day inside mbe.py

    rs_lag = dataset.rs.shift(1)
    mom_rank_lag = dataset.mom_rank.shift(1)
    vol_rank_lag = dataset.vol_rank.shift(1)
    mom_avg_lag = dataset.mom_rank_avg.shift(1)
    vol63_lag = dataset.vol63.shift(1)
    entry_lag = dataset.entry_mask.shift(1, fill_value=False).astype(bool)

    dates = close_pivot.index[close_pivot.index >= pd.Timestamp(config.BACKTEST_START_DATE)]
    hedge_mode = config.MBE_EXECUTION == "index_hedge"
    if config.MBE_EXECUTION not in ("index_hedge", "scale_holdings"):
        raise ValueError(f"Unknown MBE_EXECUTION: {config.MBE_EXECUTION!r}")

    shares: dict[str, float] = {}
    sleeves: dict[str, set] = {MOM: set(), LOWVOL: set()}
    orders_log: list[dict] = []
    round_trips: list[dict] = []
    lifecycles: dict[str, dict] = {}
    cash_box = [float(config.CAPITAL)]  # mutable cell so the trade closure can update cash
    equity_curve = []
    rebalance_holdings: list[dict] = []  # post-rebalance book on every rebalance day
    rebalance_universe: list[dict] = []  # ranked universe each rebalance saw, sorted by RS rank

    lowvol_history: deque = deque(maxlen=config.HOLD_BAND_AVG_DAYS)
    lowvol_pos = lowvol_avg = pd.Series(dtype=float)

    applied_exposure = 1.0   # gate level currently reflected in the book
    hedge_units = 0.0        # index units short (negative) when the gate is risk-off
    hedge_ratio = 0.0
    hedge_pnl_cum = 0.0
    prev_index_px = None
    cost_rate = config.TRANSACTION_COST_BPS / 10_000

    trade_to = _make_trader(shares, orders_log, round_trips, lifecycles, cash_box)

    def sleeve_of(symbol):
        return MOM if symbol in sleeves[MOM] else LOWVOL

    for i, date in enumerate(dates):
        trade_prices = close_pivot.loc[date]
        mtm_prices = valuation_pivot.loc[date]
        index_px = index_close.loc[date]
        is_rebalance = i % config.REBALANCE_EVERY_N_DAYS == 0

        rs_today = rs_lag.loc[date]
        mom_rank_today = mom_rank_lag.loc[date]
        vol_rank_today = vol_rank_lag.loc[date]
        entry_today = entry_lag.loc[date]
        tradeable = trade_prices.notna()

        # 1. Hedge leg mark-to-market (short index units gain when the index falls)
        if prev_index_px is not None and hedge_units != 0.0 and pd.notna(index_px):
            pnl = hedge_units * (index_px - prev_index_px)
            cash_box[0] += pnl
            hedge_pnl_cum += pnl
        if pd.notna(index_px):
            prev_index_px = index_px

        # 2. MBE gate target for today (decided off yesterday's score)
        target_exposure = exposure_series.loc[date]
        if pd.isna(target_exposure):
            target_exposure = applied_exposure
        if not hedge_mode and shares and target_exposure != applied_exposure:
            nav = _portfolio_value(shares, cash_box[0], mtm_prices)
            invested = nav - cash_box[0]
            ratio = nav * (1 - cost_rate) * target_exposure / invested if invested > 1e-6 else 1.0
            for symbol in list(shares.keys()):
                price, _ = _exit_price(symbol, trade_prices, mtm_prices, "MBE_EXPOSURE_SCALE")
                if pd.notna(price):
                    trade_to(date, i, symbol, shares[symbol] * ratio, price, "MBE_EXPOSURE_SCALE",
                             sleeve_of(symbol))
        applied_exposure = target_exposure

        exited_today: set = set()

        # 3a. Momentum sleeve: hold-band exits + refill from the RS leaders
        if is_rebalance:
            mom_avg_today = mom_avg_lag.loc[date]
            for symbol in sorted(sleeves[MOM]):
                avg_rank = mom_avg_today.get(symbol)
                if pd.notna(avg_rank) and avg_rank <= config.MOM_EXIT_RANK:
                    continue  # still inside the band -> rides
                price, reason = _exit_price(symbol, trade_prices, mtm_prices, "MOM_BAND_EXIT")
                if pd.isna(price):
                    continue
                trade_to(date, i, symbol, 0.0, price, reason, MOM)
                sleeves[MOM].discard(symbol)
                exited_today.add(symbol)

            held = sleeves[MOM] | sleeves[LOWVOL] | exited_today
            slots = config.MOM_SLEEVE_SIZE - len(sleeves[MOM])
            if slots > 0:
                eligible = entry_today & tradeable & rs_today.notna() & ~rs_today.index.isin(list(held))
                if config.MOM_MAX_ANN_VOL is not None:
                    ann_vol_today = vol63_lag.loc[date] * np.sqrt(252)
                    eligible &= ann_vol_today <= config.MOM_MAX_ANN_VOL
                candidates = rs_today[eligible]
                sleeves[MOM] |= set(candidates.sort_values(ascending=False).index[:slots])

        # 3b. Low-vol-momentum position (daily -- the 5-day average needs every day's reading),
        # computed against the current momentum sleeve
        lowvol_pos = _lowvol_positions(rs_today, mom_rank_today, vol_rank_today, sleeves[MOM])
        lowvol_history.append(lowvol_pos.to_numpy())
        lowvol_avg = pd.Series(np.mean(np.vstack(lowvol_history), axis=0), index=symbols)

        if is_rebalance:
            # 3c. Low-vol sleeve: hold-band exits + refill by combined rank
            for symbol in sorted(sleeves[LOWVOL]):
                if lowvol_avg.get(symbol, np.inf) <= config.LOWVOL_EXIT_RANK:
                    continue
                price, reason = _exit_price(symbol, trade_prices, mtm_prices, "LOWVOL_BAND_EXIT")
                if pd.isna(price):
                    continue
                trade_to(date, i, symbol, 0.0, price, reason, LOWVOL)
                sleeves[LOWVOL].discard(symbol)
                exited_today.add(symbol)

            held = sleeves[MOM] | sleeves[LOWVOL] | exited_today
            slots = config.LOWVOL_SLEEVE_SIZE - len(sleeves[LOWVOL])
            if slots > 0:
                n_ranked = int((rs_today > 0).sum())
                candidates = lowvol_pos[(lowvol_pos <= n_ranked) & entry_today & tradeable
                                        & (rs_today > 0) & ~lowvol_pos.index.isin(list(held))]
                sleeves[LOWVOL] |= set(candidates.sort_values(kind="stable").index[:slots])

            # 3d. Reset every member to its sleeve's equal weight (sells first, then buys)
            nav = _portfolio_value(shares, cash_box[0], mtm_prices)
            investable = nav * (1 - cost_rate) * (1.0 if hedge_mode else applied_exposure)
            per_name = {
                MOM: investable * config.MOM_SLEEVE_WEIGHT / config.MOM_SLEEVE_SIZE,
                LOWVOL: investable * config.LOWVOL_SLEEVE_WEIGHT / config.LOWVOL_SLEEVE_SIZE,
            }
            targets = {}
            for sleeve, members in sleeves.items():
                for symbol in members:
                    price = trade_prices.get(symbol)
                    if pd.notna(price):
                        targets[symbol] = (per_name[sleeve] / price, price, sleeve)

            for buying in (False, True):
                for symbol, (target_shares, price, sleeve) in sorted(targets.items()):
                    current = shares.get(symbol, 0.0)
                    if (target_shares > current) != buying:
                        continue
                    if current == 0.0:
                        trade_to(date, i, symbol, target_shares, price, "ENTRY", sleeve,
                                 allocated=target_shares * price)
                    else:
                        reason = "REBALANCE_TOPUP" if buying else "REBALANCE_TRIM"
                        trade_to(date, i, symbol, target_shares, price, reason, sleeve)

        # 4. Hedge leg: switch on gate flips, resize to the target ratio on rebalance days
        if hedge_mode and pd.notna(index_px):
            target_ratio = 1.0 - applied_exposure
            if target_ratio != hedge_ratio or (is_rebalance and target_ratio > 0):
                nav = _portfolio_value(shares, cash_box[0], mtm_prices)
                target_units = -target_ratio * nav / index_px
                delta = target_units - hedge_units
                if abs(delta) > 1e-9:
                    notional = abs(delta) * index_px
                    fee = notional * config.HEDGE_COST_BPS / 10_000
                    cash_box[0] -= fee
                    if hedge_units == 0.0:
                        reason = "HEDGE_ON"
                    elif target_units == 0.0:
                        reason = "HEDGE_OFF"
                    else:
                        reason = "HEDGE_RESIZE"
                    orders_log.append({
                        "date": date, "symbol": config.HEDGE_SYMBOL, "sleeve": "hedge",
                        "side": "BUY" if delta > 0 else "SELL", "reason": reason,
                        "shares": round(abs(delta), 4), "fill_price": round(index_px, 4),
                        "notional": round(notional, 2), "fee": round(fee, 2),
                    })
                hedge_units, hedge_ratio = target_units, target_ratio

        # 5. Mark to market
        portfolio_value = _portfolio_value(shares, cash_box[0], mtm_prices)

        if is_rebalance:
            date_str = date.strftime("%Y-%m-%d")
            mom_avg_today = mom_avg_lag.loc[date]
            vol_today = vol63_lag.loc[date]
            # names that got a real low-vol position (the rest carry the "candidates + 1" filler)
            n_lowvol_ranked = int(((rs_today > 0) & (mom_rank_today + vol_rank_today).notna()
                                   & ~rs_today.index.isin(list(sleeves[MOM]))).sum())

            # Post-rebalance book: every open position + the hedge leg (if on)
            for symbol in sorted(shares, key=lambda s: (sleeve_of(s), s)):
                lot = lifecycles[symbol]
                price = mtm_prices.get(symbol)
                value = shares[symbol] * price
                avg_cost = lot["cost_basis"] / lot["shares"] if lot["shares"] else price
                in_lowvol = symbol in sleeves[LOWVOL]
                rebalance_holdings.append({
                    "rebalance_date": date_str,
                    "symbol": symbol,
                    "sleeve": sleeve_of(symbol),
                    "action": "NEW_ENTRY" if lot["entry_date"] == date else "HELD",
                    "entry_date": lot["entry_date"].strftime("%Y-%m-%d"),
                    "quantity": round(shares[symbol], 4),
                    "price": round(price, 4),
                    "avg_entry_price": round(avg_cost, 4),
                    "value": round(value, 2),
                    "weight_pct": round(100 * value / portfolio_value, 2),
                    "unrealized_pnl": round((price - avg_cost) * shares[symbol], 2),
                    "rs": round(rs_today.get(symbol, np.nan), 3),
                    "rs_rank": mom_rank_today.get(symbol, np.nan),
                    "rs_rank_5d_avg": round(mom_avg_today.get(symbol, np.nan), 1),
                    "lowvol_position": lowvol_pos.get(symbol, np.nan) if in_lowvol else np.nan,
                    "lowvol_position_5d_avg": round(lowvol_avg.get(symbol, np.nan), 1) if in_lowvol else np.nan,
                    "ann_vol": round(vol_today.get(symbol, np.nan) * np.sqrt(252), 4),
                    "portfolio_value": round(portfolio_value, 2),
                    "exposure": applied_exposure,
                })
            if hedge_units != 0.0 and pd.notna(index_px):
                rebalance_holdings.append({
                    "rebalance_date": date_str, "symbol": config.HEDGE_SYMBOL, "sleeve": "hedge",
                    "action": "HEDGE", "quantity": round(hedge_units, 4), "price": round(index_px, 4),
                    "value": round(hedge_units * index_px, 2),
                    "weight_pct": round(100 * hedge_units * index_px / portfolio_value, 2),
                    "portfolio_value": round(portfolio_value, 2), "exposure": applied_exposure,
                })

            # Ranked universe the rebalance saw (yesterday's signals), sorted by RS rank
            ranked = mom_rank_today.dropna().sort_values(kind="stable").index
            for symbol in ranked:
                lv_pos = lowvol_pos.get(symbol, np.nan)
                if symbol in shares:
                    status = sleeve_of(symbol)
                    action = "NEW_ENTRY" if lifecycles[symbol]["entry_date"] == date else "HELD"
                elif symbol in exited_today:
                    status, action = "", "EXITED"
                else:
                    status, action = "", ""
                rebalance_universe.append({
                    "rebalance_date": date_str,
                    "rs_rank": int(mom_rank_today[symbol]),
                    "symbol": symbol,
                    "rs": round(rs_today[symbol], 3),
                    "rs_rank_5d_avg": round(mom_avg_today.get(symbol, np.nan), 1),
                    "ann_vol": round(vol_today.get(symbol, np.nan) * np.sqrt(252), 4),
                    "vol_rank": vol_rank_today.get(symbol, np.nan),
                    "lowvol_position": lv_pos if lv_pos <= n_lowvol_ranked else np.nan,
                    "lowvol_position_5d_avg": (np.nan if symbol in sleeves[MOM]
                                               else round(lowvol_avg.get(symbol, np.nan), 1)),
                    "close": round(trade_prices.get(symbol, np.nan), 4),
                    "held_in": status,
                    "action": action,
                })

        stock_value = portfolio_value - cash_box[0]
        hedge_notional = -hedge_units * index_px if pd.notna(index_px) else 0.0
        equity_curve.append({
            "date": date,
            "portfolio_value": portfolio_value,
            "cash": cash_box[0],
            "num_holdings": len(shares),
            "num_momentum": len(sleeves[MOM]),
            "num_lowvol": len(sleeves[LOWVOL]),
            "mbe_score": mbe_df["mbe_score"].loc[date],
            "sas": mbe_df["sas"].loc[date],
            "pct_above_20dma": mbe_df["pct_above_20dma"].loc[date],
            "pct_above_50dma": mbe_df["pct_above_50dma"].loc[date],
            "pct_above_200dma": mbe_df["pct_above_200dma"].loc[date],
            "exposure": applied_exposure,
            "hedge_notional": hedge_notional,
            "hedge_pnl_cum": hedge_pnl_cum,
            "net_exposure": (stock_value - hedge_notional) / portfolio_value if portfolio_value else np.nan,
            "benchmark_close": index_px,
            "is_rebalance": is_rebalance,
        })

    # Close out the report at still-open positions (mark unrealized P&L, days_held="open")
    current_holdings = []
    if len(dates) > 0:
        last_date, last_index = dates[-1], len(dates) - 1
        last_prices = valuation_pivot.loc[last_date]
        final_portfolio_value = equity_curve[-1]["portfolio_value"]
        is_rebalancing_day = last_index % config.REBALANCE_EVERY_N_DAYS == 0
        days_to_next = config.REBALANCE_EVERY_N_DAYS - last_index % config.REBALANCE_EVERY_N_DAYS
        last_rs = rs_lag.loc[last_date]
        last_mom_rank = mom_rank_lag.loc[last_date]
        last_mom_avg = mom_avg_lag.loc[last_date]
        last_vol = vol63_lag.loc[last_date]

        for symbol, lot in lifecycles.items():
            price = last_prices.get(symbol)
            if pd.isna(price):
                price = lot["entry_price"]
            avg_cost = lot["cost_basis"] / lot["shares"] if lot["shares"] else price
            unrealized = (price - avg_cost) * lot["shares"]
            total_pnl = lot["realized_pnl"] + unrealized - lot["fees"]
            allocated_amt = lot["allocated"]
            round_trips.append({
                "symbol": symbol,
                "sleeve": lot["sleeve"],
                "entry_date": lot["entry_date"],
                "entry_price": round(lot["entry_price"], 4),
                "exit_date": last_date,
                "exit_price": round(price, 4),
                "shares": round(lot["shares"], 4),
                "allocated": round(allocated_amt, 2),
                "pnl": round(total_pnl, 2),
                "pnl_pct": round(100 * total_pnl / allocated_amt, 2) if allocated_amt else 0.0,
                "days_held": "open",
                "exit_reason": "OPEN_AT_END",
            })

            invested = avg_cost * lot["shares"]
            in_lowvol = symbol in sleeves[LOWVOL]
            allocation = (100 * lot["shares"] * price) / final_portfolio_value if final_portfolio_value else 0.0
            current_holdings.append({
                "date_yymmdd": last_date.strftime("%Y-%m-%d"),
                "symbol": symbol,
                "sleeve": sleeve_of(symbol),
                "quantity": round(lot["shares"], 4),
                "avg_entry_price": round(avg_cost, 4),
                "invested": round(invested, 2),
                "unrealized_pnl": round(unrealized, 2),
                "allocation": round(allocation, 2),
                "rs": round(last_rs.get(symbol, np.nan), 3),
                "rs_rank": last_mom_rank.get(symbol, np.nan),
                "rs_rank_5d_avg": round(last_mom_avg.get(symbol, np.nan), 1),
                "lowvol_position": lowvol_pos.get(symbol, np.nan) if in_lowvol else np.nan,
                "lowvol_position_5d_avg": round(lowvol_avg.get(symbol, np.nan), 1) if in_lowvol else np.nan,
                "ann_vol": round(last_vol.get(symbol, np.nan) * np.sqrt(252), 4),
                "is_rebalancing": is_rebalancing_day,
                "days_to_next_rebalance": days_to_next,
            })

        if hedge_units != 0.0:
            last_index_px = index_close.loc[last_date]
            current_holdings.append({
                "date_yymmdd": last_date.strftime("%Y-%m-%d"),
                "symbol": config.HEDGE_SYMBOL,
                "sleeve": "hedge",
                "quantity": round(hedge_units, 4),
                "avg_entry_price": np.nan,
                "invested": round(hedge_units * last_index_px, 2),
                "unrealized_pnl": np.nan,
                "allocation": round(100 * hedge_units * last_index_px / final_portfolio_value, 2),
                "is_rebalancing": is_rebalancing_day,
                "days_to_next_rebalance": days_to_next,
            })

    equity_df = pd.DataFrame(equity_curve).set_index("date")
    equity_df["daily_return"] = equity_df["portfolio_value"].pct_change()

    trade_log_df = pd.DataFrame(round_trips).sort_values("entry_date").reset_index(drop=True)
    orders_log_df = pd.DataFrame(orders_log)
    holdings_columns = ["date_yymmdd", "symbol", "sleeve", "quantity", "avg_entry_price", "invested",
                        "unrealized_pnl", "allocation", "rs", "rs_rank", "rs_rank_5d_avg", "lowvol_position",
                        "lowvol_position_5d_avg", "ann_vol", "is_rebalancing", "days_to_next_rebalance"]
    current_holdings_df = (pd.DataFrame(current_holdings, columns=holdings_columns)
                           .sort_values(["sleeve", "symbol"]).reset_index(drop=True))

    rebalance_holdings_df = pd.DataFrame(rebalance_holdings)
    rebalance_universe_df = pd.DataFrame(rebalance_universe)

    return (equity_df, trade_log_df, orders_log_df, current_holdings_df,
            rebalance_holdings_df, rebalance_universe_df)
