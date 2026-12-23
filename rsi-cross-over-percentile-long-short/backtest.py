import os
import pandas as pd
import numpy as np
from scipy.stats import percentileofscore
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
from config import (
    STOCK_UNIVERSE_CSV,
    OUTPUT_DIR,
    TIMEFRAME,
    PAPER_CAPITAL,
    BACKTEST_START,
    TOP_STOCKS,
    MAX_PERCENTILE,
    PRICE_LOOKUP_PARQUET,
    MIN_TRADE_CAPITAL,
    TARGET,
    STOPLOSS,
    SLIPPAGE_PCT,
    MAX_SIGNAL_PRICE_CHANGE_PCT,
    MRS_CSV,
)


def load_symbols():
    df = pd.read_csv(STOCK_UNIVERSE_CSV)
    return df["Symbol"].unique().tolist()


def load_all_stock_data(symbols):
    """Load processed 1H data for all symbols. Returns dict of symbol -> DataFrame."""
    stock_data = {}
    for symbol in symbols:
        path = os.path.join(OUTPUT_DIR, f"{symbol}.csv")
        if not os.path.exists(path):
            continue
        df = pd.read_csv(path, parse_dates=["date"])
        df = df.sort_values("date").reset_index(drop=True)
        stock_data[symbol] = df
    return stock_data


def build_signal_index(stock_data):
    """
    Build a dict: timestamp -> list of (symbol, close_price, price_change_pct)
    for all cross_up=TRUE signals.
    """
    signal_index = {}
    for symbol, df in stock_data.items():
        cross_up_rows = df[df["cross_up"] == True]
        for _, row in cross_up_rows.iterrows():
            ts = row["date"]
            if ts not in signal_index:
                signal_index[ts] = []
            signal_index[ts].append({
                "symbol": symbol,
                "close": row["close"],
                "price_change_pct": row["price_change_pct"],
            })
    return signal_index


class PriceLookup:
    """Fast price lookup using per-symbol Series indexed by date."""
    def __init__(self, data):
        self._data = data  # dict of symbol -> pd.Series(close, index=date)

    def get(self, key, default=None):
        symbol, ts = key
        series = self._data.get(symbol)
        if series is None:
            return default
        try:
            return series.at[ts]
        except KeyError:
            return default


def load_price_lookup():
    """Load pre-built price lookup from parquet."""
    df = pd.read_parquet(PRICE_LOOKUP_PARQUET)
    data = {}
    for symbol, group in df.groupby("symbol"):
        s = group.set_index("date")["close"]
        s = s[~s.index.duplicated(keep="last")]
        data[symbol] = s
    return PriceLookup(data)


def build_trading_calendar(stock_data, start_date):
    """Build sorted list of unique trading dates from all stocks."""
    all_dates = set()
    for df in stock_data.values():
        dates = df[df["date"] >= start_date]["date"].dt.date.unique()
        all_dates.update(dates)
    return sorted(all_dates)


def build_timeline(stock_data, start_date):
    """Build sorted list of unique hourly timestamps across all stocks."""
    all_ts = set()
    for df in stock_data.values():
        ts = df[df["date"] >= start_date]["date"].tolist()
        all_ts.update(ts)
    return sorted(all_ts)


