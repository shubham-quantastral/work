import os
import logging
import pandas as pd
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.gridspec import GridSpec
from config import (
    OUTPUT_DIR_1H, STOCK_UNIVERSE_CSV, INITIAL_CAPITAL, BACKTEST_START,
    TOP_STOCKS, REBALANCE_DAYS,
    BUCKET1_CAPITAL_PCT, BUCKET1_RSI200_MIN, BUCKET1_RSI200_MAX, BUCKET1_RSI200_SLOPE_MIN,
    BUCKET2_CAPITAL_PCT, BUCKET2_RSI200_MIN, BUCKET2_RSI200_MAX,
    TARGET_ATR_MULTIPLE, STOPLOSS_ATR_MULTIPLE, SLIPPAGE_PCT,
)

REPORT_DIR = "backtest_reports"

# ── Logging setup ──────────────────────────────────────────────────────────
os.makedirs(REPORT_DIR, exist_ok=True)
logger = logging.getLogger("backtest")
logger.setLevel(logging.DEBUG)

fh = logging.FileHandler(os.path.join(REPORT_DIR, "backtest.log"), mode="w")
fh.setLevel(logging.DEBUG)
fh.setFormatter(logging.Formatter("%(asctime)s | %(levelname)-7s | %(message)s", datefmt="%Y-%m-%d %H:%M"))

ch = logging.StreamHandler()
ch.setLevel(logging.INFO)
ch.setFormatter(logging.Formatter("%(message)s"))

logger.addHandler(fh)
logger.addHandler(ch)


# ── Slippage helpers ───────────────────────────────────────────────────────
def apply_buy_slippage(price):
    return price * (1 + SLIPPAGE_PCT)


def apply_sell_slippage(price):
    return price * (1 - SLIPPAGE_PCT)


# ── Data loading ───────────────────────────────────────────────────────────
def load_all_stocks():
    symbols = pd.read_csv(STOCK_UNIVERSE_CSV)["Symbol"].unique().tolist()
    frames = []
    loaded = 0
    for symbol in symbols:
        path = os.path.join(OUTPUT_DIR_1H, f"{symbol}.csv")
        if not os.path.exists(path):
            continue
        df = pd.read_csv(path, parse_dates=["date"])
        df["symbol"] = symbol
        frames.append(df)
        loaded += 1
    combined = pd.concat(frames, ignore_index=True)
    combined = combined.sort_values("date").reset_index(drop=True)
    logger.info(f"Loaded {loaded} stocks, {len(combined):,} total rows")
    return combined


def get_rebalance_dates(dates):
    unique_dates = sorted(dates.dt.date.unique())
    return unique_dates[::REBALANCE_DAYS]


# ── Stock selection ────────────────────────────────────────────────────────
def select_bucket1_stocks(snapshot):
    b1 = snapshot[
        (snapshot["200MA"].notna()) & (snapshot["50MA"].notna()) & (snapshot["ATR_14"].notna()) & (snapshot["VOL_10H"].notna()) &
        (snapshot["close"] > snapshot["200MA"]) & (snapshot["close"] < snapshot["50MA"]) &
        (snapshot["RSI_200MA"] > BUCKET1_RSI200_MIN) & (snapshot["RSI_200MA"] < BUCKET1_RSI200_MAX) &
        (snapshot["RSI_200MA_SLOPE"] >= BUCKET1_RSI200_SLOPE_MIN) &
        (snapshot["RSI_21"] > snapshot["RSI_200MA"])
    ].copy()
    return b1.sort_values("DIST_CLOSE_200MA", ascending=True)


def select_bucket2_stocks(snapshot):
    b2 = snapshot[
        (snapshot["200MA"].notna()) & (snapshot["50MA"].notna()) & (snapshot["ATR_14"].notna()) & (snapshot["VOL_10H"].notna()) &
        (snapshot["close"] > snapshot["50MA"]) & (snapshot["50MA"] > snapshot["200MA"]) &
        (snapshot["RSI_200MA"] > BUCKET2_RSI200_MIN) & (snapshot["RSI_200MA"] < BUCKET2_RSI200_MAX) &
        (snapshot["RSI_200MA_SLOPE"] > 0) &
        (snapshot["RSI_21"] > snapshot["RSI_200MA"])
    ].copy()
    return b2.sort_values("RSI_200MA", ascending=True)


