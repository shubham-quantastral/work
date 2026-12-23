"""Performance stats + PDF report for the VAH breakout backtest."""
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.colors import TwoSlopeNorm
import numpy as np
import pandas as pd

import config

TRADING_DAYS_PER_YEAR = config.TRADING_DAYS_PER_YEAR
MAX_POSITIONS = config.MAX_POSITIONS
COST_BPS = config.COST_BPS

HEADER_COLOR = "#1b2a44"
ROW_ALT_COLOR = "#eef1f6"
GREEN = "#1a7f37"
RED = "#c0392b"
BLUE = "#1f6feb"
ORANGE = "#d9822b"


def _config_date_or(value, default_label):
    return value if value is not None else default_label


def _max_drawdown_series(eq: pd.Series) -> pd.Series:
    return eq / eq.cummax() - 1


def compute_stats(equity_curve: pd.DataFrame, trade_log: pd.DataFrame,
                   holdings: pd.DataFrame | None = None, spy_daily: pd.Series | None = None) -> dict:
    eq = equity_curve["equity"]
    daily_ret = eq.pct_change().dropna()

    n_years = (eq.index[-1] - eq.index[0]).days / 365.25 if len(eq) > 1 else np.nan
    total_return = eq.iloc[-1] / eq.iloc[0] - 1
    cagr = (eq.iloc[-1] / eq.iloc[0]) ** (1 / n_years) - 1 if n_years and n_years > 0 else np.nan

    ann_vol = daily_ret.std() * np.sqrt(TRADING_DAYS_PER_YEAR)
    sharpe = (daily_ret.mean() * TRADING_DAYS_PER_YEAR) / ann_vol if ann_vol else np.nan

    downside = daily_ret.clip(upper=0)
    downside_dev = downside.std() * np.sqrt(TRADING_DAYS_PER_YEAR)
    sortino = (daily_ret.mean() * TRADING_DAYS_PER_YEAR) / downside_dev if downside_dev else np.nan

    drawdown = _max_drawdown_series(eq)
    max_dd_pct = drawdown.min()
    max_dd_dollar = (eq.cummax() - eq).max()
    calmar = cagr / abs(max_dd_pct) if max_dd_pct else np.nan

    yearly_last = eq.resample("YE").last()
    yearly_ret = yearly_last.pct_change()
    yearly_ret.iloc[0] = yearly_last.iloc[0] / eq.iloc[0] - 1
    yearly_dd = drawdown.resample("YE").min()

    monthly_last = eq.resample("ME").last()
    monthly_ret = monthly_last.pct_change()
    monthly_ret.iloc[0] = monthly_last.iloc[0] / eq.iloc[0] - 1
    monthly_dd = drawdown.resample("ME").min()
    positive_months = int((monthly_ret > 0).sum())
    total_months = int(monthly_ret.count())

    n_trades = len(trade_log)
    n_open = len(holdings) if holdings is not None else 0
    if n_trades:
        wins = trade_log[trade_log["pnl"] > 0]
        losers = trade_log[trade_log["pnl"] <= 0]
        win_rate = len(wins) / n_trades * 100
        gross_win = wins["pnl"].sum()
        gross_loss = losers["pnl"].sum()
        profit_factor = gross_win / abs(gross_loss) if gross_loss else np.nan
        total_pnl = trade_log["pnl"].sum()
        avg_pnl = trade_log["pnl"].mean()
        avg_win = wins["pnl"].mean() if len(wins) else np.nan
        avg_loss = losers["pnl"].mean() if len(losers) else np.nan
        max_win = trade_log["pnl"].max()
        max_loss = trade_log["pnl"].min()
        avg_holding_days = trade_log["holding_days"].mean()
        time_exits = int((trade_log["exit_reason"] == "time_exit").sum())
        stop_exits = int((trade_log["exit_reason"] == "stop_loss").sum())
        entry_cost = (trade_log["shares"] * trade_log["entry_price"] * COST_BPS).sum()
        exit_cost = (trade_log["shares"] * trade_log["exit_price"] * COST_BPS).sum()
        total_costs = entry_cost + exit_cost
    else:
        win_rate = profit_factor = total_pnl = avg_pnl = avg_win = avg_loss = np.nan
        max_win = max_loss = avg_holding_days = np.nan
        time_exits = stop_exits = 0
        total_costs = 0.0

    if holdings is not None and not holdings.empty:
        total_costs += (holdings["shares"] * holdings["entry_price"] * COST_BPS).sum()

    avg_positions_held = equity_curve["n_positions"].mean()
    days_fully_invested = (equity_curve["n_positions"] >= MAX_POSITIONS).mean() * 100
    exposure_pct = (equity_curve["positions_value"] / equity_curve["equity"] * 100)
    avg_exposure_pct = exposure_pct.mean()

    spy_stats = {}
    if spy_daily is not None and len(spy_daily) > 1:
        spy_aligned = spy_daily.reindex(eq.index).ffill().dropna()
        if len(spy_aligned) > 1:
            spy_norm = spy_aligned / spy_aligned.iloc[0] * eq.iloc[0]
            spy_years = (spy_aligned.index[-1] - spy_aligned.index[0]).days / 365.25
            spy_total_return = spy_aligned.iloc[-1] / spy_aligned.iloc[0] - 1
            spy_cagr = (spy_aligned.iloc[-1] / spy_aligned.iloc[0]) ** (1 / spy_years) - 1 if spy_years > 0 else np.nan
            spy_dd = _max_drawdown_series(spy_aligned).min()
            spy_stats = {
                "spy_equity_curve": spy_norm,
                "spy_cagr_pct": spy_cagr * 100,
                "spy_total_return_pct": spy_total_return * 100,
                "spy_max_drawdown_pct": spy_dd * 100,
            }

    return {
        "start_date": eq.index[0].date(),
        "end_date": eq.index[-1].date(),
        "starting_equity": eq.iloc[0],
        "ending_equity": eq.iloc[-1],
        "total_return_pct": total_return * 100,
        "cagr_pct": cagr * 100,
        "ann_vol_pct": ann_vol * 100,
        "sharpe": sharpe,
        "sortino": sortino,
        "max_drawdown_pct": max_dd_pct * 100,
        "max_drawdown_dollar": max_dd_dollar,
        "calmar": calmar,
        "n_trades": n_trades,
        "n_open": n_open,
        "win_rate_pct": win_rate,
        "profit_factor": profit_factor,
        "total_pnl": total_pnl,
        "avg_pnl": avg_pnl,
        "avg_win": avg_win,
        "avg_loss": avg_loss,
        "max_win": max_win,
        "max_loss": max_loss,
        "n_winners": int(len(wins)) if n_trades else 0,
        "n_losers": int(len(losers)) if n_trades else 0,
        "positive_months": positive_months,
        "total_months": total_months,
        "time_exits": time_exits,
        "stop_exits": stop_exits,
        "avg_holding_days": avg_holding_days,
        "avg_positions_held": avg_positions_held,
        "days_fully_invested_pct": days_fully_invested,
        "avg_exposure_pct": avg_exposure_pct,
        "total_costs": total_costs,
        "yearly_returns": yearly_ret * 100,
        "yearly_drawdowns": yearly_dd * 100,
        "monthly_returns": monthly_ret * 100,
        "monthly_drawdowns": monthly_dd * 100,
        **spy_stats,
    }


