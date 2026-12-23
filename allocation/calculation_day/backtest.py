import os
import logging
import pandas as pd
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages
import matplotlib.ticker as mticker
from config import (
    INITIAL_CAPITAL, BACKTEST_START, TOP_STOCKS_PER_CAP, BACKTEST_REPORTS, SLIPPAGE_PCT,
    SL_ATR_MULT, TARGET_ATR_MULT, TARGET_ATR_MULT_EXT,
    BREADTH_90_THRESHOLD, BREADTH_5_THRESHOLD,
    OUTPUT_DIR_1H, BREADTH_CSV, FINAL_SCORE_CSV, UNIVERSE_CSV,
    HOURLY_TIMESTAMPS,
    UNIVERSE_LARGE_CAP, UNIVERSE_MID_CAP, UNIVERSE_SMALL_CAP,
    UNIVERSE_MICRO_CAP, UNIVERSE_NIFTY_100,
    LARGE_CAP_ALLOCATION, MID_CAP_ALLOCATION, SMALL_CAP_ALLOCATION,
    MICRO_CAP_ALLOCATION, NIFTY_100_ALLOCATION,
    LARGE_CAP_5, LARGE_CAP_90,
    MID_CAP_5, MID_CAP_90,
    SMALL_CAP_5, SMALL_CAP_90,
    MICRO_CAP_5, MICRO_CAP_90,
    NIFTY_100_5, NIFTY_100_90,
)

# Cap definitions: (cap_name, universe_col, alloc_col, breadth_5_col, breadth_90_col)
CAP_DEFS = [
    ("Large Cap",  UNIVERSE_LARGE_CAP,  LARGE_CAP_ALLOCATION,  LARGE_CAP_5,  LARGE_CAP_90),
    ("Mid Cap",    UNIVERSE_MID_CAP,    MID_CAP_ALLOCATION,    MID_CAP_5,    MID_CAP_90),
    ("Small Cap",  UNIVERSE_SMALL_CAP,  SMALL_CAP_ALLOCATION,  SMALL_CAP_5,  SMALL_CAP_90),
    ("Micro Cap",  UNIVERSE_MICRO_CAP,  MICRO_CAP_ALLOCATION,  MICRO_CAP_5,  MICRO_CAP_90),
    ("Nifty 100",  UNIVERSE_NIFTY_100,  NIFTY_100_ALLOCATION,  NIFTY_100_5,  NIFTY_100_90),
]

ST_DIST_MIN = 0.01  # 1%
ST_DIST_MAX = 0.05  # 5%

logger = logging.getLogger("backtest")


# ── Data Loading ──────────────────────────────────────────────

def load_universe():
    """Return dict: cap_name -> list of symbols."""
    df = pd.read_csv(UNIVERSE_CSV)
    cap_symbols = {}
    for cap_name, univ_col, *_ in CAP_DEFS:
        mask = df[univ_col].astype(str).str.upper() == "TRUE"
        cap_symbols[cap_name] = df.loc[mask, "Symbol"].unique().tolist()
    return cap_symbols


def load_stock_data():
    """Load all 1H stock CSVs into a dict: symbol -> DataFrame (indexed by datetime)."""
    stock_data = {}
    files = [f for f in os.listdir(OUTPUT_DIR_1H) if f.endswith(".csv")]
    for fname in files:
        symbol = fname.replace(".csv", "")
        df = pd.read_csv(os.path.join(OUTPUT_DIR_1H, fname))
        df["date"] = pd.to_datetime(df["date"])
        df = df.set_index("date").sort_index()
        stock_data[symbol] = df
    return stock_data


def load_breadth():
    """Load breadth CSV, indexed by date string (DATE_YYMMDD)."""
    df = pd.read_csv(BREADTH_CSV)
    df["DATE_YYMMDD"] = df["DATE_YYMMDD"].astype(str)
    df = df.set_index("DATE_YYMMDD").sort_index()
    return df


