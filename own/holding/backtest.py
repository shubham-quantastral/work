import pandas as pd

import config
import data_loader
import indicators
import strategy
from portfolio import Portfolio


def run() -> dict:
    symbols = data_loader.load_symbols()
    longest_window = max(
        max(config.MA_PERIODS),
        config.HIGH_FILTER_LOOKBACK_DAYS,
        config.HIGH_FILTER_LOOKBACK_DAYS + config.REBALANCE_EVERY_N_DAYS,
        252 + config.MA_252_SLOPE_LOOKBACK_DAYS,
    )
    warmup_days = int(longest_window * 1.6) + 10  # calendar-day buffer for trading-day window

    prices, highs = data_loader.load_price_matrices(symbols, config.BACKTEST_START_DATE, warmup_days)
    mas = indicators.compute_moving_averages(prices)
    trailing_high = indicators.compute_trailing_high(highs, config.HIGH_FILTER_LOOKBACK_DAYS)
    gapped_high = indicators.compute_gapped_trailing_high(
        highs, config.HIGH_FILTER_LOOKBACK_DAYS, config.REBALANCE_EVERY_N_DAYS)

    ma_252 = indicators.compute_single_ma(prices, 252)
    ma_252_slope = indicators.compute_ma_slope_pct(ma_252, config.MA_252_SLOPE_LOOKBACK_DAYS)
    ma_252_distance = indicators.compute_ma_distance_pct(prices, ma_252)

    backtest_dates = prices.index[prices.index >= pd.Timestamp(config.BACKTEST_START_DATE)]
    if len(backtest_dates) == 0:
        raise ValueError("No trading dates available on/after BACKTEST_START_DATE")

    rebal_dates = set(strategy.rebalance_dates(backtest_dates, config.BACKTEST_START_DATE))

    prices_ffill = prices.ffill()

    # Two independent sleeves, each run off its own share of capital per
    # config.ASCENDING_CAPITAL_PCT / DESCENDING_CAPITAL_PCT: one ranks the
    # universe ascending (weakest/least-extended score first), the other
    # descending (strongest-momentum score first). Each sleeve holds up to
    # TOP_N positions on its own, so the combined portfolio can hold up to
    # 2 * TOP_N names.
    sleeves = {
        "ascending": Portfolio(config.INITIAL_CAPITAL * config.ASCENDING_CAPITAL_PCT),
        "descending": Portfolio(config.INITIAL_CAPITAL * config.DESCENDING_CAPITAL_PCT),
    }
    nav_history = []
    rebalance_snapshots = []  # (date, sort_name, ranked_df) for reporting/debugging

    for date in backtest_dates:
        price_row = prices.loc[date]
        for portfolio in sleeves.values():
            portfolio.apply_trailing_stop_losses(date, price_row, config.TRAILING_STOP_LOSS_PCT)

        if date in rebal_dates:
            entry_diagnostics = {
                "ma_252_slope_pct": ma_252_slope.loc[date],
                "ma_252_distance_pct": ma_252_distance.loc[date],
            }
            for sort_name, sort_ascending in (("ascending", True), ("descending", False)):
                ranked = strategy.rank_universe(prices, mas, trailing_high, gapped_high, date, sort_ascending)
                top_n = ranked.index[:config.TOP_N].tolist()
                sleeves[sort_name].rebalance(date, price_row, top_n, entry_diagnostics)
                rebalance_snapshots.append((date, sort_name, ranked))

        nav_history.append({
            "date": date,
            "nav": sum(p.nav(prices_ffill.loc[date]) for p in sleeves.values()),
        })

    nav_df = pd.DataFrame(nav_history).set_index("date")

    trade_log_frames = []
    for sort_name, portfolio in sleeves.items():
        df = portfolio.trade_log_df()
        if not df.empty:
            df.insert(0, "sort", sort_name)
        trade_log_frames.append(df)
    trade_log_df = pd.concat(trade_log_frames, ignore_index=True) if trade_log_frames else pd.DataFrame()
    if not trade_log_df.empty:
        # Interleave the two sleeves chronologically so report.py's
        # tail(40) "most recent trades" view isn't just one sleeve's trades.
        trade_log_df = trade_log_df.sort_values("exit_date", kind="stable").reset_index(drop=True)

    last_date = backtest_dates[-1]
    last_prices = prices_ffill.loc[last_date]
    holding_rows = []
    for sort_name, portfolio in sleeves.items():
        for symbol, shares in portfolio.holdings.items():
            if shares <= 0:
                continue
            price = last_prices.get(symbol)
            market_value = shares * price if price is not None and not pd.isna(price) else None
            holding_rows.append({
                "sort": sort_name,
                "symbol": symbol,
                "shares": shares,
                "last_price": price,
                "market_value": market_value,
            })
    holdings_df = pd.DataFrame(holding_rows)
    final_cash = sum(p.cash for p in sleeves.values())
    if not holdings_df.empty:
        total_value = holdings_df["market_value"].sum() + final_cash
        holdings_df["weight_pct"] = holdings_df["market_value"] / total_value * 100
        holdings_df = holdings_df.sort_values("market_value", ascending=False)

    return {
        "nav_df": nav_df,
        "trade_log_df": trade_log_df,
        "holdings_df": holdings_df,
        "final_cash": final_cash,
        "as_of_date": last_date,
    }