def _styled_table(ax, col_labels, cell_text, col_colors=None, header_color=HEADER_COLOR,
                   fontsize=9, scale_y=1.6):
    ax.axis("off")
    table = ax.table(cellText=cell_text, colLabels=col_labels, loc="center", cellLoc="center")
    table.auto_set_font_size(False)
    table.set_fontsize(fontsize)
    table.scale(1, scale_y)

    n_rows = len(cell_text)
    n_cols = len(col_labels)
    for (row, col), cell in table.get_celld().items():
        cell.set_edgecolor("#d0d5dd")
        if row == 0:
            cell.set_facecolor(header_color)
            cell.set_text_props(color="white", weight="bold")
        else:
            cell.set_facecolor(ROW_ALT_COLOR if row % 2 == 0 else "white")
            if col_colors is not None and (row - 1, col) in col_colors:
                cell.set_text_props(color=col_colors[(row - 1, col)], weight="bold")
    return table


def _metric_rows(stats: dict) -> list:
    return [
        ("Initial Capital", f"${stats['starting_equity']:,.0f}"),
        ("Final Equity", f"${stats['ending_equity']:,.0f}"),
        ("Total Return", f"{stats['total_return_pct']:.2f}%"),
        ("CAGR", f"{stats['cagr_pct']:.2f}%"),
        ("Sharpe Ratio", f"{stats['sharpe']:.2f}"),
        ("Sortino Ratio", f"{stats['sortino']:.2f}"),
        ("Ann. Volatility", f"{stats['ann_vol_pct']:.1f}%"),
        ("Max Drawdown (%)", f"{stats['max_drawdown_pct']:.2f}%"),
        ("Max Drawdown ($)", f"${stats['max_drawdown_dollar']:,.0f}"),
        ("Calmar Ratio", f"{stats['calmar']:.2f}"),
        ("Total Trades", f"{stats['n_trades']}"),
        ("Win Rate", f"{stats['win_rate_pct']:.1f}%"),
        ("Profit Factor", f"{stats['profit_factor']:.2f}"),
        ("Total PnL (closed)", f"${stats['total_pnl']:,.0f}"),
        ("Avg PnL / Trade", f"${stats['avg_pnl']:,.0f}"),
        ("Avg Win", f"${stats['avg_win']:,.0f}"),
        ("Avg Loss", f"-${abs(stats['avg_loss']):,.0f}"),
        ("Max Win", f"${stats['max_win']:,.0f}"),
        ("Max Loss", f"-${abs(stats['max_loss']):,.0f}"),
        ("Winners / Losers", f"{stats['n_winners']} / {stats['n_losers']}"),
        ("Positive Months", f"{stats['positive_months']}/{stats['total_months']}"),
        ("Time Exits / Stop Exits / Open", f"{stats['time_exits']} / {stats['stop_exits']} / {stats['n_open']}"),
        ("Avg Positions Held", f"{stats['avg_positions_held']:.2f}"),
        ("Days Fully Invested", f"{stats['days_fully_invested_pct']:.1f}%"),
        ("Total Costs Paid", f"${stats['total_costs']:,.0f}"),
    ]


