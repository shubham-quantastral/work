import matplotlib
matplotlib.use("Agg")

import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.ticker import FuncFormatter

import config
from metrics import compute_drawdown

MONTH_LABELS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def _money(value) -> str:
    if pd.isna(value):
        return "-"
    sign = "-" if value < 0 else ""
    return f"{sign}₹{abs(value):,.0f}"


def _money_short(value, _pos=None) -> str:
    abs_v = abs(value)
    sign = "-" if value < 0 else ""
    if abs_v >= 1e7:
        return f"{sign}₹{abs_v / 1e7:.2f}Cr"
    if abs_v >= 1e5:
        return f"{sign}₹{abs_v / 1e5:.2f}L"
    return f"{sign}₹{abs_v:,.0f}"


def _lakh(value, _pos=None) -> str:
    return f"{value / 1e5:.1f}L"


def _closed_trades(trade_log_df: pd.DataFrame) -> pd.DataFrame:
    if trade_log_df.empty:
        return trade_log_df
    return trade_log_df[trade_log_df["days_held"] != "open"]


def cost_label() -> str:
    if config.COST_MODEL == "flat":
        base = f"flat {config.TRANSACTION_COST_BPS}bps per side"
    else:
        base = "India ETF actual (STT/exch/SEBI/GST/stamp/DP, Rs 0 brokerage)"
    return base + (f" + {config.SLIPPAGE_BPS}bps slippage" if config.SLIPPAGE_BPS else "")


def _summary_page(pdf: PdfPages, metrics: dict, title: str):
    fig = plt.figure(figsize=(8.27, 11.69))
    fig.suptitle(f"Backtest Summary - {title}", fontsize=18, fontweight="bold", y=0.95)
    ax = fig.add_axes((0.05, 0.08, 0.9, 0.8))
    ax.axis("off")

    ex = metrics["exit_counts"]
    rows = [
        ("Initial Capital", _money(metrics["start_value"])),
        ("Final Equity", _money(metrics["end_value"])),
        ("Growth of ₹1", f"{metrics['growth_of_1']:.2f}"),
        ("Total Return", f"{metrics['total_return']:.2%}"),
        ("CAGR", f"{metrics['cagr_calendar']:.2%}"),
        ("Sharpe Ratio (full)", f"{metrics['sharpe']:.2f}"),
        ("Sharpe Oct-23 -> Dec-24 / Jan-25 -> end", f"{metrics['sharpe_oct23_dec24']:.2f} / {metrics['sharpe_jan25_end']:.2f}"),
        ("Max Drawdown (%)", f"{metrics['max_drawdown_pct']:.2%}"),
        ("Max Drawdown (₹)", _money(metrics["max_drawdown_rupees"])),
        ("Total Trades (closed)", f"{metrics['total_trades']:,}"),
        ("Rotation Positions / Reversal Trades", f"{metrics['rotation_positions']} / {metrics['reversal_trades']}"),
        ("Win Rate (all / reversal)", f"{metrics['win_rate']:.1%} / {metrics['reversal_win_rate']:.1%}"
         if metrics["reversal_trades"] else f"{metrics['win_rate']:.1%} / -"),
        ("Profit Factor", f"{metrics['profit_factor']:.2f}"),
        ("Total PnL", _money(metrics["total_pnl"])),
        ("Avg PnL/Trade", _money(metrics["avg_pnl_per_trade"])),
        ("Avg Win / Avg Loss", f"{_money(metrics['avg_win'])} / {_money(metrics['avg_loss'])}"),
        ("Max Win / Max Loss", f"{_money(metrics['max_win'])} / {_money(metrics['max_loss'])}"),
        ("Winners / Losers", f"{metrics['winners']} / {metrics['losers']}"),
        ("Positive Months", f"{metrics['positive_months']}/{metrics['total_months']}"),
        ("Rebalance / Stop / Target / Time Exits",
         f"{ex.get('REBALANCE_EXIT', 0)} / {ex.get('STOP_LOSS_EXIT', 0)} / {ex.get('TARGET_EXIT', 0)} / {ex.get('TIME_EXIT', 0)}"),
        ("Total Fees Paid", _money(metrics["total_fees_paid"])),
        ("Avg Exposure (non-cash)", f"{metrics['avg_exposure']:.1%}"),
        ("Days Risk-on / Reversal Capital in Use", f"{metrics['pct_days_risk_on']:.1%} / {metrics['pct_days_reversal']:.1%}"),
    ]

    table = ax.table(cellText=rows, colLabels=["Metric", "Value"], cellLoc="center",
                      colLoc="center", loc="upper center", bbox=[0.0, 0.15, 1.0, 0.8])
    table.auto_set_font_size(False)
    table.set_fontsize(10)
    for (r, c), cell in table.get_celld().items():
        cell.set_edgecolor("#dddddd")
        if r == 0:
            cell.set_facecolor("#2c3e50")
            cell.set_text_props(color="white", fontweight="bold")
        else:
            cell.set_facecolor("#f4f6f7" if r % 2 == 0 else "white")

    subtitle = (
        f"Universe: core + sectoral/thematic NSE ETFs (₹1 Cr liquidity)   Period: "
        f"{metrics['start_date'].date()} -> {metrics['end_date'].date()}\n"
        f"Rotation: weekly (signal Fri close, execute next close)   Reversal POC: {config.REVERSAL_POC_SOURCE}   "
        f"Cost: {cost_label()}   Idle cash: {config.CASH_RATE:.0%}/yr"
    )
    ax.text(0.5, 0.02, subtitle, transform=ax.transAxes, ha="center", va="bottom", fontsize=8, color="#555555")

    pdf.savefig(fig)
    plt.close(fig)