def load_final_scores():
    """Load final score CSV: rows=stock, cols='YYYY-MM-DD HH:MM'."""
    df = pd.read_csv(FINAL_SCORE_CSV, index_col="stock")
    return df


def build_hourly_index(stock_data):
    """Build sorted list of all unique hourly timestamps across all stocks, filtered to HOURLY_TIMESTAMPS."""
    valid_times = [pd.Timestamp(t).time() for t in HOURLY_TIMESTAMPS]
    all_dates = set()
    for df in stock_data.values():
        all_dates.update(df.index)
    all_dates = sorted(all_dates)
    all_dates = [d for d in all_dates if d.time() in valid_times]
    return all_dates


# ── Backtest Engine ───────────────────────────────────────────

def run_backtest():
    os.makedirs(BACKTEST_REPORTS, exist_ok=True)

    # Setup logging
    log_path = os.path.join(BACKTEST_REPORTS, "backtest.log")
    file_handler = logging.FileHandler(log_path, mode="w")
    file_handler.setFormatter(logging.Formatter("%(asctime)s | %(message)s", datefmt="%Y-%m-%d %H:%M"))
    console_handler = logging.StreamHandler()
    console_handler.setFormatter(logging.Formatter("%(message)s"))
    logger.addHandler(file_handler)
    logger.addHandler(console_handler)
    logger.setLevel(logging.INFO)

    logger.info("Loading data...")
    cap_symbols = load_universe()
    stock_data = load_stock_data()
    breadth = load_breadth()
    final_scores = load_final_scores()

    hourly_index = build_hourly_index(stock_data)
    start_dt = pd.Timestamp(BACKTEST_START)
    hourly_index = [d for d in hourly_index if d >= start_dt]

    logger.info(f"Backtest from {hourly_index[0]} to {hourly_index[-1]}, {len(hourly_index)} bars")
    logger.info(f"Initial capital: {INITIAL_CAPITAL:,.0f}")

    # State
    cash = float(INITIAL_CAPITAL)
    positions = []       # list of dicts
    trade_log = []       # completed trades
    equity_curve = []    # (datetime, portfolio_value)

    for bar_idx, dt in enumerate(hourly_index):
        date_str = dt.strftime("%Y-%m-%d")
        dt_col = dt.strftime("%Y-%m-%d %H:%M")

        # ── 1. Check exits ──
        exited_caps = set()
        remaining_positions = []
        for pos in positions:
            sym = pos["symbol"]
            if sym not in stock_data or dt not in stock_data[sym].index:
                remaining_positions.append(pos)
                continue

            bar = stock_data[sym].loc[dt]
            low = bar["low"]
            high = bar["high"]

            exit_price = None
            exit_reason = None

            if low <= pos["stop_loss"]:
                exit_price = pos["stop_loss"] * (1 - SLIPPAGE_PCT)  # slippage on sell
                exit_reason = "SL"
            elif high >= pos["target"]:
                exit_price = pos["target"] * (1 - SLIPPAGE_PCT)  # slippage on sell
                exit_reason = "TARGET"

            if exit_price is not None:
                pnl = (exit_price - pos["entry_price"]) * pos["shares"]
                cash += pos["shares"] * exit_price
                trade_log.append({
                    "symbol": sym,
                    "cap": pos["cap"],
                    "entry_date": pos["entry_date"],
                    "entry_price": pos["entry_price"],
                    "exit_date": dt,
                    "exit_price": exit_price,
                    "exit_reason": exit_reason,
                    "shares": pos["shares"],
                    "allocated": pos["allocated"],
                    "pnl": pnl,
                    "pnl_pct": (exit_price / pos["entry_price"] - 1) * 100,
                    "stop_loss": pos["stop_loss"],
                    "target": pos["target"],
                })
                exited_caps.add(pos["cap"])
                logger.info(f"EXIT {exit_reason} | {sym} ({pos['cap']}) | "
                            f"entry={pos['entry_price']:.2f} exit={exit_price:.2f} "
                            f"pnl={pnl:+,.0f} | {dt}")
            else:
                remaining_positions.append(pos)

        positions = remaining_positions

        # ── 2. Find caps with empty slots ──
        cap_open_count = {}
        cap_open_symbols = {}
        for cap_name, *_ in CAP_DEFS:
            cap_open_count[cap_name] = 0
            cap_open_symbols[cap_name] = set()
        for pos in positions:
            cap_open_count[pos["cap"]] += 1
            cap_open_symbols[pos["cap"]].add(pos["symbol"])

        caps_needing_fill = {
            cap_name for cap_name, *_ in CAP_DEFS
            if cap_open_count[cap_name] < TOP_STOCKS_PER_CAP
        }

        if not caps_needing_fill:
            # Track equity
            portfolio_val = cash + sum(
                stock_data[p["symbol"]].loc[dt, "close"] * p["shares"]
                for p in positions
                if p["symbol"] in stock_data and dt in stock_data[p["symbol"]].index
            )
            equity_curve.append((dt, portfolio_val))
            continue
        # ── 3. Get breadth allocation for this date ──
        breadth_row = None
        if date_str in breadth.index:
            breadth_row = breadth.loc[date_str]
        else:
            # Try to find the most recent available date
            available = breadth.index[breadth.index <= date_str]
            if len(available) > 0:
                breadth_row = breadth.loc[available[-1]]

        if breadth_row is None:
            portfolio_val = cash + sum(
                stock_data[p["symbol"]].loc[dt, "close"] * p["shares"]
                for p in positions
                if p["symbol"] in stock_data and dt in stock_data[p["symbol"]].index
            )
            equity_curve.append((dt, portfolio_val))
            continue

        # Portfolio value for allocation calculation
        portfolio_val = cash + sum(
            stock_data[p["symbol"]].loc[dt, "close"] * p["shares"]
            for p in positions
            if p["symbol"] in stock_data and dt in stock_data[p["symbol"]].index
        )

        # ── 4. Determine allocation per cap and find eligible stocks ──
        cap_alloc_pct = {}
        cap_eligible = {}
        caps_with_no_stocks = []

        for cap_name, univ_col, alloc_col, b5_col, b90_col in CAP_DEFS:
            if cap_name not in caps_needing_fill:
                continue

            alloc_pct = breadth_row.get(alloc_col, 0)
            if pd.isna(alloc_pct) or alloc_pct <= 0:
                caps_with_no_stocks.append(cap_name)
                continue

            slots_to_fill = TOP_STOCKS_PER_CAP - cap_open_count[cap_name]
            if slots_to_fill <= 0:
                continue

            # Filter eligible stocks for this cap
            eligible = []
            for sym in cap_symbols.get(cap_name, []):
                if sym in cap_open_symbols[cap_name]:
                    continue
                if sym not in stock_data or dt not in stock_data[sym].index:
                    continue
                bar = stock_data[sym].loc[dt]
                st_dist = bar.get("ST_Distance", None)
                if st_dist is None or pd.isna(st_dist):
                    continue
                if not (ST_DIST_MIN <= st_dist <= ST_DIST_MAX):
                    continue
                # Get Final_Score for this stock at this timestamp
                score = None
                if sym in final_scores.index and dt_col in final_scores.columns:
                    score = final_scores.loc[sym, dt_col]
                if score is None or pd.isna(score):
                    continue
                eligible.append((sym, score, bar))

            if not eligible:
                logger.info(f"no stock found in cap | {cap_name} | {dt}")
                caps_with_no_stocks.append(cap_name)
                continue

            # Sort by Final_Score ascending (lower rank product = better)
            eligible.sort(key=lambda x: x[1])
            cap_eligible[cap_name] = eligible[:slots_to_fill]
            cap_alloc_pct[cap_name] = alloc_pct

        # Redistribute allocation from caps with no stocks
        if caps_with_no_stocks and cap_alloc_pct:
            extra_alloc = 0
            for cap_name in caps_with_no_stocks:
                for _, _, alloc_col, _, _ in CAP_DEFS:
                    pass
                # Get the allocation that would have gone to this cap
                for cn, uc, ac, b5c, b90c in CAP_DEFS:
                    if cn == cap_name:
                        pct = breadth_row.get(ac, 0)
                        if not pd.isna(pct):
                            extra_alloc += pct
                        break

            if extra_alloc > 0:
                total_active_alloc = sum(cap_alloc_pct.values())
                if total_active_alloc > 0:
                    for cap_name in cap_alloc_pct:
                        share = cap_alloc_pct[cap_name] / total_active_alloc
                        cap_alloc_pct[cap_name] += extra_alloc * share

        # ── 5. Enter new positions ──
        for cap_name, univ_col, alloc_col, b5_col, b90_col in CAP_DEFS:
            if cap_name not in cap_eligible:
                continue

            alloc_pct = cap_alloc_pct[cap_name]
            total_cap_amount = portfolio_val * (alloc_pct / 100.0)
            # Amount already allocated in this cap
            existing_in_cap = sum(
                p["allocated"] for p in positions if p["cap"] == cap_name
            )
            available_for_cap = total_cap_amount - existing_in_cap
            if available_for_cap <= 0:
                continue

            slots_to_fill = len(cap_eligible[cap_name])
            per_stock_amount = available_for_cap / slots_to_fill

            # Get breadth values for target calculation
            b5 = breadth_row.get(b5_col, 0)
            b90 = breadth_row.get(b90_col, 0)
            if pd.isna(b5):
                b5 = 0
            if pd.isna(b90):
                b90 = 0

            for sym, score, bar in cap_eligible[cap_name]:
                close = bar["close"]
                atr = bar.get("ATR_14", 0)
                if pd.isna(atr) or atr <= 0 or pd.isna(close) or close <= 0:
                    continue

                entry_price = close * (1 + SLIPPAGE_PCT)  # slippage on buy
                shares = int(per_stock_amount // entry_price)
                if shares <= 0:
                    continue

                stop_loss = entry_price - SL_ATR_MULT * atr

                # Target based on breadth condition
                if b90 < BREADTH_90_THRESHOLD and b5 > BREADTH_5_THRESHOLD:
                    target = entry_price + TARGET_ATR_MULT_EXT * atr
                else:
                    target = entry_price + TARGET_ATR_MULT * atr

                allocated = shares * entry_price
                cash -= allocated

                pos = {
                    "symbol": sym,
                    "cap": cap_name,
                    "entry_date": dt,
                    "entry_price": entry_price,
                    "stop_loss": stop_loss,
                    "target": target,
                    "shares": shares,
                    "allocated": allocated,
                }
                positions.append(pos)
                logger.info(f"ENTRY | {sym} ({cap_name}) | close={close:.2f} "
                            f"SL={stop_loss:.2f} TGT={target:.2f} "
                            f"shares={shares} amt={allocated:,.0f} | {dt}")

        equity_curve.append((dt, portfolio_val))

    # ── Final: close all open positions at last bar ──
    last_dt = hourly_index[-1]
    for pos in positions:
        sym = pos["symbol"]
        if sym in stock_data and last_dt in stock_data[sym].index:
            exit_price = stock_data[sym].loc[last_dt, "close"] * (1 - SLIPPAGE_PCT)
        else:
            exit_price = pos["entry_price"] * (1 - SLIPPAGE_PCT)
        pnl = (exit_price - pos["entry_price"]) * pos["shares"]
        cash += pos["shares"] * exit_price
        trade_log.append({
            "symbol": sym,
            "cap": pos["cap"],
            "entry_date": pos["entry_date"],
            "entry_price": pos["entry_price"],
            "exit_date": last_dt,
            "exit_price": exit_price,
            "exit_reason": "END",
            "shares": pos["shares"],
            "allocated": pos["allocated"],
            "pnl": pnl,
            "pnl_pct": (exit_price / pos["entry_price"] - 1) * 100,
            "stop_loss": pos["stop_loss"],
            "target": pos["target"],
        })

    # ── Generate Reports ──
    _generate_reports(trade_log, equity_curve, portfolio_val)
    logger.info("Backtest complete.")


def _generate_reports(trade_log, equity_curve, final_value):
    # ── CSV Reports ──
    if trade_log:
        trades_df = pd.DataFrame(trade_log)
        trades_df.to_csv(os.path.join(BACKTEST_REPORTS, "trade_log.csv"), index=False)
        logger.info(f"Saved trade_log.csv — {len(trades_df)} trades")
    else:
        trades_df = pd.DataFrame()
        logger.info("No trades executed.")

    eq_series = None
    if equity_curve:
        eq_df = pd.DataFrame(equity_curve, columns=["datetime", "portfolio_value"])
        eq_df.to_csv(os.path.join(BACKTEST_REPORTS, "equity_curve.csv"), index=False)
        eq_series = pd.Series(
            [v for _, v in equity_curve],
            index=pd.DatetimeIndex([d for d, _ in equity_curve]),
        )

    cap_perf = None
    if not trades_df.empty:
        cap_perf = trades_df.groupby("cap").agg(
            total_trades=("pnl", "count"),
            total_pnl=("pnl", "sum"),
            avg_pnl_pct=("pnl_pct", "mean"),
            win_rate=("pnl", lambda x: (x > 0).sum() / len(x) * 100),
            sl_exits=("exit_reason", lambda x: (x == "SL").sum()),
            tgt_exits=("exit_reason", lambda x: (x == "TARGET").sum()),
        ).round(2)
        cap_perf.to_csv(os.path.join(BACKTEST_REPORTS, "cap_performance.csv"))

    # ── Compute summary stats ──
    total_return = (final_value / INITIAL_CAPITAL - 1) * 100
    stats = {
        "initial_capital": INITIAL_CAPITAL,
        "final_value": final_value,
        "total_return": total_return,
        "total_trades": len(trades_df),
    }
    if not trades_df.empty:
        wins = trades_df[trades_df["pnl"] > 0]
        losses = trades_df[trades_df["pnl"] <= 0]
        stats["win_rate"] = len(wins) / len(trades_df) * 100
        stats["avg_win_pct"] = wins["pnl_pct"].mean() if len(wins) else 0
        stats["avg_loss_pct"] = losses["pnl_pct"].mean() if len(losses) else 0
        stats["total_pnl"] = trades_df["pnl"].sum()
        stats["sl_exits"] = int((trades_df["exit_reason"] == "SL").sum())
        stats["tgt_exits"] = int((trades_df["exit_reason"] == "TARGET").sum())
        stats["end_exits"] = int((trades_df["exit_reason"] == "END").sum())
        stats["avg_pnl_pct"] = trades_df["pnl_pct"].mean()
        stats["max_win_pct"] = trades_df["pnl_pct"].max()
        stats["max_loss_pct"] = trades_df["pnl_pct"].min()

    if eq_series is not None and len(eq_series) > 0:
        rolling_max = eq_series.cummax()
        drawdown = (eq_series - rolling_max) / rolling_max * 100
        stats["max_drawdown"] = drawdown.min()
        # CAGR
        days = (eq_series.index[-1] - eq_series.index[0]).days
        if days > 0:
            stats["cagr"] = ((final_value / INITIAL_CAPITAL) ** (365.0 / days) - 1) * 100

    # Save summary text
    summary_lines = [
        f"Initial Capital:  {stats['initial_capital']:>15,.0f}",
        f"Final Value:      {stats['final_value']:>15,.2f}",
        f"Total Return:     {stats['total_return']:>14.2f}%",
        f"CAGR:             {stats.get('cagr', 0):>14.2f}%",
        f"Max Drawdown:     {stats.get('max_drawdown', 0):>14.2f}%",
        f"Total Trades:     {stats['total_trades']:>15d}",
        f"Win Rate:         {stats.get('win_rate', 0):>14.2f}%",
        f"Avg Win:          {stats.get('avg_win_pct', 0):>14.2f}%",
        f"Avg Loss:         {stats.get('avg_loss_pct', 0):>14.2f}%",
        f"Total PnL:        {stats.get('total_pnl', 0):>15,.0f}",
        f"SL Exits:         {stats.get('sl_exits', 0):>15d}",
        f"Target Exits:     {stats.get('tgt_exits', 0):>15d}",
        f"End Exits:        {stats.get('end_exits', 0):>15d}",
    ]
    summary_text = "\n".join(summary_lines)
    with open(os.path.join(BACKTEST_REPORTS, "summary.txt"), "w") as f:
        f.write(summary_text)
    logger.info("\n" + summary_text)

    # ── PDF Report ──
    _generate_pdf(stats, trades_df, eq_series, cap_perf)


def _generate_pdf(stats, trades_df, eq_series, cap_perf):
    pdf_path = os.path.join(BACKTEST_REPORTS, "backtest_report.pdf")
    with PdfPages(pdf_path) as pdf:

        # ── Page 1: Summary ──
        fig, ax = plt.subplots(figsize=(11, 8.5))
        ax.axis("off")
        ax.set_title("Backtest Report — Summary", fontsize=20, fontweight="bold", pad=20)

        summary_data = [
            ["Initial Capital", f"{stats['initial_capital']:,.0f}"],
            ["Final Value", f"{stats['final_value']:,.2f}"],
            ["Total Return", f"{stats['total_return']:.2f}%"],
            ["CAGR", f"{stats.get('cagr', 0):.2f}%"],
            ["Max Drawdown", f"{stats.get('max_drawdown', 0):.2f}%"],
            ["Total Trades", f"{stats['total_trades']}"],
            ["Win Rate", f"{stats.get('win_rate', 0):.2f}%"],
            ["Avg Win", f"{stats.get('avg_win_pct', 0):.2f}%"],
            ["Avg Loss", f"{stats.get('avg_loss_pct', 0):.2f}%"],
            ["Max Win", f"{stats.get('max_win_pct', 0):.2f}%"],
            ["Max Loss", f"{stats.get('max_loss_pct', 0):.2f}%"],
            ["Total PnL", f"{stats.get('total_pnl', 0):,.0f}"],
            ["SL Exits", f"{stats.get('sl_exits', 0)}"],
            ["Target Exits", f"{stats.get('tgt_exits', 0)}"],
        ]
        table = ax.table(cellText=summary_data, colLabels=["Metric", "Value"],
                         loc="center", cellLoc="left", colWidths=[0.35, 0.3])
        table.auto_set_font_size(False)
        table.set_fontsize(12)
        table.scale(1, 1.8)
        for (row, col), cell in table.get_celld().items():
            if row == 0:
                cell.set_facecolor("#2c3e50")
                cell.set_text_props(color="white", fontweight="bold")
            elif row % 2 == 0:
                cell.set_facecolor("#ecf0f1")
            cell.set_edgecolor("#bdc3c7")
        plt.tight_layout()
        pdf.savefig(fig)
        plt.close(fig)

        if eq_series is None or len(eq_series) == 0:
            logger.info(f"Saved {pdf_path}")
            return

        # ── Page 2: Equity Curve ──
        fig, ax = plt.subplots(figsize=(14, 6))
        daily_eq = eq_series.resample("D").last().dropna()
        ax.plot(daily_eq.index, daily_eq.values, color="#2980b9", linewidth=1.2)
        ax.axhline(y=stats["initial_capital"], color="#95a5a6", linestyle="--", linewidth=0.8, label="Initial Capital")
        ax.set_title("Equity Curve", fontsize=16, fontweight="bold")
        ax.set_ylabel("Portfolio Value")
        ax.yaxis.set_major_formatter(mticker.FuncFormatter(lambda x, _: f"{x:,.0f}"))
        ax.legend()
        ax.grid(True, alpha=0.3)
        plt.tight_layout()
        pdf.savefig(fig)
        plt.close(fig)

        # ── Page 3: Drawdown ──
        rolling_max = daily_eq.cummax()
        drawdown = (daily_eq - rolling_max) / rolling_max * 100
        fig, ax = plt.subplots(figsize=(14, 5))
        ax.fill_between(drawdown.index, drawdown.values, 0, color="#e74c3c", alpha=0.5)
        ax.plot(drawdown.index, drawdown.values, color="#c0392b", linewidth=0.8)
        ax.set_title("Drawdown (%)", fontsize=16, fontweight="bold")
        ax.set_ylabel("Drawdown %")
        ax.grid(True, alpha=0.3)
        plt.tight_layout()
        pdf.savefig(fig)
        plt.close(fig)

        if trades_df.empty:
            logger.info(f"Saved {pdf_path}")
            return

        # ── Page 4: Monthly Returns Heatmap ──
        trades_df = trades_df.copy()
        trades_df["exit_date"] = pd.to_datetime(trades_df["exit_date"])
        trades_df["month"] = trades_df["exit_date"].dt.to_period("M")
        monthly_pnl = trades_df.groupby("month")["pnl"].sum()
        monthly_pnl.index = monthly_pnl.index.to_timestamp()

        # Build year x month matrix
        monthly_ret = pd.DataFrame({
            "year": monthly_pnl.index.year,
            "month": monthly_pnl.index.month,
            "pnl": monthly_pnl.values,
        })
        pivot = monthly_ret.pivot_table(index="year", columns="month", values="pnl", aggfunc="sum")
        pivot.columns = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
                         "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"][:len(pivot.columns)]

        fig, ax = plt.subplots(figsize=(14, max(4, len(pivot) * 0.8 + 2)))
        max_abs = max(abs(pivot.min().min()), abs(pivot.max().max())) if not pivot.empty else 1
        im = ax.imshow(pivot.values, cmap="RdYlGn", aspect="auto",
                       vmin=-max_abs, vmax=max_abs)
        ax.set_xticks(range(len(pivot.columns)))
        ax.set_xticklabels(pivot.columns)
        ax.set_yticks(range(len(pivot.index)))
        ax.set_yticklabels(pivot.index)
        # Annotate cells
        for i in range(len(pivot.index)):
            for j in range(len(pivot.columns)):
                val = pivot.iloc[i, j]
                if not pd.isna(val):
                    ax.text(j, i, f"{val:,.0f}", ha="center", va="center",
                            fontsize=8, color="black")
        ax.set_title("Monthly PnL Heatmap", fontsize=16, fontweight="bold")
        plt.colorbar(im, ax=ax, shrink=0.8)
        plt.tight_layout()
        pdf.savefig(fig)
        plt.close(fig)

        # ── Page 5: Per-Cap Performance ──
        if cap_perf is not None and not cap_perf.empty:
            fig, axes = plt.subplots(2, 2, figsize=(14, 10))
            fig.suptitle("Per-Cap Performance", fontsize=16, fontweight="bold")

            caps = cap_perf.index.tolist()
            colors = ["#3498db", "#2ecc71", "#e67e22", "#9b59b6", "#e74c3c"][:len(caps)]

            # Total PnL by cap
            axes[0, 0].bar(caps, cap_perf["total_pnl"], color=colors)
            axes[0, 0].set_title("Total PnL by Cap")
            axes[0, 0].yaxis.set_major_formatter(mticker.FuncFormatter(lambda x, _: f"{x:,.0f}"))
            axes[0, 0].tick_params(axis="x", rotation=30)

            # Win Rate by cap
            axes[0, 1].bar(caps, cap_perf["win_rate"], color=colors)
            axes[0, 1].set_title("Win Rate % by Cap")
            axes[0, 1].set_ylim(0, 100)
            axes[0, 1].tick_params(axis="x", rotation=30)

            # Trade count by cap
            axes[1, 0].bar(caps, cap_perf["total_trades"], color=colors)
            axes[1, 0].set_title("Total Trades by Cap")
            axes[1, 0].tick_params(axis="x", rotation=30)

            # SL vs Target exits
            x_pos = range(len(caps))
            w = 0.35
            axes[1, 1].bar([p - w / 2 for p in x_pos], cap_perf["sl_exits"],
                           width=w, label="SL", color="#e74c3c")
            axes[1, 1].bar([p + w / 2 for p in x_pos], cap_perf["tgt_exits"],
                           width=w, label="Target", color="#2ecc71")
            axes[1, 1].set_xticks(list(x_pos))
            axes[1, 1].set_xticklabels(caps, rotation=30)
            axes[1, 1].set_title("SL vs Target Exits")
            axes[1, 1].legend()

            plt.tight_layout()
            pdf.savefig(fig)
            plt.close(fig)

        # ── Page 6: PnL Distribution ──
        fig, axes = plt.subplots(1, 2, figsize=(14, 5))
        fig.suptitle("Trade PnL Distribution", fontsize=16, fontweight="bold")

        # PnL % histogram
        axes[0].hist(trades_df["pnl_pct"], bins=50, color="#3498db", edgecolor="white", alpha=0.8)
        axes[0].axvline(x=0, color="#e74c3c", linestyle="--", linewidth=1)
        axes[0].set_title("PnL % Distribution")
        axes[0].set_xlabel("PnL %")
        axes[0].set_ylabel("Frequency")

        # PnL absolute histogram
        axes[1].hist(trades_df["pnl"], bins=50, color="#2ecc71", edgecolor="white", alpha=0.8)
        axes[1].axvline(x=0, color="#e74c3c", linestyle="--", linewidth=1)
        axes[1].set_title("PnL (Absolute) Distribution")
        axes[1].set_xlabel("PnL")
        axes[1].set_ylabel("Frequency")
        axes[1].xaxis.set_major_formatter(mticker.FuncFormatter(lambda x, _: f"{x:,.0f}"))

        plt.tight_layout()
        pdf.savefig(fig)
        plt.close(fig)

        # ── Page 7: Cumulative PnL ──
        trades_sorted = trades_df.sort_values("exit_date")
        cum_pnl = trades_sorted["pnl"].cumsum()

        fig, ax = plt.subplots(figsize=(14, 5))
        ax.plot(trades_sorted["exit_date"].values, cum_pnl.values,
                color="#2980b9", linewidth=1.2)
        ax.axhline(y=0, color="#95a5a6", linestyle="--", linewidth=0.8)
        ax.set_title("Cumulative PnL Over Trades", fontsize=16, fontweight="bold")
        ax.set_ylabel("Cumulative PnL")
        ax.yaxis.set_major_formatter(mticker.FuncFormatter(lambda x, _: f"{x:,.0f}"))
        ax.grid(True, alpha=0.3)
        plt.tight_layout()
        pdf.savefig(fig)
        plt.close(fig)

        # ── Page 8: Top Winners & Losers ──
        fig, axes = plt.subplots(1, 2, figsize=(14, 6))
        fig.suptitle("Top 15 Winners & Losers", fontsize=16, fontweight="bold")

        top_wins = trades_df.nlargest(15, "pnl")
        top_losses = trades_df.nsmallest(15, "pnl")

        axes[0].barh(range(len(top_wins)), top_wins["pnl"].values, color="#2ecc71")
        axes[0].set_yticks(range(len(top_wins)))
        axes[0].set_yticklabels(top_wins["symbol"].values, fontsize=9)
        axes[0].set_title("Top Winners")
        axes[0].xaxis.set_major_formatter(mticker.FuncFormatter(lambda x, _: f"{x:,.0f}"))
        axes[0].invert_yaxis()

        axes[1].barh(range(len(top_losses)), top_losses["pnl"].values, color="#e74c3c")
        axes[1].set_yticks(range(len(top_losses)))
        axes[1].set_yticklabels(top_losses["symbol"].values, fontsize=9)
        axes[1].set_title("Top Losers")
        axes[1].xaxis.set_major_formatter(mticker.FuncFormatter(lambda x, _: f"{x:,.0f}"))
        axes[1].invert_yaxis()

        plt.tight_layout()
        pdf.savefig(fig)
        plt.close(fig)

    logger.info(f"Saved {pdf_path}")


if __name__ == "__main__":
    run_backtest()