# ── Allocation ─────────────────────────────────────────────────────────────
def allocate_by_volatility(stocks_df, capital):
    if stocks_df.empty:
        return {}
    # Higher VOL_10H → lower allocation (inverse volatility weighting)
    vol = stocks_df["VOL_10H"].replace(0, np.nan).fillna(stocks_df["VOL_10H"].median())
    inv_vol = 1.0 / vol
    weights = inv_vol / inv_vol.sum()
    allocations = {}
    for _, row in stocks_df.iterrows():
        sym = row["symbol"]
        w = weights.loc[row.name]
        alloc = capital * w
        entry_price = apply_buy_slippage(row["close"])
        qty = int(alloc // entry_price)
        if qty <= 0:
            continue
        allocations[sym] = {
            "entry_price": entry_price,
            "raw_price": row["close"],
            "qty": qty,
            "atr": row["ATR_14"],
            "target": entry_price + TARGET_ATR_MULTIPLE * row["ATR_14"],
            "stoploss": entry_price - STOPLOSS_ATR_MULTIPLE * row["ATR_14"],
            "allocated": qty * entry_price,
            "bucket": row.get("_bucket", ""),
        }
    return allocations


# ── Backtest engine ────────────────────────────────────────────────────────
def run_backtest():
    logger.info("=" * 60)
    logger.info("BACKTEST START")
    logger.info(f"Capital: ₹{INITIAL_CAPITAL:,.0f} | Start: {BACKTEST_START} | Rebal: {REBALANCE_DAYS}d | Top: {TOP_STOCKS}")
    logger.info(f"Slippage: {SLIPPAGE_PCT*100:.2f}% | Target: {TARGET_ATR_MULTIPLE}x ATR | SL: {STOPLOSS_ATR_MULTIPLE}x ATR")
    logger.info("=" * 60)

    all_data = load_all_stocks()
    all_data = all_data[all_data["date"] >= BACKTEST_START]
    logger.info(f"Filtered data: {all_data.shape[0]:,} rows from {BACKTEST_START}")

    all_timestamps = sorted(all_data["date"].unique())
    rebal_dates = get_rebalance_dates(all_data["date"])
    rebal_set = set(rebal_dates)

    capital = INITIAL_CAPITAL
    positions = {}
    trade_log = []
    equity_curve = []
    rebalance_log = []

    for ts in all_timestamps:
        ts_date = pd.Timestamp(ts).date()
        ts_time = pd.Timestamp(ts).time()

        current_bar = all_data[all_data["date"] == ts]
        price_map = current_bar.set_index("symbol")["close"].to_dict()
        high_map = current_bar.set_index("symbol")["high"].to_dict()
        low_map = current_bar.set_index("symbol")["low"].to_dict()

        # ── Check SL / Target ──────────────────────────────────────────
        closed_symbols = []
        for sym, pos in list(positions.items()):
            if sym not in high_map:
                continue
            bar_high = high_map[sym]
            bar_low = low_map[sym]

            if bar_low <= pos["stoploss"]:
                exit_price = apply_sell_slippage(pos["stoploss"])
                pnl = (exit_price - pos["entry_price"]) * pos["qty"]
                capital += pos["allocated"] + pnl
                trade_log.append({
                    "symbol": sym, "bucket": pos["bucket"],
                    "entry_date": pos["entry_date"], "entry_price": pos["entry_price"],
                    "exit_date": str(ts), "exit_price": exit_price,
                    "qty": pos["qty"], "pnl": pnl, "exit_reason": "STOPLOSS",
                    "atr": pos["atr"], "target": pos["target"], "stoploss": pos["stoploss"],
                })
                logger.debug(f"SL HIT  | {sym} | entry={pos['entry_price']:.2f} exit={exit_price:.2f} pnl=₹{pnl:,.0f}")
                closed_symbols.append(sym)
            elif bar_high >= pos["target"]:
                exit_price = apply_sell_slippage(pos["target"])
                pnl = (exit_price - pos["entry_price"]) * pos["qty"]
                capital += pos["allocated"] + pnl
                trade_log.append({
                    "symbol": sym, "bucket": pos["bucket"],
                    "entry_date": pos["entry_date"], "entry_price": pos["entry_price"],
                    "exit_date": str(ts), "exit_price": exit_price,
                    "qty": pos["qty"], "pnl": pnl, "exit_reason": "TARGET",
                    "atr": pos["atr"], "target": pos["target"], "stoploss": pos["stoploss"],
                })
                logger.debug(f"TGT HIT | {sym} | entry={pos['entry_price']:.2f} exit={exit_price:.2f} pnl=₹{pnl:,.0f}")
                closed_symbols.append(sym)

        for sym in closed_symbols:
            del positions[sym]

        # ── Rebalance at 9:15 on rebal day ─────────────────────────────
        is_rebal_time = (ts_date in rebal_set) and (ts_time == pd.Timestamp("09:15").time())

        if is_rebal_time:
            logger.info(f"── REBALANCE {ts_date} ──")

            snapshot = current_bar.copy()
            b1 = select_bucket1_stocks(snapshot)
            b2 = select_bucket2_stocks(snapshot)
            b1["_bucket"] = "MEAN_REVERSION"
            b2["_bucket"] = "MOMENTUM"

            combined = pd.concat([b1, b2], ignore_index=True)
            combined = combined.drop_duplicates(subset="symbol", keep="first")
            combined = combined.head(TOP_STOCKS)

            new_symbols = set(combined["symbol"].tolist()) if not combined.empty else set()
            old_symbols = set(positions.keys())

            to_sell = old_symbols - new_symbols   # exit these
            to_buy = new_symbols - old_symbols     # enter these
            to_hold = old_symbols & new_symbols    # keep these

            logger.debug(f"  HOLD={list(to_hold)} | SELL={list(to_sell)} | BUY={list(to_buy)}")

            # ── SELL stocks no longer in selection ──
            for sym in to_sell:
                pos = positions[sym]
                if sym not in price_map:
                    continue
                exit_price = apply_sell_slippage(price_map[sym])
                pnl = (exit_price - pos["entry_price"]) * pos["qty"]
                capital += pos["allocated"] + pnl
                trade_log.append({
                    "symbol": sym, "bucket": pos["bucket"],
                    "entry_date": pos["entry_date"], "entry_price": pos["entry_price"],
                    "exit_date": str(ts), "exit_price": exit_price,
                    "qty": pos["qty"], "pnl": pnl, "exit_reason": "REBALANCE",
                    "atr": pos["atr"], "target": pos["target"], "stoploss": pos["stoploss"],
                })
                logger.debug(f"  SELL {sym:15s} | pnl=₹{pnl:,.0f}")
                del positions[sym]

            # ── UPDATE held stocks: adjust qty & refresh target/SL ──
            for sym in to_hold:
                pos = positions[sym]
                if sym not in price_map:
                    continue
                row = combined[combined["symbol"] == sym].iloc[0]
                new_atr = row["ATR_14"]
                current_price = price_map[sym]
                # Update target/SL based on current price and new ATR
                pos["atr"] = new_atr
                pos["target"] = current_price + TARGET_ATR_MULTIPLE * new_atr
                pos["stoploss"] = current_price - STOPLOSS_ATR_MULTIPLE * new_atr
                pos["bucket"] = row["_bucket"]
                logger.debug(f"  HOLD {sym:15s} | updated TGT={pos['target']:.2f} SL={pos['stoploss']:.2f}")

            # ── Compute capital available for new buys ──
            # Total equity = cash + MTM of held positions
            held_mtm = sum(
                price_map.get(sym, positions[sym]["entry_price"]) * positions[sym]["qty"]
                for sym in to_hold if sym in positions
            )
            total_equity = capital + held_mtm

            if not combined.empty:
                n_b1 = (combined["_bucket"] == "MEAN_REVERSION").sum()
                n_b2 = (combined["_bucket"] == "MOMENTUM").sum()

                # Capital for new buys only (exclude held positions' value)
                buy_capital = capital  # cash available after selling exited stocks

                if to_buy:
                    # Allocate remaining cash proportionally to new stocks
                    new_stocks_df = combined[combined["symbol"].isin(to_buy)]

                    # Split buy capital by bucket proportions of NEW stocks only
                    new_b1 = new_stocks_df[new_stocks_df["_bucket"] == "MEAN_REVERSION"]
                    new_b2 = new_stocks_df[new_stocks_df["_bucket"] == "MOMENTUM"]
                    n_new_b1 = len(new_b1)
                    n_new_b2 = len(new_b2)

                    if n_new_b1 > 0 and n_new_b2 > 0:
                        cap_b1 = buy_capital * BUCKET1_CAPITAL_PCT
                        cap_b2 = buy_capital * BUCKET2_CAPITAL_PCT
                    elif n_new_b1 > 0:
                        cap_b1 = buy_capital
                        cap_b2 = 0
                    else:
                        cap_b1 = 0
                        cap_b2 = buy_capital

                    alloc1 = allocate_by_volatility(new_b1, cap_b1)
                    alloc2 = allocate_by_volatility(new_b2, cap_b2)

                    new_alloc = {**alloc1, **alloc2}
                    total_deployed = sum(a["allocated"] for a in new_alloc.values())
                    capital -= total_deployed

                    for sym, alloc in new_alloc.items():
                        alloc["entry_date"] = str(ts)
                        positions[sym] = alloc
                        logger.debug(f"  BUY  {sym:15s} | {alloc['bucket']:15s} | qty={alloc['qty']} @ ₹{alloc['entry_price']:.2f} | TGT={alloc['target']:.2f} SL={alloc['stoploss']:.2f}")
                else:
                    total_deployed = 0

                all_deployed = sum(pos["allocated"] for pos in positions.values())
                rebalance_log.append({
                    "date": str(ts),
                    "capital_before": total_equity,
                    "deployed": all_deployed,
                    "cash_remaining": capital,
                    "n_positions": len(positions),
                    "b1_stocks": n_b1, "b2_stocks": n_b2,
                    "symbols": list(positions.keys()),
                    "held": list(to_hold), "sold": list(to_sell), "bought": list(to_buy),
                })
                logger.info(f"  HELD={len(to_hold)} SOLD={len(to_sell)} BOUGHT={len(to_buy)} | Positions={len(positions)} | Cash=₹{capital:,.0f}")
            else:
                # No stocks qualified — sell remaining held stocks too
                for sym in list(to_hold):
                    pos = positions[sym]
                    if sym not in price_map:
                        continue
                    exit_price = apply_sell_slippage(price_map[sym])
                    pnl = (exit_price - pos["entry_price"]) * pos["qty"]
                    capital += pos["allocated"] + pnl
                    trade_log.append({
                        "symbol": sym, "bucket": pos["bucket"],
                        "entry_date": pos["entry_date"], "entry_price": pos["entry_price"],
                        "exit_date": str(ts), "exit_price": exit_price,
                        "qty": pos["qty"], "pnl": pnl, "exit_reason": "REBALANCE",
                        "atr": pos["atr"], "target": pos["target"], "stoploss": pos["stoploss"],
                    })
                    del positions[sym]
                logger.info("  No stocks qualified — all positions closed, sitting in cash")
                rebalance_log.append({
                    "date": str(ts), "capital_before": capital, "deployed": 0,
                    "cash_remaining": capital, "n_positions": 0,
                    "b1_stocks": 0, "b2_stocks": 0, "symbols": [],
                    "held": [], "sold": list(old_symbols), "bought": [],
                })

        # ── Equity tracking ────────────────────────────────────────────
        mtm = 0
        for sym, pos in positions.items():
            mtm += price_map.get(sym, pos["entry_price"]) * pos["qty"]

        equity_curve.append({
            "date": str(ts), "cash": capital, "mtm": mtm,
            "equity": capital + mtm, "n_positions": len(positions),
        })

    # ── Close remaining at end ─────────────────────────────────────────
    for sym, pos in positions.items():
        last_price = apply_sell_slippage(all_data[all_data["symbol"] == sym]["close"].iloc[-1])
        pnl = (last_price - pos["entry_price"]) * pos["qty"]
        capital += pos["allocated"] + pnl
        trade_log.append({
            "symbol": sym, "bucket": pos["bucket"],
            "entry_date": pos["entry_date"], "entry_price": pos["entry_price"],
            "exit_date": str(all_timestamps[-1]), "exit_price": last_price,
            "qty": pos["qty"], "pnl": pnl, "exit_reason": "END",
            "atr": pos["atr"], "target": pos["target"], "stoploss": pos["stoploss"],
        })

    logger.info("Backtest complete.")
    return trade_log, equity_curve, rebalance_log


# ── Reports & Charts ───────────────────────────────────────────────────────
def generate_reports(trade_log, equity_curve, rebalance_log):
    os.makedirs(REPORT_DIR, exist_ok=True)

    trades_df = pd.DataFrame(trade_log)
    eq_df = pd.DataFrame(equity_curve)
    eq_df["date"] = pd.to_datetime(eq_df["date"])
    rebal_df = pd.DataFrame(rebalance_log)

    trades_df.to_csv(os.path.join(REPORT_DIR, "trade_log.csv"), index=False)
    eq_df.to_csv(os.path.join(REPORT_DIR, "equity_curve.csv"), index=False)
    rebal_df.to_csv(os.path.join(REPORT_DIR, "rebalance_log.csv"), index=False)

    if trades_df.empty:
        logger.info("No trades executed.")
        return

    # ── Compute metrics ────────────────────────────────────────────────
    total_trades = len(trades_df)
    winning = trades_df[trades_df["pnl"] > 0]
    losing = trades_df[trades_df["pnl"] <= 0]
    win_rate = len(winning) / total_trades * 100
    total_pnl = trades_df["pnl"].sum()
    avg_pnl = trades_df["pnl"].mean()
    avg_win = winning["pnl"].mean() if not winning.empty else 0
    avg_loss = losing["pnl"].mean() if not losing.empty else 0
    max_win = winning["pnl"].max() if not winning.empty else 0
    max_loss = losing["pnl"].min() if not losing.empty else 0
    profit_factor = abs(winning["pnl"].sum() / losing["pnl"].sum()) if not losing.empty and losing["pnl"].sum() != 0 else float("inf")

    final_equity = eq_df["equity"].iloc[-1]
    peak_equity = eq_df["equity"].cummax()
    drawdown_pct = (eq_df["equity"] - peak_equity) / peak_equity * 100
    max_drawdown = drawdown_pct.min()
    drawdown_abs = eq_df["equity"] - peak_equity
    max_drawdown_abs = drawdown_abs.min()

    total_return = (final_equity - INITIAL_CAPITAL) / INITIAL_CAPITAL * 100
    start_date = eq_df["date"].iloc[0]
    end_date = eq_df["date"].iloc[-1]
    years = (end_date - start_date).days / 365.25
    cagr = ((final_equity / INITIAL_CAPITAL) ** (1 / years) - 1) * 100 if years > 0 else 0

    # Daily equity for Sharpe/Sortino
    daily_eq = eq_df.set_index("date")["equity"].resample("D").last().dropna()
    daily_ret = daily_eq.pct_change().dropna()
    sharpe = (daily_ret.mean() / daily_ret.std()) * np.sqrt(252) if daily_ret.std() != 0 else 0
    downside = daily_ret[daily_ret < 0]
    sortino = (daily_ret.mean() / downside.std()) * np.sqrt(252) if len(downside) > 0 and downside.std() != 0 else 0

    # Avg holding period
    trades_df["entry_date"] = pd.to_datetime(trades_df["entry_date"])
    trades_df["exit_date"] = pd.to_datetime(trades_df["exit_date"])
    trades_df["holding_hours"] = (trades_df["exit_date"] - trades_df["entry_date"]).dt.total_seconds() / 3600
    avg_hold = trades_df["holding_hours"].mean()

    # Monthly returns
    monthly_eq = eq_df.set_index("date")["equity"].resample("ME").last()
    monthly_ret = monthly_eq.pct_change().dropna() * 100
    monthly_ret.to_csv(os.path.join(REPORT_DIR, "monthly_returns.csv"))

    # Bucket stats
    bucket_stats = trades_df.groupby("bucket").agg(
        trades=("pnl", "count"),
        total_pnl=("pnl", "sum"),
        avg_pnl=("pnl", "mean"),
        win_rate=("pnl", lambda x: (x > 0).mean() * 100),
    ).round(2)
    bucket_stats.to_csv(os.path.join(REPORT_DIR, "bucket_stats.csv"))

    exit_stats = trades_df.groupby("exit_reason").agg(
        trades=("pnl", "count"),
        total_pnl=("pnl", "sum"),
    ).round(2)
    exit_stats.to_csv(os.path.join(REPORT_DIR, "exit_reason_stats.csv"))

    # Top winners / losers
    top_winners = trades_df.nlargest(10, "pnl")[["symbol", "bucket", "entry_date", "exit_date", "pnl", "exit_reason"]]
    top_losers = trades_df.nsmallest(10, "pnl")[["symbol", "bucket", "entry_date", "exit_date", "pnl", "exit_reason"]]

    summary = {
        "Initial Capital": f"₹{INITIAL_CAPITAL:,.0f}",
        "Final Equity": f"₹{final_equity:,.0f}",
        "Total Return": f"{total_return:.2f}%",
        "CAGR": f"{cagr:.2f}%",
        "Sharpe Ratio": f"{sharpe:.2f}",
        "Sortino Ratio": f"{sortino:.2f}",
        "Max Drawdown (%)": f"{max_drawdown:.2f}%",
        "Max Drawdown (₹)": f"₹{max_drawdown_abs:,.0f}",
        "Total Trades": str(total_trades),
        "Win Rate": f"{win_rate:.1f}%",
        "Profit Factor": f"{profit_factor:.2f}",
        "Total PnL": f"₹{total_pnl:,.0f}",
        "Avg PnL/Trade": f"₹{avg_pnl:,.0f}",
        "Avg Win": f"₹{avg_win:,.0f}",
        "Avg Loss": f"₹{avg_loss:,.0f}",
        "Max Win": f"₹{max_win:,.0f}",
        "Max Loss": f"₹{max_loss:,.0f}",
        "Avg Holding (hrs)": f"{avg_hold:.1f}",
        "Slippage": f"{SLIPPAGE_PCT*100:.2f}%",
    }
    summary_df = pd.DataFrame(list(summary.items()), columns=["Metric", "Value"])
    summary_df.to_csv(os.path.join(REPORT_DIR, "summary.csv"), index=False)

    # Print summary
    logger.info("\n" + "=" * 55)
    logger.info("BACKTEST SUMMARY")
    logger.info("=" * 55)
    for k, v in summary.items():
        logger.info(f"  {k:25s}: {v}")
    logger.info("=" * 55)
    logger.info("\nBucket Stats:\n" + bucket_stats.to_string())
    logger.info("\nExit Reason Stats:\n" + exit_stats.to_string())

    # ── PDF Charts ─────────────────────────────────────────────────────
    pdf_path = os.path.join(REPORT_DIR, "backtest_report.pdf")
    with PdfPages(pdf_path) as pdf:

        # Page 1: Summary table
        fig, ax = plt.subplots(figsize=(11, 8))
        ax.axis("off")
        ax.set_title("Backtest Summary", fontsize=18, fontweight="bold", pad=20)
        table = ax.table(
            cellText=summary_df.values, colLabels=summary_df.columns,
            cellLoc="left", loc="center", colWidths=[0.4, 0.4],
        )
        table.auto_set_font_size(False)
        table.set_fontsize(11)
        table.scale(1, 1.6)
        for (row, col), cell in table.get_celld().items():
            if row == 0:
                cell.set_facecolor("#2c3e50")
                cell.set_text_props(color="white", fontweight="bold")
            elif row % 2 == 0:
                cell.set_facecolor("#ecf0f1")
        pdf.savefig(fig, bbox_inches="tight")
        plt.close()

        # Page 2: Equity curve
        fig, axes = plt.subplots(2, 1, figsize=(14, 10), gridspec_kw={"height_ratios": [3, 1]})
        ax1 = axes[0]
        ax1.plot(eq_df["date"], eq_df["equity"], color="#2980b9", linewidth=1)
        ax1.axhline(INITIAL_CAPITAL, color="gray", linestyle="--", alpha=0.5, label="Initial Capital")
        ax1.fill_between(eq_df["date"], eq_df["equity"], INITIAL_CAPITAL, alpha=0.1, color="#2980b9")
        ax1.set_title("Equity Curve", fontsize=14, fontweight="bold")
        ax1.set_ylabel("Equity (₹)")
        ax1.legend()
        ax1.grid(True, alpha=0.3)
        ax1.yaxis.set_major_formatter(plt.FuncFormatter(lambda x, _: f"₹{x/1e7:.2f}Cr"))

        ax2 = axes[1]
        ax2.fill_between(eq_df["date"], drawdown_pct, 0, color="#e74c3c", alpha=0.4)
        ax2.set_title("Drawdown (%)", fontsize=12)
        ax2.set_ylabel("Drawdown %")
        ax2.grid(True, alpha=0.3)
        plt.tight_layout()
        pdf.savefig(fig)
        plt.close()

        # Page 3: Monthly returns heatmap
        monthly_ret_df = monthly_ret.to_frame("return")
        monthly_ret_df["year"] = monthly_ret_df.index.year
        monthly_ret_df["month"] = monthly_ret_df.index.month
        pivot = monthly_ret_df.pivot_table(values="return", index="year", columns="month")
        pivot.columns = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"][:len(pivot.columns)]

        fig, ax = plt.subplots(figsize=(14, 6))
        im = ax.imshow(pivot.values, cmap="RdYlGn", aspect="auto", vmin=-10, vmax=10)
        ax.set_xticks(range(len(pivot.columns)))
        ax.set_xticklabels(pivot.columns)
        ax.set_yticks(range(len(pivot.index)))
        ax.set_yticklabels(pivot.index)
        for i in range(len(pivot.index)):
            for j in range(len(pivot.columns)):
                val = pivot.values[i, j]
                if not np.isnan(val):
                    ax.text(j, i, f"{val:.1f}%", ha="center", va="center", fontsize=9,
                            color="black" if abs(val) < 5 else "white")
        ax.set_title("Monthly Returns Heatmap (%)", fontsize=14, fontweight="bold")
        plt.colorbar(im, ax=ax, label="Return %")
        plt.tight_layout()
        pdf.savefig(fig)
        plt.close()

        # Page 4: PnL distribution
        fig, axes = plt.subplots(1, 2, figsize=(14, 6))
        ax1 = axes[0]
        ax1.hist(trades_df["pnl"], bins=50, color="#3498db", edgecolor="white", alpha=0.8)
        ax1.axvline(0, color="red", linestyle="--")
        ax1.axvline(trades_df["pnl"].mean(), color="green", linestyle="--", label=f"Mean: ₹{avg_pnl:,.0f}")
        ax1.set_title("PnL Distribution (All Trades)", fontsize=12, fontweight="bold")
        ax1.set_xlabel("PnL (₹)")
        ax1.set_ylabel("Count")
        ax1.legend()
        ax1.grid(True, alpha=0.3)

        ax2 = axes[1]
        exit_counts = trades_df["exit_reason"].value_counts()
        colors = {"TARGET": "#27ae60", "STOPLOSS": "#e74c3c", "REBALANCE": "#f39c12", "END": "#95a5a6"}
        ax2.bar(exit_counts.index, exit_counts.values,
                color=[colors.get(x, "#3498db") for x in exit_counts.index], edgecolor="white")
        ax2.set_title("Exit Reason Breakdown", fontsize=12, fontweight="bold")
        ax2.set_ylabel("Count")
        for i, (reason, count) in enumerate(exit_counts.items()):
            ax2.text(i, count + 0.5, str(count), ha="center", fontweight="bold")
        ax2.grid(True, alpha=0.3, axis="y")
        plt.tight_layout()
        pdf.savefig(fig)
        plt.close()

        # Page 5: Bucket comparison
        fig, axes = plt.subplots(1, 2, figsize=(14, 6))
        ax1 = axes[0]
        for bucket in trades_df["bucket"].unique():
            bt = trades_df[trades_df["bucket"] == bucket]
            cumulative = bt.sort_values("exit_date")["pnl"].cumsum()
            ax1.plot(range(len(cumulative)), cumulative.values, label=bucket, linewidth=1.5)
        ax1.set_title("Cumulative PnL by Bucket", fontsize=12, fontweight="bold")
        ax1.set_xlabel("Trade #")
        ax1.set_ylabel("Cumulative PnL (₹)")
        ax1.legend()
        ax1.grid(True, alpha=0.3)
        ax1.axhline(0, color="gray", linestyle="--", alpha=0.5)

        ax2 = axes[1]
        bucket_pnl = trades_df.groupby("bucket")["pnl"].sum()
        colors_bucket = ["#2ecc71" if v > 0 else "#e74c3c" for v in bucket_pnl.values]
        ax2.bar(bucket_pnl.index, bucket_pnl.values, color=colors_bucket, edgecolor="white")
        ax2.set_title("Total PnL by Bucket", fontsize=12, fontweight="bold")
        ax2.set_ylabel("Total PnL (₹)")
        for i, (bucket, pnl_val) in enumerate(bucket_pnl.items()):
            ax2.text(i, pnl_val, f"₹{pnl_val:,.0f}", ha="center", va="bottom" if pnl_val > 0 else "top", fontweight="bold")
        ax2.grid(True, alpha=0.3, axis="y")
        ax2.axhline(0, color="gray", linestyle="--", alpha=0.5)
        plt.tight_layout()
        pdf.savefig(fig)
        plt.close()

        # Page 6: Win rate & PnL by bucket (pie + bar)
        fig, axes = plt.subplots(1, 2, figsize=(14, 6))
        ax1 = axes[0]
        win_counts = [len(winning), len(losing)]
        ax1.pie(win_counts, labels=["Winners", "Losers"], autopct="%1.1f%%",
                colors=["#27ae60", "#e74c3c"], startangle=90, textprops={"fontsize": 12})
        ax1.set_title(f"Win Rate ({win_rate:.1f}%)", fontsize=12, fontweight="bold")

        ax2 = axes[1]
        avg_vals = [avg_win, abs(avg_loss)]
        ax2.bar(["Avg Win", "Avg Loss"], avg_vals, color=["#27ae60", "#e74c3c"], edgecolor="white")
        ax2.set_title("Average Win vs Loss", fontsize=12, fontweight="bold")
        ax2.set_ylabel("₹")
        for i, v in enumerate(avg_vals):
            ax2.text(i, v, f"₹{v:,.0f}", ha="center", va="bottom", fontweight="bold")
        ax2.grid(True, alpha=0.3, axis="y")
        plt.tight_layout()
        pdf.savefig(fig)
        plt.close()

        # Page 7: Rolling Sharpe (30-day)
        fig, ax = plt.subplots(figsize=(14, 5))
        rolling_sharpe = daily_ret.rolling(30).apply(lambda x: x.mean() / x.std() * np.sqrt(252) if x.std() != 0 else 0)
        ax.plot(rolling_sharpe.index, rolling_sharpe.values, color="#8e44ad", linewidth=1)
        ax.axhline(0, color="gray", linestyle="--", alpha=0.5)
        ax.axhline(1, color="green", linestyle="--", alpha=0.3, label="Sharpe=1")
        ax.set_title("Rolling 30-Day Sharpe Ratio", fontsize=14, fontweight="bold")
        ax.set_ylabel("Sharpe Ratio")
        ax.legend()
        ax.grid(True, alpha=0.3)
        plt.tight_layout()
        pdf.savefig(fig)
        plt.close()

        # Page 8: Top Winners & Losers table
        fig, axes = plt.subplots(2, 1, figsize=(14, 10))
        for ax_i, (title, data) in enumerate(
            [("Top 10 Winners", top_winners), ("Top 10 Losers", top_losers)]
        ):
            ax = axes[ax_i]
            ax.axis("off")
            ax.set_title(title, fontsize=14, fontweight="bold", pad=10)
            display_data = data.copy()
            display_data["pnl"] = display_data["pnl"].apply(lambda x: f"₹{x:,.0f}")
            display_data["entry_date"] = display_data["entry_date"].dt.strftime("%Y-%m-%d %H:%M")
            display_data["exit_date"] = display_data["exit_date"].dt.strftime("%Y-%m-%d %H:%M")
            table = ax.table(
                cellText=display_data.values, colLabels=display_data.columns,
                cellLoc="center", loc="center",
            )
            table.auto_set_font_size(False)
            table.set_fontsize(9)
            table.scale(1, 1.4)
            for (row, col), cell in table.get_celld().items():
                if row == 0:
                    cell.set_facecolor("#2c3e50")
                    cell.set_text_props(color="white", fontweight="bold")
                elif row % 2 == 0:
                    cell.set_facecolor("#ecf0f1")
        plt.tight_layout()
        pdf.savefig(fig)
        plt.close()

        # Page 9: Positions over time
        fig, ax = plt.subplots(figsize=(14, 5))
        ax.fill_between(eq_df["date"], eq_df["n_positions"], color="#1abc9c", alpha=0.5)
        ax.plot(eq_df["date"], eq_df["n_positions"], color="#16a085", linewidth=0.5)
        ax.set_title("Number of Open Positions Over Time", fontsize=14, fontweight="bold")
        ax.set_ylabel("# Positions")
        ax.grid(True, alpha=0.3)
        plt.tight_layout()
        pdf.savefig(fig)
        plt.close()

        # Page 10: Cash vs Deployed
        fig, ax = plt.subplots(figsize=(14, 5))
        ax.stackplot(eq_df["date"], eq_df["cash"], eq_df["mtm"],
                      labels=["Cash", "Deployed (MTM)"], colors=["#3498db", "#e67e22"], alpha=0.7)
        ax.set_title("Capital Allocation: Cash vs Deployed", fontsize=14, fontweight="bold")
        ax.set_ylabel("₹")
        ax.legend(loc="upper left")
        ax.grid(True, alpha=0.3)
        ax.yaxis.set_major_formatter(plt.FuncFormatter(lambda x, _: f"₹{x/1e7:.1f}Cr"))
        plt.tight_layout()
        pdf.savefig(fig)
        plt.close()

    logger.info(f"\nPDF report saved: {pdf_path}")
    logger.info(f"All CSVs saved to: {REPORT_DIR}/")
    logger.info(f"Detailed log: {REPORT_DIR}/backtest.log")


if __name__ == "__main__":
    trade_log, equity_curve, rebalance_log = run_backtest()
    generate_reports(trade_log, equity_curve, rebalance_log)