def _equity_drawdown_page(pdf: PdfPages, equity_df: pd.DataFrame, metrics: dict):
    portfolio_value = equity_df["portfolio_value"]
    drawdown = compute_drawdown(portfolio_value) * 100

    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(11.69, 8.27), sharex=True,
                                    gridspec_kw={"height_ratios": [2, 1]})

    ax1.plot(equity_df.index, portfolio_value, color="#1f77b4", linewidth=1.2)
    ax1.fill_between(equity_df.index, portfolio_value, metrics["start_value"], color="#1f77b4", alpha=0.15)
    ax1.axhline(metrics["start_value"], color="gray", linestyle="--", linewidth=1, label="Initial Capital")
    ax1.yaxis.set_major_formatter(FuncFormatter(_money_short))
    ax1.set_title("Equity Curve", fontsize=14, fontweight="bold")
    ax1.set_ylabel("Equity (₹)")
    ax1.legend(loc="upper left")
    ax1.grid(True, alpha=0.3)

    ax2.fill_between(equity_df.index, drawdown, 0, color="#d62728", alpha=0.5)
    ax2.plot(equity_df.index, drawdown, color="#8b0000", linewidth=0.8)
    ax2.set_title("Drawdown (%)", fontsize=14, fontweight="bold")
    ax2.set_ylabel("Drawdown %")
    ax2.grid(True, alpha=0.3)

    fig.tight_layout()
    pdf.savefig(fig)
    plt.close(fig)


def _regime_exposure_page(pdf: PdfPages, equity_df: pd.DataFrame):
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(11.69, 8.27), sharex=True,
                                    gridspec_kw={"height_ratios": [2, 1]})

    gauge = equity_df["gauge"] * 100
    ax1.plot(equity_df.index, gauge, color="#1f77b4", linewidth=1, label="Regime gauge (median return %)")
    ax1.axhline(0, color="#d62728", linestyle="--", linewidth=0.8, label="Risk-off below 0")
    ax1.fill_between(equity_df.index, gauge.min(), gauge.max(), where=equity_df["washout"],
                     color="#ff7f0e", alpha=0.12, label="Washout ON (gauge = Breadth-15)")
    ax1.set_title("Market Regime Gauge (Breadth-63 / Breadth-15)", fontsize=14, fontweight="bold")
    ax1.set_ylabel("Median stock return %")
    ax1.legend(loc="upper left", fontsize=8)
    ax1.grid(True, alpha=0.3)

    rot = equity_df["rotation_value"] / equity_df["portfolio_value"] * 100
    rev = equity_df["reversal_value"] / equity_df["portfolio_value"] * 100
    ax2.stackplot(equity_df.index, rot, rev, colors=["#2ca02c", "#9467bd"], alpha=0.4,
                  labels=["Rotation ETFs", "Reversal positions"])
    ax2.set_title("Capital Allocation (rest in LIQUIDBEES / cash)", fontsize=14, fontweight="bold")
    ax2.set_ylabel("% of equity")
    ax2.set_ylim(0, 105)
    ax2.legend(loc="lower left", fontsize=8)
    ax2.grid(True, alpha=0.3)

    fig.tight_layout()
    pdf.savefig(fig)
    plt.close(fig)


