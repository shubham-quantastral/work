"""
Mean-reversion / trend-crossover backtest.

Universe : every symbol in Symbol.csv (NSE)
Data     : config.S3_DATA_PATH (cached locally on first run)
Entry    : FAST_MA (3) crosses above SLOW_MA (252) -> bought at next day's open,
           only on rebalance days, capped at MAX_POSITIONS names.
Exit     : hard stop-loss or trailing stop-loss, checked every trading day
           against that day's low, filled at the stop price (or the open,
           whichever is worse, to account for gap-downs).
Sizing   : equal weight of total portfolio equity across MAX_POSITIONS slots.

Run: python backtest.py
"""
import numpy as np
import pandas as pd

import config
import data_loader
import indicators


def load_and_prepare():
    df = data_loader.load_price_data()
    df = indicators.add_indicators(df)

    all_dates = pd.DatetimeIndex(df["date"].unique()).sort_values()
    start_date = pd.Timestamp(config.START_DATE)
    end_date = pd.Timestamp(config.END_DATE) if config.END_DATE else all_dates.max()

    start_pos = int(all_dates.searchsorted(start_date))
    lookback_pos = max(0, start_pos - config.REBALANCE_FREQUENCY_DAYS)
    trim_start = all_dates[lookback_pos]

    df = df[(df["date"] >= trim_start) & (df["date"] <= end_date)]

    wide = {}
    for col in ("open", "high", "low", "close"):
        wide[col] = df.pivot(index="date", columns="underlying", values=col).astype("float32")
    wide["golden_cross"] = df.pivot(index="date", columns="underlying", values="golden_cross").fillna(False)
    wide["strength"] = df.pivot(index="date", columns="underlying", values="strength").astype("float32")
    wide["avg_volume_20"] = df.pivot(index="date", columns="underlying", values="avg_volume_20").astype("float32")

    return wide, start_date, end_date