def run_backtest():
    print("Loading symbols...")
    symbols = load_symbols()
    print(f"Loaded {len(symbols)} symbols")

    print(f"Loading stock data from {OUTPUT_DIR}/...")
    stock_data = load_all_stock_data(symbols)
    print(f"Loaded data for {len(stock_data)} stocks")

    start_date = pd.Timestamp(BACKTEST_START)

    print("Building signal index...")
    signal_index = build_signal_index(stock_data)

    print("Loading price lookup...")
    price_lookup = load_price_lookup()

    print("Loading MRS signal...")
    mrs_df = pd.read_csv(MRS_CSV, parse_dates=["date"])
    mrs_df = mrs_df.sort_values("date").set_index("date")
    mrs_series = mrs_df["equity_pct"]
    # Normalise timezone: strip tz so asof() always works against naive timeline timestamps
    if mrs_series.index.tz is not None:
        mrs_series.index = mrs_series.index.tz_localize(None)
    print(f"MRS loaded: {len(mrs_series)} rows | "
          f"equity_pct values: {sorted(mrs_series.unique().tolist())}")

    print("Building timeline...")
    timeline = build_timeline(stock_data, start_date)
    trading_calendar = build_trading_calendar(stock_data, start_date)
    print(f"Timeline: {len(timeline)} {TIMEFRAME} candles, {len(trading_calendar)} trading days")

    tf = TIMEFRAME.upper()
    _tf_hours = int(tf[:-1]) * 24 if tf.endswith("D") else int(tf[:-1])
    lookback = pd.Timedelta(hours=65 * _tf_hours)
    all_past_pct = []   # shared signal pool for percentile calculation
    pct_seen = set()    # prevent adding same signal to pool more than once

    # ── Account (MRS-driven position sizing) ─────────────────────────────────
    p_capital         = PAPER_CAPITAL
    p_long            = {}   # symbol -> position dict
    p_acted           = set()
    p_trades          = []
    p_equity          = []
    p_prev_equity_pct = 0    # MRS state: starts at 0% (no exposure)

    print(f"\nStarting backtest: {start_date.date()} | Timeframe: {TIMEFRAME} | "
          f"Capital: {PAPER_CAPITAL:,.0f} | "
          f"Max longs: {TOP_STOCKS} | "
          f"Target: {TARGET*100:.0f}% | SL: {STOPLOSS*100:.0f}% | Slip: {SLIPPAGE_PCT*100:.2f}%")
    print("-" * 80)

    def _days_held(entry_date, current_date):
        return sum(1 for d in trading_calendar if entry_date < d <= current_date)

    def _exit_price(symbol, t):
        p = price_lookup.get((symbol, t))
        return p if p is not None else stock_data[symbol]["close"].iloc[-1]

    def _long_unreal(holdings, t):
        """Mark-to-market value of open long positions."""
        total = 0
        for s, pos in holdings.items():
            p = price_lookup.get((s, t))
            total += pos["shares"] * p if p is not None else pos["allocated"]
        return total

    def _try_exit_long(positions, capital, trades_list, t, current_date,
                       prev_mrs=None, curr_mrs=None):
        """Exit long positions that hit target or stoploss."""
        for sym in list(positions.keys()):
            pos = positions[sym]
            ep = price_lookup.get((sym, t))
            if ep is None:
                continue

            target_hit = ep >= pos["entry_price"] * (1 + TARGET)
            sl_hit     = ep <= pos["entry_price"] * (1 - STOPLOSS)

            if not (target_hit or sl_hit):
                continue

            ep_eff  = ep * (1 - SLIPPAGE_PCT)
            pnl     = (ep_eff - pos["entry_price"]) * pos["shares"]
            pnl_pct = (ep_eff / pos["entry_price"] - 1) * 100
            exit_reason = "target" if target_hit else "stoploss"

            capital += pos["shares"] * ep_eff
            trades_list.append({
                "symbol": sym, "side": "long",
                "entry_date": pos["entry_ts"], "entry_price": pos["entry_price"],
                "exit_date": t, "exit_price": round(ep_eff, 4),
                "shares": pos["shares"], "allocated": pos["allocated"],
                "pnl": round(pnl, 2), "pnl_pct": round(pnl_pct, 2),
                "current_trade_holding_days": _days_held(pos["entry_date"], current_date),
                "signal_percentile": pos.get("signal_percentile"),
                "signal_price_change_pct": pos.get("signal_price_change_pct"),
                "exit_reason": exit_reason,
                "entry_mrs_pct": pos.get("entry_mrs_pct"),
                "prev_mrs_pct":  prev_mrs,
                "curr_mrs_pct":  curr_mrs,
            })
            del positions[sym]
        return capital

    for t in timeline:
        current_date = t.date()

        # ── PAPER: MRS regime detection (must be first — values needed by exits) ──
        t_naive = t.tz_localize(None) if t.tzinfo is not None else t
        _mrs_val = mrs_series.asof(t_naive)
        curr_equity_pct = int(_mrs_val) if not pd.isna(_mrs_val) else p_prev_equity_pct

        # ── Long exits (target / stoploss) ────────────────────────────────────
        p_capital = _try_exit_long(p_long, p_capital, p_trades, t, current_date,
                                   prev_mrs=p_prev_equity_pct, curr_mrs=curr_equity_pct)

        # ── PAPER: MRS downgrade → partial-exit every open position ───────────
        # Runs before signal processing so it executes even on no-signal candles
        if curr_equity_pct < p_prev_equity_pct:
            exit_fraction = (p_prev_equity_pct - curr_equity_pct) / 100
            for sym in list(p_long.keys()):
                pos = p_long[sym]
                ep = price_lookup.get((sym, t))
                if ep is None:
                    continue
                ep_eff = ep * (1 - SLIPPAGE_PCT)

                # If remaining value after partial exit is below floor → full exit
                remaining_after  = pos["shares"] * (1 - exit_fraction)
                remaining_value  = remaining_after * ep_eff
                if remaining_value < MIN_TRADE_CAPITAL:
                    shares_to_exit = pos["shares"]
                    exit_reason    = "mrs_downgrade_full"
                else:
                    shares_to_exit = pos["shares"] * exit_fraction
                    exit_reason    = "mrs_downgrade"

                pnl     = (ep_eff - pos["entry_price"]) * shares_to_exit
                pnl_pct = (ep_eff / pos["entry_price"] - 1) * 100
                p_capital += shares_to_exit * ep_eff

                p_trades.append({
                    "symbol": sym, "side": "long",
                    "entry_date": pos["entry_ts"], "entry_price": pos["entry_price"],
                    "exit_date": t, "exit_price": round(ep_eff, 4),
                    "shares": round(shares_to_exit, 6),
                    "allocated": round(shares_to_exit * pos["entry_price"], 2),
                    "pnl": round(pnl, 2), "pnl_pct": round(pnl_pct, 2),
                    "current_trade_holding_days": _days_held(pos["entry_date"], current_date),
                    "signal_percentile": pos.get("signal_percentile"),
                    "signal_price_change_pct": pos.get("signal_price_change_pct"),
                    "exit_reason": exit_reason,
                    "entry_mrs_pct": pos.get("entry_mrs_pct"),
                    "prev_mrs_pct":  p_prev_equity_pct,
                    "curr_mrs_pct":  curr_equity_pct,
                })

                if exit_reason == "mrs_downgrade_full":
                    del p_long[sym]
                else:
                    p_long[sym]["shares"]    -= shares_to_exit
                    p_long[sym]["allocated"]  = p_long[sym]["shares"] * pos["entry_price"]

        # ── SIGNALS: build & score candidates (shared) ────────────────────────
        window_start = t - lookback
        all_cands = []
        for sig_ts, sigs in signal_index.items():
            if window_start <= sig_ts <= t:
                for sig in sigs:
                    if pd.isna(sig["price_change_pct"]):
                        continue
                    all_cands.append({"symbol": sig["symbol"], "signal_ts": sig_ts,
                        "entry_price": sig["close"], "price_change_pct": sig["price_change_pct"]})

        if not all_cands:
            p_prev_equity_pct = curr_equity_pct
            p_equity.append({"date": t, "portfolio_value": round(p_capital + _long_unreal(p_long, t), 2)})
            continue

        # Compute percentile for all candidates
        for cand in all_cands:
            cand["price_change_percentile"] = (
                percentileofscore(all_past_pct, cand["price_change_pct"])
                if all_past_pct else 50.0
            )

        # Add each signal to pool only once (prevent inflation from 65h lookback)
        for cand in all_cands:
            key = (cand["symbol"], cand["signal_ts"])
            if key not in pct_seen:
                all_past_pct.append(cand["price_change_pct"])
                pct_seen.add(key)

        long_cands = sorted(
            [c for c in all_cands
             if c["price_change_percentile"] >= MAX_PERCENTILE
             and c["price_change_pct"] <= MAX_SIGNAL_PRICE_CHANGE_PCT],
            key=lambda x: x["price_change_percentile"], reverse=True)

        # ── PAPER: refresh holding clock for already-held symbols ─────────────
        # Always runs regardless of regime direction
        for cand in long_cands:
            sym, key = cand["symbol"], (cand["symbol"], cand["signal_ts"])
            if key in p_acted:
                continue
            if sym in p_long:
                p_long[sym]["entry_date"] = cand["signal_ts"].date()
                p_long[sym]["entry_ts"]   = cand["signal_ts"]
                p_acted.add(key)

        # ── PAPER: MRS upgrade → open new positions ───────────────────────────
        # Only fires when regime moves UP; same or down regime = no new entries
        if curr_equity_pct > p_prev_equity_pct:
            available_slots = TOP_STOCKS - len(p_long)
            if available_slots > 0 and p_capital > 0:
                p_new_cands = []
                for cand in long_cands:
                    sym, key = cand["symbol"], (cand["symbol"], cand["signal_ts"])
                    if key in p_acted:
                        continue
                    if sym in p_long:
                        continue
                    if len(p_new_cands) >= available_slots:
                        break
                    p_new_cands.append(cand)

                if p_new_cands:
                    # Deploy equity_pct% of free cash, split equally across ALL available slots
                    # (not just qualifying candidates) — each slot gets a fixed proportional slice
                    effective_cash = p_capital * (curr_equity_pct / 100)
                    per_trade      = effective_cash / available_slots
                    for cand in p_new_cands:
                        sym, key        = cand["symbol"], (cand["symbol"], cand["signal_ts"])
                        entry_price_eff = cand["entry_price"] * (1 + SLIPPAGE_PCT)
                        p_long[sym] = {
                            "entry_price": entry_price_eff,
                            "entry_ts":    cand["signal_ts"],
                            "entry_date":  cand["signal_ts"].date(),
                            "shares":      per_trade / entry_price_eff,
                            "allocated":   per_trade,
                            "signal_percentile":      round(cand["price_change_percentile"], 2),
                            "signal_price_change_pct": round(cand["price_change_pct"], 2),
                            "entry_mrs_pct": curr_equity_pct,
                        }
                        p_capital -= per_trade
                        p_acted.add(key)

        # Advance MRS state for next candle
        p_prev_equity_pct = curr_equity_pct

        # ── EQUITY ────────────────────────────────────────────────────────────
        p_equity.append({"date": t, "portfolio_value": round(p_capital + _long_unreal(p_long, t), 2)})

    # ── FORCE-CLOSE both accounts ──────────────────────────────────────────────
    last_ts = timeline[-1]

    for sym, pos in list(p_long.items()):
        ep     = _exit_price(sym, last_ts)
        ep_eff = ep * (1 - SLIPPAGE_PCT)
        pnl    = (ep_eff - pos["entry_price"]) * pos["shares"]
        p_capital += pos["shares"] * ep_eff
        p_trades.append({"symbol": sym, "side": "long", "entry_date": pos["entry_ts"],
            "entry_price": pos["entry_price"], "exit_date": last_ts, "exit_price": round(ep_eff, 4),
            "shares": pos["shares"], "allocated": pos["allocated"],
            "pnl": round(pnl, 2), "pnl_pct": round((ep_eff / pos["entry_price"] - 1) * 100, 2),
            "current_trade_holding_days": "open",
            "signal_percentile": pos.get("signal_percentile"),
            "signal_price_change_pct": pos.get("signal_price_change_pct"),
            "exit_reason": "forced",
            "entry_mrs_pct": pos.get("entry_mrs_pct"),
            "prev_mrs_pct":  p_prev_equity_pct,
            "curr_mrs_pct":  p_prev_equity_pct,
        })

    print()
    print(f"Total trades: {len(p_trades)} (all long)")
    return p_trades, p_equity