def build_pdf_report(path: str, equity_curve: pd.DataFrame, trade_log: pd.DataFrame,
                      holdings: pd.DataFrame, stats: dict, symbols_df: pd.DataFrame):
    eq = equity_curve["equity"]
    drawdown = _max_drawdown_series(eq) * 100

    with PdfPages(path) as pdf:
        # Page 1: title + key statistics table
        fig = plt.figure(figsize=(8.5, 11))
        fig.suptitle("VAH Breakout Backtest — Report", fontsize=18, fontweight="bold", y=0.97)
        categories = ", ".join(sorted(symbols_df["category"].unique()))
        subtitle = (
            f"Universe: {len(symbols_df)} leveraged ETFs ({categories}, long only)   "
            f"Period: {stats['start_date']} -> {stats['end_date']}\n"
            f"Book: up to {MAX_POSITIONS} positions, {config.POSITION_PCT * 100:.0f}% equity each   "
            f"Exit: {config.TIME_EXIT_DAYS}-day time limit or {(1 - config.STOP_LOSS_MULT) * 100:.0f}% stop   "
            f"Cost: {COST_BPS * 10000:.0f} bps/side\n"
            f"Signal: quarterly VAH/VAL breakout (40-bin, 70% value area), ranked by "
            f"{config.RS_LOOKBACK_DAYS}-day RS vs SPY"
        )
        fig.text(0.5, 0.92, subtitle, ha="center", va="top", fontsize=8.5, color="#444")

        rows = _metric_rows(stats)
        if "spy_cagr_pct" in stats:
            rows += [
                ("SPY CAGR", f"{stats['spy_cagr_pct']:.2f}%"),
                ("SPY Total Return", f"{stats['spy_total_return_pct']:.2f}%"),
                ("SPY Max Drawdown", f"{stats['spy_max_drawdown_pct']:.2f}%"),
            ]
        highlight_labels = ("Total Return", "CAGR", "Total PnL (closed)", "Avg PnL / Trade",
                            "SPY Total Return", "SPY CAGR")
        col_colors = {
            (i, 1): (RED if value.strip().startswith("-") else GREEN)
            for i, (label, value) in enumerate(rows)
            if label in highlight_labels
        }

        ax = fig.add_axes([0.08, 0.03, 0.84, 0.78])
        _styled_table(ax, ["Metric", "Value"], rows, col_colors=col_colors, fontsize=8.5, scale_y=1.35)
        pdf.savefig(fig)
        plt.close(fig)

        # Page 2: equity curve (log scale, vs SPY) + drawdown
        fig, axes = plt.subplots(2, 1, figsize=(11, 8.5), sharex=True,
                                  gridspec_kw={"height_ratios": [2, 1]})
        axes[0].plot(eq.index, eq.values, color=BLUE, label="Strategy", linewidth=1.2)
        axes[0].fill_between(eq.index, eq.values, stats["starting_equity"], color=BLUE, alpha=0.08)
        if "spy_equity_curve" in stats:
            spy_curve = stats["spy_equity_curve"]
            axes[0].plot(spy_curve.index, spy_curve.values, color=ORANGE, label="SPY buy&hold", linewidth=1.0)
        axes[0].axhline(stats["starting_equity"], color="gray", linestyle="--", linewidth=0.8, label="Initial Capital")
        axes[0].set_yscale("log")
        axes[0].set_ylabel("Equity ($)")
        axes[0].set_title("Equity Curve", fontweight="bold")
        axes[0].legend(loc="upper left", fontsize=8)
        axes[0].grid(alpha=0.3)

        axes[1].fill_between(drawdown.index, drawdown.values, 0, color=RED, alpha=0.5)
        axes[1].set_title("Drawdown (%)", fontweight="bold")
        axes[1].set_ylabel("Drawdown %")
        axes[1].grid(alpha=0.3)
        fig.tight_layout(rect=[0, 0, 1, 0.98])
        pdf.savefig(fig)
        plt.close(fig)

        # Page 3: open positions + capital invested exposure
        fig, axes = plt.subplots(2, 1, figsize=(11, 8.5))
        axes[0].fill_between(equity_curve.index, equity_curve["n_positions"], color=GREEN, alpha=0.35)
        axes[0].plot(equity_curve.index, equity_curve["n_positions"], color=GREEN, linewidth=0.8)
        axes[0].set_title("Open Positions", fontweight="bold")
        axes[0].set_ylabel("# positions")
        axes[0].grid(alpha=0.3)

        exposure_pct = equity_curve["positions_value"] / equity_curve["equity"] * 100
        axes[1].fill_between(equity_curve.index, exposure_pct, color=GREEN, alpha=0.35)
        axes[1].plot(equity_curve.index, exposure_pct, color=GREEN, linewidth=0.8)
        avg_exp = exposure_pct.mean()
        axes[1].axhline(avg_exp, color="gray", linestyle="--", linewidth=0.8, label=f"avg {avg_exp:.0f}%")
        axes[1].set_title("Capital Invested (% of equity)", fontweight="bold")
        axes[1].set_ylabel("Exposure %")
        axes[1].legend(loc="lower left", fontsize=8)
        axes[1].grid(alpha=0.3)
        fig.tight_layout()
        pdf.savefig(fig)
        plt.close(fig)

        # Page 4: monthly returns heatmap
        _monthly_heatmap(pdf, stats["monthly_returns"], "Monthly Returns Heatmap (%)",
                          cmap="RdYlGn", center=0)

        # Page 5: monthly max drawdown heatmap
        _monthly_heatmap(pdf, stats["monthly_drawdowns"], "Monthly Max Drawdown Heatmap (%)",
                          cmap="Reds_r", center=None)

        # Page 6: year-by-year performance table
        fig = plt.figure(figsize=(8.5, 11))
        fig.suptitle("Year-by-Year Performance", fontsize=16, fontweight="bold", y=0.75)
        yearly_ret = stats["yearly_returns"]
        yearly_dd = stats["yearly_drawdowns"]
        yr_rows = [
            (str(y.year), f"{r:+.1f}%", f"{d:.1f}%")
            for y, r, d in zip(yearly_ret.index, yearly_ret.values, yearly_dd.values)
        ]
        yr_colors = {(i, 1): (GREEN if r.startswith("+") else RED) for i, (_, r, _) in enumerate(yr_rows)}
        ax = fig.add_axes([0.2, 0.35, 0.6, 0.3])
        _styled_table(ax, ["Year", "Return", "Max Drawdown"], yr_rows, col_colors=yr_colors,
                      fontsize=10, scale_y=1.6)
        pdf.savefig(fig)
        plt.close(fig)

        # Page 7: PnL distribution + rolling win rate
        fig, axes = plt.subplots(1, 2, figsize=(11, 6))
        if not trade_log.empty:
            axes[0].hist(trade_log["pnl"], bins=30, color=BLUE, edgecolor="white")
            mean_pnl = trade_log["pnl"].mean()
            axes[0].axvline(mean_pnl, color=GREEN, linestyle="--", label=f"Mean: ${mean_pnl:,.0f}")
            axes[0].legend(fontsize=8)
        axes[0].set_title("PnL Distribution (All Trades)", fontweight="bold")
        axes[0].set_xlabel("PnL ($)")
        axes[0].set_ylabel("Count")
        axes[0].grid(alpha=0.3)

        if len(trade_log) >= 5:
            sorted_trades = trade_log.sort_values("exit_date").reset_index(drop=True)
            win = (sorted_trades["pnl"] > 0).astype(float)
            window = min(20, len(sorted_trades))
            rolling_wr = win.rolling(window, min_periods=window).mean() * 100
            dates = pd.to_datetime(sorted_trades["exit_date"])
            axes[1].plot(dates, rolling_wr, color=ORANGE, linewidth=1.0)
            axes[1].fill_between(dates, rolling_wr, 50, where=(rolling_wr >= 50), color=GREEN, alpha=0.3)
            axes[1].fill_between(dates, rolling_wr, 50, where=(rolling_wr < 50), color=RED, alpha=0.3)
            axes[1].axhline(50, color="gray", linestyle="--", linewidth=0.8)
        axes[1].set_title(f"Rolling Win Rate ({min(20, len(trade_log))}-trade)", fontweight="bold")
        axes[1].set_ylabel("Win Rate %")
        axes[1].set_ylim(0, 100)
        axes[1].grid(alpha=0.3)
        fig.tight_layout()
        pdf.savefig(fig)
        plt.close(fig)

        # Page 8: cumulative PnL + top/bottom symbols
        fig, axes = plt.subplots(1, 2, figsize=(11, 6))
        if not trade_log.empty:
            sorted_trades = trade_log.sort_values("exit_date").reset_index(drop=True)
            cum_pnl = sorted_trades["pnl"].cumsum()
            axes[0].plot(range(1, len(cum_pnl) + 1), cum_pnl, color=BLUE)
            axes[0].fill_between(range(1, len(cum_pnl) + 1), cum_pnl, 0, color=BLUE, alpha=0.15)
            axes[0].axhline(0, color="gray", linewidth=0.8)

            by_symbol = trade_log.groupby("symbol")["pnl"].sum().sort_values()
            n_each = min(5, len(by_symbol) // 2 + 1)
            combined = pd.concat([by_symbol.head(n_each), by_symbol.tail(n_each)]).drop_duplicates()
            combined = combined.sort_values()
            colors = [GREEN if v >= 0 else RED for v in combined.values]
            axes[1].barh(range(len(combined)), combined.values, color=colors)
            axes[1].set_yticks(range(len(combined)))
            axes[1].set_yticklabels(combined.index)
            axes[1].invert_yaxis()
            for i, v in enumerate(combined.values):
                axes[1].text(v, i, f" ${v:,.0f}", va="center",
                             ha="left" if v >= 0 else "right", fontsize=7)
        axes[0].set_title("Cumulative PnL", fontweight="bold")
        axes[0].set_xlabel("Trade #")
        axes[0].set_ylabel("Cumulative PnL ($)")
        axes[0].grid(alpha=0.3)
        axes[1].set_title("Top / Bottom Symbols by Total PnL", fontweight="bold")
        axes[1].set_xlabel("Total PnL ($)")
        axes[1].grid(alpha=0.3, axis="x")
        fig.tight_layout()
        pdf.savefig(fig)
        plt.close(fig)

        # Page 9: current holdings table
        fig, ax = plt.subplots(figsize=(8.5, 11))
        ax.axis("off")
        ax.set_title(f"Current Holdings as of {stats['end_date']}", loc="left", fontweight="bold")
        if not holdings.empty:
            display = holdings.copy()
            display["entry_price"] = display["entry_price"].map(lambda x: f"{x:.2f}")
            display["shares"] = display["shares"].map(lambda x: f"{x:.1f}")
            display["last_close"] = display["last_close"].map(lambda x: f"{x:.2f}")
            display["market_value"] = display["market_value"].map(lambda x: f"{x:,.0f}")
            display["unrealized_return_pct"] = display["unrealized_return_pct"].map(lambda x: f"{x:.1f}%")
            display["stop_price"] = display["stop_price"].map(lambda x: f"{x:.2f}")
            cols = ["symbol", "entry_date", "entry_price", "shares", "last_close",
                    "market_value", "unrealized_return_pct", "stop_price", "days_held"]
            _styled_table(ax, cols, display[cols].values.tolist(), fontsize=8, scale_y=1.5)
        else:
            ax.text(0.02, 0.9, "No open positions.", transform=ax.transAxes)
        pdf.savefig(fig)
        plt.close(fig)


def _monthly_heatmap(pdf, monthly_series: pd.Series, title: str, cmap: str, center):
    df = monthly_series.to_frame("value")
    df["year"] = df.index.year
    df["month"] = df.index.month
    pivot = df.pivot(index="year", columns="month", values="value")
    pivot = pivot.reindex(columns=range(1, 13))
    month_labels = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

    fig, ax = plt.subplots(figsize=(11, max(4, 0.6 * len(pivot) + 2)))
    values = pivot.values.astype(float)
    if center is not None:
        vmax = np.nanmax(np.abs(values)) if np.any(~np.isnan(values)) else 1
        norm = TwoSlopeNorm(vmin=-vmax, vcenter=center, vmax=vmax)
        im = ax.imshow(values, cmap=cmap, norm=norm, aspect="auto")
    else:
        im = ax.imshow(values, cmap=cmap, aspect="auto")

    ax.set_xticks(range(12))
    ax.set_xticklabels(month_labels)
    ax.set_yticks(range(len(pivot)))
    ax.set_yticklabels(pivot.index)
    ax.set_title(title, fontweight="bold")

    for i in range(values.shape[0]):
        for j in range(values.shape[1]):
            v = values[i, j]
            if not np.isnan(v):
                ax.text(j, i, f"{v:.1f}%", ha="center", va="center", fontsize=7)

    fig.colorbar(im, ax=ax, fraction=0.03, pad=0.02)
    fig.tight_layout()
    pdf.savefig(fig)
    plt.close(fig)