def run_backtest():
    wide, start_date, end_date = load_and_prepare()
    dates = wide["close"].index

    start_idx = int(dates.searchsorted(start_date))
    open_w, high_w, low_w, close_w = wide["open"], wide["high"], wide["low"], wide["close"]
    cross_w, strength_w, vol_w = wide["golden_cross"], wide["strength"], wide["avg_volume_20"]

    cash = float(config.INITIAL_CAPITAL)
    positions = {}          # symbol -> dict(shares, entry_price, entry_date, peak_price)
    pending_buys = {}       # symbol -> target dollar value, filled at next day's open
    trade_log = []
    equity_curve = []

    last_rebalance_date = dates[max(0, start_idx - config.REBALANCE_FREQUENCY_DAYS)]

    for i in range(start_idx, len(dates)):
        d = dates[i]

        # 1. Fill orders queued from the previous rebalance day, at today's open.
        for symbol, target_value in pending_buys.items():
            if symbol in positions or symbol not in open_w.columns:
                continue
            px = open_w.at[d, symbol]
            if pd.isna(px) or px <= 0:
                continue
            fill_price = px * (1 + config.SLIPPAGE_PCT)
            shares = int(target_value // (fill_price * (1 + config.COMMISSION_PCT)))
            if shares <= 0:
                continue
            cost = shares * fill_price * (1 + config.COMMISSION_PCT)
            if cost > cash:
                continue
            cash -= cost
            positions[symbol] = dict(shares=shares, entry_price=fill_price, entry_date=d, peak_price=fill_price)
            trade_log.append(dict(date=d, symbol=symbol, side="BUY", price=fill_price, shares=shares, value=cost, reason="SIGNAL"))
        pending_buys = {}

        # 2. Check exits for open positions (stop-loss / trailing stop-loss).
        for symbol in list(positions.keys()):
            if symbol not in low_w.columns:
                continue
            lo, hi, op = low_w.at[d, symbol], high_w.at[d, symbol], open_w.at[d, symbol]
            if pd.isna(lo):
                continue  # symbol didn't trade today; hold position
            pos = positions[symbol]
            if not pd.isna(hi):
                pos["peak_price"] = max(pos["peak_price"], hi)

            stop_price = pos["entry_price"] * (1 - config.STOP_LOSS_PCT)
            trail_price = pos["peak_price"] * (1 - config.TRAILING_STOP_LOSS_PCT)
            effective_stop = max(stop_price, trail_price)

            if lo <= effective_stop:
                exit_price = min(effective_stop, op) if not pd.isna(op) else effective_stop
                exit_price *= (1 - config.SLIPPAGE_PCT)
                proceeds = pos["shares"] * exit_price * (1 - config.COMMISSION_PCT)
                cash += proceeds
                reason = "TRAILING_STOP" if trail_price > stop_price else "STOP_LOSS"
                trade_log.append(dict(date=d, symbol=symbol, side="SELL", price=exit_price, shares=pos["shares"], value=proceeds, reason=reason))
                del positions[symbol]

        # 3. Mark to market.
        positions_value = 0.0
        for symbol, pos in positions.items():
            px = close_w.at[d, symbol] if symbol in close_w.columns else np.nan
            positions_value += pos["shares"] * (px if not pd.isna(px) else pos["entry_price"])
        equity = cash + positions_value
        equity_curve.append(dict(date=d, equity=equity, cash=cash, positions_value=positions_value, num_positions=len(positions)))

        # 4. Rebalance: queue new buys (filled tomorrow) to fill open slots.
        if (i - start_idx) % config.REBALANCE_FREQUENCY_DAYS == 0:
            open_slots = config.MAX_POSITIONS - len(positions)
            if open_slots > 0:
                window = cross_w.loc[last_rebalance_date:d]
                had_signal = window.any(axis=0)
                today_strength = strength_w.loc[d]
                today_close = close_w.loc[d]
                today_vol = vol_w.loc[d]

                eligible = had_signal.copy()
                eligible &= ~eligible.index.isin(positions.keys())
                eligible &= today_close >= config.MIN_PRICE
                eligible &= today_vol >= config.MIN_AVG_DAILY_VOLUME
                eligible &= today_close.notna()

                candidates = today_strength[eligible].sort_values(ascending=False)
                chosen = candidates.index[:open_slots].tolist()

                target_value = equity / config.MAX_POSITIONS
                for symbol in chosen:
                    pending_buys[symbol] = target_value
            last_rebalance_date = d

    equity_df = pd.DataFrame(equity_curve).set_index("date")
    trades_df = pd.DataFrame(trade_log)
    return equity_df, trades_df


def summarize(equity_df: pd.DataFrame, trades_df: pd.DataFrame) -> dict:
    equity = equity_df["equity"]
    daily_ret = equity.pct_change().dropna()

    total_return = equity.iloc[-1] / config.INITIAL_CAPITAL - 1
    years = (equity.index[-1] - equity.index[0]).days / 365.25
    cagr = (equity.iloc[-1] / config.INITIAL_CAPITAL) ** (1 / years) - 1 if years > 0 else float("nan")

    running_max = equity.cummax()
    drawdown = equity / running_max - 1
    max_drawdown = drawdown.min()

    sharpe = (daily_ret.mean() / daily_ret.std()) * np.sqrt(252) if daily_ret.std() > 0 else float("nan")

    num_trades = 0
    win_rate = float("nan")
    if not trades_df.empty:
        open_buy = {}
        wins = 0
        for _, row in trades_df.sort_values("date").iterrows():
            symbol = row["symbol"]
            if row["side"] == "BUY":
                open_buy[symbol] = row["value"]
            elif row["side"] == "SELL" and symbol in open_buy:
                pnl = row["value"] - open_buy.pop(symbol)
                num_trades += 1
                if pnl > 0:
                    wins += 1
        win_rate = (wins / num_trades * 100) if num_trades > 0 else float("nan")

    return dict(
        final_equity=equity.iloc[-1],
        total_return_pct=total_return * 100,
        cagr_pct=cagr * 100,
        max_drawdown_pct=max_drawdown * 100,
        sharpe_ratio=sharpe,
        num_round_trip_trades=num_trades,
        win_rate_pct=win_rate,
    )


def main():
    import os

    equity_df, trades_df = run_backtest()

    os.makedirs(config.OUTPUT_DIR, exist_ok=True)
    equity_path = os.path.join(config.OUTPUT_DIR, "equity_curve.csv")
    trades_path = os.path.join(config.OUTPUT_DIR, "trades.csv")
    equity_df.to_csv(equity_path)
    trades_df.to_csv(trades_path, index=False)

    stats = summarize(equity_df, trades_df)
    print("\n--- Backtest summary ---")
    for k, v in stats.items():
        print(f"{k}: {v:,.2f}" if isinstance(v, (int, float)) else f"{k}: {v}")
    print(f"\nEquity curve saved to {equity_path}")
    print(f"Trade log saved to {trades_path}")


if __name__ == "__main__":
    main()