def _monthly_heatmap_page(pdf: PdfPages, equity_df: pd.DataFrame):
    monthly = equity_df["portfolio_value"].resample("ME").last()
    monthly_returns = monthly.pct_change()
    monthly_returns.iloc[0] = monthly.iloc[0] / equity_df["portfolio_value"].iloc[0] - 1.0

    df = monthly_returns.to_frame("ret")
    df["year"] = df.index.year
    df["month"] = df.index.month
    pivot = (df.pivot(index="year", columns="month", values="ret") * 100).reindex(columns=range(1, 13))

    fig, ax = plt.subplots(figsize=(11.69, max(4, 0.6 * len(pivot) + 2)))
    finite = pivot.values[~np.isnan(pivot.values)]
    vmax = max(abs(finite.min()), abs(finite.max()), 1.0) if len(finite) else 1.0
    im = ax.imshow(pivot.values, cmap="RdYlGn", vmin=-vmax, vmax=vmax, aspect="auto")

    ax.set_xticks(range(12))
    ax.set_xticklabels(MONTH_LABELS)
    ax.set_yticks(range(len(pivot.index)))
    ax.set_yticklabels(pivot.index)

    for i in range(pivot.shape[0]):
        for j in range(pivot.shape[1]):
            val = pivot.values[i, j]
            if not np.isnan(val):
                ax.text(j, i, f"{val:.1f}%", ha="center", va="center", fontsize=8, fontweight="bold")

    ax.set_title("Monthly Returns Heatmap (%)", fontsize=14, fontweight="bold")
    fig.colorbar(im, ax=ax, label="Return %")
    fig.tight_layout()
    pdf.savefig(fig)
    plt.close(fig)


def _period_max_drawdown(portfolio_value: pd.Series, freq: str) -> pd.Series:
    """Worst intraperiod drawdown (%) in each period, measured against the all-time running
    peak (not reset per period) -- e.g. a month that opens already 20% off the peak and drifts
    to 25% off reports -25%, matching how compute_drawdown/max_drawdown_pct works elsewhere."""
    return compute_drawdown(portfolio_value).resample(freq).min() * 100


def _monthly_drawdown_heatmap_page(pdf: PdfPages, equity_df: pd.DataFrame):
    monthly_dd = _period_max_drawdown(equity_df["portfolio_value"], "ME")

    df = monthly_dd.to_frame("dd")
    df["year"] = df.index.year
    df["month"] = df.index.month
    pivot = df.pivot(index="year", columns="month", values="dd").reindex(columns=range(1, 13))

    fig, ax = plt.subplots(figsize=(11.69, max(4, 0.6 * len(pivot) + 2)))
    finite = pivot.values[~np.isnan(pivot.values)]
    vmin = min(finite.min(), -1.0) if len(finite) else -1.0
    im = ax.imshow(pivot.values, cmap="Reds_r", vmin=vmin, vmax=0, aspect="auto")

    ax.set_xticks(range(12))
    ax.set_xticklabels(MONTH_LABELS)
    ax.set_yticks(range(len(pivot.index)))
    ax.set_yticklabels(pivot.index)

    for i in range(pivot.shape[0]):
        for j in range(pivot.shape[1]):
            val = pivot.values[i, j]
            if not np.isnan(val):
                ax.text(j, i, f"{val:.1f}%", ha="center", va="center", fontsize=8, fontweight="bold")

    ax.set_title("Monthly Max Drawdown Heatmap (%)", fontsize=14, fontweight="bold")
    fig.colorbar(im, ax=ax, label="Max Drawdown %")
    fig.tight_layout()
    pdf.savefig(fig)
    plt.close(fig)


def _yearly_summary_page(pdf: PdfPages, equity_df: pd.DataFrame):
    portfolio_value = equity_df["portfolio_value"]
    yearly_value = portfolio_value.resample("YE").last()
    yearly_returns = yearly_value.pct_change()
    yearly_returns.iloc[0] = yearly_value.iloc[0] / portfolio_value.iloc[0] - 1.0
    yearly_dd = _period_max_drawdown(portfolio_value, "YE")

    fig = plt.figure(figsize=(8.27, 11.69))
    fig.suptitle("Year-by-Year Performance", fontsize=20, fontweight="bold", y=0.95)
    ax = fig.add_axes((0.1, 0.08, 0.8, 0.8))
    ax.axis("off")

    rows = [
        (str(year), f"{ret * 100:+.1f}%", f"{dd:.1f}%")
        for year, ret, dd in zip(yearly_returns.index.year, yearly_returns, yearly_dd)
    ]
    table = ax.table(cellText=rows, colLabels=["Year", "Return", "Max Drawdown"], cellLoc="center",
                      colLoc="center", loc="upper center", bbox=[0.0, 0.15, 1.0, 0.8])
    table.auto_set_font_size(False)
    table.set_fontsize(11)
    for (r, c), cell in table.get_celld().items():
        cell.set_edgecolor("#dddddd")
        if r == 0:
            cell.set_facecolor("#2c3e50")
            cell.set_text_props(color="white", fontweight="bold")
            continue
        cell.set_facecolor("#f4f6f7" if r % 2 == 0 else "white")
        if c == 1:
            ret_val = yearly_returns.iloc[r - 1]
            cell.set_text_props(color="#1a7a1a" if ret_val >= 0 else "#c0392b", fontweight="bold")
        elif c == 2:
            cell.set_text_props(color="#c0392b", fontweight="bold")

    pdf.savefig(fig)
    plt.close(fig)