def generate_report(trades, equity_curve, initial_capital, report_dir="backtest_reports"):
    """Generate comprehensive backtest report."""
    trades_df = pd.DataFrame(trades)
    equity_df = pd.DataFrame(equity_curve)

    if trades_df.empty:
        print("No trades were executed.")
        return

    os.makedirs(report_dir, exist_ok=True)
    trades_df.to_csv(os.path.join(report_dir, "backtest_trades.csv"), index=False)
    equity_df.to_csv(os.path.join(report_dir, "backtest_equity.csv"), index=False)

    # --- Metrics ---
    closed_trades = trades_df[trades_df["current_trade_holding_days"] != "open"].copy()
    closed_trades["pnl"] = closed_trades["pnl"].astype(float)
    closed_trades["pnl_pct"] = closed_trades["pnl_pct"].astype(float)

    total_trades = len(closed_trades)
    winners = closed_trades[closed_trades["pnl"] > 0]
    losers = closed_trades[closed_trades["pnl"] <= 0]
    win_rate = len(winners) / total_trades * 100 if total_trades > 0 else 0

    total_pnl = closed_trades["pnl"].sum()
    avg_pnl_pct = closed_trades["pnl_pct"].mean()
    avg_win_pct = winners["pnl_pct"].mean() if len(winners) > 0 else 0
    avg_loss_pct = losers["pnl_pct"].mean() if len(losers) > 0 else 0
    max_win_pct = closed_trades["pnl_pct"].max()
    max_loss_pct = closed_trades["pnl_pct"].min()

    # Portfolio returns
    start_value = initial_capital
    end_value = equity_df["portfolio_value"].iloc[-1]
    total_return_pct = ((end_value / start_value) - 1) * 100

    # CAGR
    start_dt = equity_df["date"].iloc[0]
    end_dt = equity_df["date"].iloc[-1]
    years = (pd.Timestamp(end_dt) - pd.Timestamp(start_dt)).days / 365.25
    cagr = ((end_value / start_value) ** (1 / years) - 1) * 100 if years > 0 else 0

    # Max Drawdown
    equity_df["peak"] = equity_df["portfolio_value"].cummax()
    equity_df["drawdown"] = (equity_df["portfolio_value"] - equity_df["peak"]) / equity_df["peak"] * 100
    max_drawdown = equity_df["drawdown"].min()

    # Daily returns for Sharpe
    daily_equity = equity_df.copy()
    daily_equity["trade_date"] = pd.to_datetime(daily_equity["date"]).dt.date
    daily_equity = daily_equity.groupby("trade_date")["portfolio_value"].last().reset_index()
    daily_equity["daily_return"] = daily_equity["portfolio_value"].pct_change()
    sharpe = (daily_equity["daily_return"].mean() / daily_equity["daily_return"].std()
              * np.sqrt(252)) if daily_equity["daily_return"].std() > 0 else 0

    # Profit Factor
    gross_profit = winners["pnl"].sum() if len(winners) > 0 else 0
    gross_loss = abs(losers["pnl"].sum()) if len(losers) > 0 else 0
    profit_factor = gross_profit / gross_loss if gross_loss > 0 else float("inf")

    # Monthly returns
    monthly_equity = equity_df.copy()
    monthly_equity["month"] = pd.to_datetime(monthly_equity["date"]).dt.to_period("M")
    monthly_returns = monthly_equity.groupby("month")["portfolio_value"].last().pct_change() * 100
    positive_months = (monthly_returns > 0).sum()
    total_months = len(monthly_returns.dropna())

    open_trades = trades_df[trades_df["current_trade_holding_days"] == "open"]

    # Exit reason breakdown
    if "exit_reason" in closed_trades.columns:
        target_exits    = (closed_trades["exit_reason"] == "target").sum()
        sl_exits        = (closed_trades["exit_reason"] == "stoploss").sum()
        mrs_partial_exits = (closed_trades["exit_reason"] == "mrs_downgrade").sum()
        mrs_full_exits    = (closed_trades["exit_reason"] == "mrs_downgrade_full").sum()
    else:
        target_exits = sl_exits = mrs_partial_exits = mrs_full_exits = 0

    # Build report text
    lines = []
    lines.append("=" * 80)
    lines.append("                         BACKTEST REPORT  (LONG ONLY)")
    lines.append("=" * 80)
    lines.append(f"  Period            : {pd.Timestamp(start_dt).date()} to {pd.Timestamp(end_dt).date()} ({years:.1f} years)")
    lines.append(f"  Initial Capital   : {start_value:>15,.0f}")
    lines.append(f"  Final Value       : {end_value:>15,.0f}")
    lines.append(f"  Total Return      : {total_return_pct:>14.2f}%")
    lines.append(f"  CAGR              : {cagr:>14.2f}%")
    lines.append(f"  Max Drawdown      : {max_drawdown:>14.2f}%")
    lines.append(f"  Sharpe Ratio      : {sharpe:>14.2f}")
    lines.append(f"  Profit Factor     : {profit_factor:>14.2f}")
    lines.append("-" * 80)
    lines.append(f"  Total Trades      : {total_trades:>10}")
    lines.append(f"  Winners           : {len(winners):>10}  ({win_rate:.1f}%)")
    lines.append(f"  Losers            : {len(losers):>10}  ({100-win_rate:.1f}%)")
    lines.append(f"  Open Positions    : {len(open_trades):>10}")
    lines.append("-" * 80)
    lines.append(f"  Total PnL         : {total_pnl:>15,.0f}")
    lines.append(f"  Avg Trade PnL %   : {avg_pnl_pct:>14.2f}%")
    lines.append(f"  Avg Winner %      : {avg_win_pct:>14.2f}%")
    lines.append(f"  Avg Loser %       : {avg_loss_pct:>14.2f}%")
    lines.append(f"  Best Trade %      : {max_win_pct:>14.2f}%")
    lines.append(f"  Worst Trade %     : {max_loss_pct:>14.2f}%")
    lines.append("-" * 80)
    lines.append(f"  Positive Months   : {positive_months}/{total_months}")
    lines.append(f"  Gross Profit      : {gross_profit:>15,.0f}")
    lines.append(f"  Gross Loss        : {gross_loss:>15,.0f}")
    lines.append("-" * 80)
    lines.append(f"  Exit: Target hits : {target_exits:>10}")
    lines.append(f"  Exit: Stop losses : {sl_exits:>10}")
    lines.append(f"  Exit: MRS partial : {mrs_partial_exits:>10}")
    lines.append(f"  Exit: MRS full    : {mrs_full_exits:>10}")
    lines.append("=" * 80)

    if total_trades > 0:
        lines.append("\n--- Top 10 Best Trades ---")
        best = closed_trades.nlargest(10, "pnl_pct")[["symbol", "entry_date", "exit_date", "entry_price", "exit_price", "pnl_pct", "pnl", "exit_reason"]]
        lines.append(best.to_string(index=False))

        lines.append("\n--- Top 10 Worst Trades ---")
        worst = closed_trades.nsmallest(10, "pnl_pct")[["symbol", "entry_date", "exit_date", "entry_price", "exit_price", "pnl_pct", "pnl", "exit_reason"]]
        lines.append(worst.to_string(index=False))

    if total_trades > 0:
        lines.append("\n--- Most Traded Symbols ---")
        symbol_counts = closed_trades["symbol"].value_counts().head(10)
        for sym, count in symbol_counts.items():
            sym_trades = closed_trades[closed_trades["symbol"] == sym]
            sym_pnl = sym_trades["pnl"].sum()
            lines.append(f"  {sym:<15} {count:>3} trades  PnL: {sym_pnl:>12,.0f}")

    report_text = "\n".join(lines)

    print("\n" + report_text)

    report_path = os.path.join(report_dir, "backtest_summary.txt")
    with open(report_path, "w") as f:
        f.write(report_text)

    print(f"\nAll reports saved to: {report_dir}/")
    print(f"  - backtest_summary.txt")
    print(f"  - backtest_trades.csv")
    print(f"  - backtest_equity.csv")
    print(f"  - backtest_report.pdf")

    plot_backtest_pdf(equity_df, closed_trades, daily_equity, monthly_returns, report_dir, {
        "period": f"{pd.Timestamp(start_dt).date()} to {pd.Timestamp(end_dt).date()}",
        "years": years,
        "start_value": start_value,
        "end_value": end_value,
        "total_return_pct": total_return_pct,
        "cagr": cagr,
        "max_drawdown": max_drawdown,
        "max_drawdown_abs": (equity_df["peak"] - equity_df["portfolio_value"]).max(),
        "sharpe": sharpe,
        "profit_factor": profit_factor,
        "total_trades": total_trades,
        "win_rate": win_rate,
        "total_pnl": total_pnl,
        "avg_pnl_pct": avg_pnl_pct,
        "avg_win": winners["pnl"].mean() if len(winners) > 0 else 0,
        "avg_loss": losers["pnl"].mean() if len(losers) > 0 else 0,
        "avg_win_pct": avg_win_pct,
        "avg_loss_pct": avg_loss_pct,
        "max_win": closed_trades["pnl"].max() if total_trades > 0 else 0,
        "max_loss": closed_trades["pnl"].min() if total_trades > 0 else 0,
        "winners": len(winners),
        "losers": len(losers),
        "open_positions": len(open_trades),
        "positive_months": positive_months,
        "total_months": total_months,
        "gross_profit": gross_profit,
        "gross_loss": gross_loss,
        "target_exits": target_exits,
        "sl_exits": sl_exits,
        "mrs_partial_exits": mrs_partial_exits,
        "mrs_full_exits": mrs_full_exits,
    })


def _fmt_inr(val):
    """Format number as INR string with commas."""
    sign = "-" if val < 0 else ""
    val = abs(val)
    if val >= 1e7:
        return f"{sign}₹{val/1e7:.2f}Cr"
    if val >= 1e5:
        return f"{sign}₹{val/1e5:.2f}L"
    return f"{sign}₹{val:,.0f}"


def plot_backtest_pdf(equity_df, closed_trades, daily_equity, monthly_returns, report_dir, metrics):
    """Generate multi-page PDF backtest report."""
    from matplotlib.backends.backend_pdf import PdfPages

    pdf_path = os.path.join(report_dir, "backtest_report.pdf")
    HEADER_COLOR = "#2F3640"
    HEADER_TEXT = "white"

    with PdfPages(pdf_path) as pdf:

        # ===== PAGE 1: Backtest Summary Table =====
        fig, ax = plt.subplots(figsize=(11, 8.5))
        ax.axis("off")
        ax.set_title("Backtest Summary (Long Only)", fontsize=22, fontweight="bold", pad=30)

        summary_data = [
            ["Initial Capital", f"₹{metrics['start_value']:,.0f}"],
            ["Final Equity", f"₹{metrics['end_value']:,.0f}"],
            ["Total Return", f"{metrics['total_return_pct']:.2f}%"],
            ["CAGR", f"{metrics['cagr']:.2f}%"],
            ["Sharpe Ratio", f"{metrics['sharpe']:.2f}"],
            ["Max Drawdown (%)", f"{metrics['max_drawdown']:.2f}%"],
            ["Max Drawdown (₹)", f"₹{metrics['max_drawdown_abs']:,.0f}"],
            ["Total Trades", f"{metrics['total_trades']}"],
            ["Win Rate", f"{metrics['win_rate']:.1f}%"],
            ["Profit Factor", f"{metrics['profit_factor']:.2f}"],
            ["Total PnL", f"₹{metrics['total_pnl']:,.0f}"],
            ["Avg PnL/Trade", f"₹{metrics['total_pnl']/metrics['total_trades']:,.0f}" if metrics['total_trades'] > 0 else "₹0"],
            ["Avg Win", f"₹{metrics['avg_win']:,.0f}"],
            ["Avg Loss", f"₹{metrics['avg_loss']:,.0f}"],
            ["Max Win", f"₹{metrics['max_win']:,.0f}"],
            ["Max Loss", f"₹{metrics['max_loss']:,.0f}"],
            ["Winners / Losers", f"{metrics['winners']} / {metrics['losers']}"],
            ["Positive Months", f"{metrics['positive_months']}/{metrics['total_months']}"],
            ["Target / SL exits", f"{metrics['target_exits']} / {metrics['sl_exits']}"],
            ["MRS partial / full exits", f"{metrics['mrs_partial_exits']} / {metrics['mrs_full_exits']}"],
        ]

        table = ax.table(
            cellText=summary_data,
            colLabels=["Metric", "Value"],
            cellLoc="center",
            loc="center",
            colWidths=[0.4, 0.35],
        )
        table.auto_set_font_size(False)
        table.set_fontsize(11)
        table.scale(1, 1.6)

        for j in range(2):
            cell = table[0, j]
            cell.set_facecolor(HEADER_COLOR)
            cell.set_text_props(color=HEADER_TEXT, fontweight="bold", fontsize=12)
            cell.set_edgecolor("white")

        for i in range(1, len(summary_data) + 1):
            for j in range(2):
                cell = table[i, j]
                cell.set_facecolor("#F8F9FA" if i % 2 == 0 else "white")
                cell.set_edgecolor("#DEE2E6")
                if j == 0:
                    cell.set_text_props(fontweight="bold")

        plt.tight_layout()
        pdf.savefig(fig, facecolor="white")
        plt.close(fig)

        # ===== PAGE 2: Equity Curve + Drawdown =====
        fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(14, 9), height_ratios=[3, 1],
                                        gridspec_kw={"hspace": 0.15})

        daily_eq = equity_df.copy()
        daily_eq["date"] = pd.to_datetime(daily_eq["date"])
        daily_eq["trade_date"] = daily_eq["date"].dt.date
        daily_eq = daily_eq.groupby("trade_date")["portfolio_value"].last().reset_index()
        daily_eq["trade_date"] = pd.to_datetime(daily_eq["trade_date"])

        ax1.plot(daily_eq["trade_date"], daily_eq["portfolio_value"], color="#2196F3", linewidth=1)
        ax1.axhline(y=metrics["start_value"], color="gray", linestyle="--", alpha=0.5, label="Initial Capital")
        ax1.fill_between(daily_eq["trade_date"], metrics["start_value"], daily_eq["portfolio_value"],
                         where=daily_eq["portfolio_value"] >= metrics["start_value"], alpha=0.1, color="#2196F3")
        ax1.fill_between(daily_eq["trade_date"], metrics["start_value"], daily_eq["portfolio_value"],
                         where=daily_eq["portfolio_value"] < metrics["start_value"], alpha=0.1, color="#2196F3")
        ax1.set_title("Equity Curve", fontsize=16, fontweight="bold")
        ax1.set_ylabel("Equity (₹)", fontsize=12)
        ax1.legend(loc="upper left", fontsize=10)
        ax1.yaxis.set_major_formatter(plt.FuncFormatter(
            lambda x, _: f'₹{x/1e7:.2f}Cr'))
        ax1.grid(True, alpha=0.3)

        peak = daily_eq["portfolio_value"].cummax()
        dd = (daily_eq["portfolio_value"] - peak) / peak * 100
        ax2.fill_between(daily_eq["trade_date"], dd, 0, color="red", alpha=0.35)
        ax2.plot(daily_eq["trade_date"], dd, color="darkred", linewidth=0.7)
        ax2.set_title("Drawdown (%)", fontsize=14, fontweight="bold")
        ax2.set_ylabel("Drawdown %", fontsize=11)
        ax2.grid(True, alpha=0.3)

        for a in [ax1, ax2]:
            a.xaxis.set_major_formatter(mdates.DateFormatter('%Y-%m'))
            a.tick_params(axis='x', rotation=0)

        plt.tight_layout()
        pdf.savefig(fig, facecolor="white")
        plt.close(fig)

        # ===== PAGE 3: Monthly Returns Heatmap =====
        fig, ax = plt.subplots(figsize=(14, 6))

        mr = monthly_returns.dropna()
        mr_df = pd.DataFrame({
            "year": [p.year for p in mr.index],
            "month": [p.month for p in mr.index],
            "return": mr.values,
        })
        pivot = mr_df.pivot(index="year", columns="month", values="return")
        pivot = pivot.reindex(columns=range(1, 13))

        import matplotlib.colors as mcolors
        cmap = mcolors.LinearSegmentedColormap.from_list(
            "rg", ["#D32F2F", "#FFCDD2", "#FFF9C4", "#C8E6C9", "#2E7D32"], N=256)
        vmax = max(abs(pivot.min().min()), abs(pivot.max().max()), 10)

        im = ax.imshow(pivot.values, cmap=cmap, aspect="auto", vmin=-vmax, vmax=vmax)

        ax.set_yticks(range(len(pivot.index)))
        ax.set_yticklabels(pivot.index, fontsize=12)
        month_labels = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
                        "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
        ax.set_xticks(range(12))
        ax.set_xticklabels(month_labels, fontsize=11)
        ax.xaxis.set_ticks_position("bottom")

        for i in range(pivot.shape[0]):
            for j in range(pivot.shape[1]):
                val = pivot.values[i, j]
                if not np.isnan(val):
                    ax.text(j, i, f"{val:.1f}%", ha="center", va="center",
                            fontsize=10, fontweight="bold",
                            color="white" if abs(val) > vmax * 0.6 else "black")

        ax.set_title("Monthly Returns Heatmap (%)", fontsize=16, fontweight="bold", pad=15)
        cbar = plt.colorbar(im, ax=ax, shrink=0.8, pad=0.02)
        cbar.set_label("Return %", fontsize=11)

        plt.tight_layout()
        pdf.savefig(fig, facecolor="white")
        plt.close(fig)

        # ===== PAGE 4: PnL Distribution + Rolling Win Rate =====
        fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(14, 6))

        pnl_vals = closed_trades["pnl"]
        ax1.hist(pnl_vals, bins=50, color="#2196F3", edgecolor="white", alpha=0.85)
        ax1.axvline(x=0, color="darkred", linewidth=1, linestyle="--")
        mean_pnl = pnl_vals.mean()
        ax1.axvline(x=mean_pnl, color="green", linewidth=1.5, linestyle="--",
                     label=f'Mean: ₹{mean_pnl:,.0f}')
        ax1.set_title("PnL Distribution (All Trades)", fontsize=14, fontweight="bold")
        ax1.set_xlabel("PnL (₹)", fontsize=11)
        ax1.set_ylabel("Count", fontsize=11)
        ax1.legend(fontsize=10)
        ax1.grid(True, alpha=0.3)

        closed_sorted = closed_trades.sort_values("exit_date").copy()
        closed_sorted["is_win"] = (closed_sorted["pnl"] > 0).astype(int)
        closed_sorted["rolling_wr"] = closed_sorted["is_win"].rolling(20, min_periods=1).mean() * 100
        closed_sorted["exit_date"] = pd.to_datetime(closed_sorted["exit_date"])
        ax2.plot(closed_sorted["exit_date"], closed_sorted["rolling_wr"], color="#FF9800", linewidth=1.2)
        ax2.axhline(y=50, color="gray", linestyle="--", alpha=0.5)
        ax2.fill_between(closed_sorted["exit_date"], 50, closed_sorted["rolling_wr"],
                         where=closed_sorted["rolling_wr"] >= 50, alpha=0.15, color="green")
        ax2.fill_between(closed_sorted["exit_date"], 50, closed_sorted["rolling_wr"],
                         where=closed_sorted["rolling_wr"] < 50, alpha=0.15, color="red")
        ax2.set_title("Rolling Win Rate (20-trade)", fontsize=14, fontweight="bold")
        ax2.set_ylabel("Win Rate %", fontsize=11)
        ax2.set_ylim(0, 100)
        ax2.xaxis.set_major_formatter(mdates.DateFormatter('%Y-%m'))
        ax2.grid(True, alpha=0.3)

        plt.tight_layout()
        pdf.savefig(fig, facecolor="white")
        plt.close(fig)

        # ===== PAGE 5: Cumulative PnL + Top Winners/Losers =====
        fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(14, 6))

        closed_sorted2 = closed_trades.sort_values("exit_date").copy()
        closed_sorted2["cum_pnl"] = closed_sorted2["pnl"].cumsum()
        ax1.plot(range(1, len(closed_sorted2) + 1), closed_sorted2["cum_pnl"].values,
                 color="#2196F3", linewidth=1.2)
        ax1.axhline(y=0, color="gray", linestyle="--", alpha=0.5)
        ax1.fill_between(range(1, len(closed_sorted2) + 1), 0, closed_sorted2["cum_pnl"].values,
                         where=closed_sorted2["cum_pnl"].values >= 0, alpha=0.15, color="green")
        ax1.fill_between(range(1, len(closed_sorted2) + 1), 0, closed_sorted2["cum_pnl"].values,
                         where=closed_sorted2["cum_pnl"].values < 0, alpha=0.15, color="red")
        ax1.set_title("Cumulative PnL", fontsize=14, fontweight="bold")
        ax1.set_xlabel("Trade #", fontsize=11)
        ax1.set_ylabel("Cumulative PnL (₹)", fontsize=11)
        ax1.yaxis.set_major_formatter(plt.FuncFormatter(
            lambda x, _: f'{x/1e5:.0f}L' if abs(x) >= 1e5 else f'{x:,.0f}'))
        ax1.grid(True, alpha=0.3)

        stock_pnl = closed_trades.groupby("symbol")["pnl"].sum().sort_values()
        top_losers = stock_pnl.head(5)
        top_winners = stock_pnl.tail(5)
        combined = pd.concat([top_losers, top_winners])
        colors = ["#F44336" if v < 0 else "#4CAF50" for v in combined.values]
        bars = ax2.barh(range(len(combined)), combined.values, color=colors, edgecolor="white")
        ax2.set_yticks(range(len(combined)))
        ax2.set_yticklabels(combined.index, fontsize=9)
        ax2.set_title("Top Stocks by Total PnL", fontsize=14, fontweight="bold")
        ax2.set_xlabel("Total PnL (₹)", fontsize=11)
        ax2.axvline(x=0, color="black", linewidth=0.5)
        ax2.grid(True, alpha=0.3, axis="x")

        for bar, val in zip(bars, combined.values):
            ax2.text(bar.get_width() + (abs(combined.values).max() * 0.02 * (1 if val >= 0 else -1)),
                     bar.get_y() + bar.get_height() / 2,
                     _fmt_inr(val), va="center", fontsize=8,
                     ha="left" if val >= 0 else "right")

        plt.tight_layout()
        pdf.savefig(fig, facecolor="white")
        plt.close(fig)

    print(f"PDF report saved to: {pdf_path}")


if __name__ == "__main__":
    trades, equity = run_backtest()
    generate_report(trades, equity, PAPER_CAPITAL, report_dir="backtest_reports")