def _pnl_distribution_page(pdf: PdfPages, trade_log_df: pd.DataFrame):
    closed = _closed_trades(trade_log_df)
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(15, 6))

    if not closed.empty:
        ax1.hist(closed["pnl"], bins=40, color="#1f77b4", edgecolor="white")
        mean_pnl = closed["pnl"].mean()
        ax1.axvline(mean_pnl, color="green", linestyle="--", label=f"Mean: {_money(mean_pnl)}")
        ax1.legend()
    ax1.set_title("PnL Distribution (All Trades)", fontsize=13, fontweight="bold")
    ax1.set_xlabel("PnL (₹)")
    ax1.set_ylabel("Count")

    if not closed.empty:
        ordered = closed.sort_values("entry_date")
        rolling_win = ordered["pnl"].gt(0).rolling(20, min_periods=1).mean().to_numpy() * 100
        x = pd.to_datetime(ordered["entry_date"])
        ax2.plot(x, rolling_win, color="orange", linewidth=1)
        ax2.axhline(50, color="gray", linestyle="--", linewidth=1)
        ax2.fill_between(x, rolling_win, 50, where=(rolling_win >= 50), color="green", alpha=0.2)
        ax2.fill_between(x, rolling_win, 50, where=(rolling_win < 50), color="red", alpha=0.2)
        ax2.set_ylim(0, 100)
    ax2.set_title("Rolling Win Rate (20-trade)", fontsize=13, fontweight="bold")
    ax2.set_ylabel("Win Rate %")

    fig.tight_layout()
    pdf.savefig(fig)
    plt.close(fig)


def _cumulative_pnl_and_top_stocks_page(pdf: PdfPages, trade_log_df: pd.DataFrame):
    closed = _closed_trades(trade_log_df)
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(15, 6))

    if not closed.empty:
        ordered = closed.sort_values("exit_date")
        cum_pnl = ordered["pnl"].cumsum().to_numpy()
        trade_numbers = np.arange(1, len(cum_pnl) + 1)
        ax1.plot(trade_numbers, cum_pnl, color="#1f77b4", linewidth=1.2)
        ax1.fill_between(trade_numbers, cum_pnl, 0, color="#2ca02c", alpha=0.15)
        ax1.yaxis.set_major_formatter(FuncFormatter(_lakh))
    ax1.set_title("Cumulative PnL", fontsize=13, fontweight="bold")
    ax1.set_xlabel("Trade #")
    ax1.set_ylabel("Cumulative PnL (₹)")
    ax1.grid(True, alpha=0.3)

    if not closed.empty:
        by_symbol = closed.groupby("symbol")["pnl"].sum().sort_values()
        top = pd.concat([by_symbol.head(5), by_symbol.tail(5)]).sort_values()
        colors = ["#d62728" if v < 0 else "#2ca02c" for v in top.values]
        ax2.barh(top.index, top.values, color=colors)
        span = max(abs(top.values.min()), abs(top.values.max()), 1.0)
        ax2.set_xlim(top.values.min() - 0.2 * span, top.values.max() + 0.2 * span)
        for i, v in enumerate(top.values):
            ax2.text(v, i, f" {_lakh(v)}", va="center", ha="left" if v >= 0 else "right", fontsize=9)
        ax2.axvline(0, color="black", linewidth=0.8)
        ax2.xaxis.set_major_formatter(FuncFormatter(_lakh))
    ax2.set_title("Top ETFs by Total PnL", fontsize=13, fontweight="bold")
    ax2.set_xlabel("Total PnL (₹)")
    ax2.grid(True, axis="x", alpha=0.3)

    fig.tight_layout()
    pdf.savefig(fig)
    plt.close(fig)


def generate_report(path: str, equity_df: pd.DataFrame, trade_log_df: pd.DataFrame, metrics: dict,
                    title: str = "ETF Strategy") -> None:
    with PdfPages(path) as pdf:
        _summary_page(pdf, metrics, title)
        _equity_drawdown_page(pdf, equity_df, metrics)
        _regime_exposure_page(pdf, equity_df)
        _monthly_heatmap_page(pdf, equity_df)
        _monthly_drawdown_heatmap_page(pdf, equity_df)
        _yearly_summary_page(pdf, equity_df)
        _pnl_distribution_page(pdf, trade_log_df)
        _cumulative_pnl_and_top_stocks_page(pdf, trade_log_df)
    print(f"[report] Saved: {path}")
