"""PDF report in the etf_strategy layout (summary, equity/drawdown, allocation, monthly heatmaps, yearly table,
PnL distribution, cumulative PnL / top ETFs) plus trade breakdown, robustness and the full trade list."""
import matplotlib

matplotlib.use("Agg")

import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.ticker import FuncFormatter

import config
from metrics import by_leg, calendar_years, compute_drawdown, etf_table, exit_table

MONTH_LABELS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
HEADER, ALT = "#2c3e50", "#f4f6f7"


def _money(v) -> str:
    if v is None or pd.isna(v):
        return "-"
    return f"{'-' if v < 0 else ''}₹{abs(v):,.0f}"


def _money_short(v, _pos=None) -> str:
    a, sign = abs(v), "-" if v < 0 else ""
    if a >= 1e7:
        return f"{sign}₹{a / 1e7:.2f}Cr"
    if a >= 1e5:
        return f"{sign}₹{a / 1e5:.2f}L"
    return f"{sign}₹{a:,.0f}"


def _lakh(v, _pos=None) -> str:
    return f"{v / 1e5:.1f}L"


def _pct(v, d=1, sign=False) -> str:
    if v is None or pd.isna(v):
        return "-"
    return f"{v * 100:+.{d}f}%" if sign else f"{v * 100:.{d}f}%"


def cost_label() -> str:
    if config.COST_MODEL == "flat":
        base = f"{config.TRANSACTION_COST_BPS / 100:.2f}% per side"
    else:
        base = "India ETF actual (STT/exch/SEBI/GST/stamp/DP, Rs 0 brokerage)"
    base += f" + {config.SLIPPAGE_BPS:g}bps slippage" if config.SLIPPAGE_BPS else ""
    return base + (f" | execution +{config.EXEC_DELAY} day(s)" if config.EXEC_DELAY else "")


def _table(ax, rows, cols, fontsize=9, bbox=(0.0, 0.0, 1.0, 1.0), col_widths=None, colors=None):
    ax.axis("off")
    t = ax.table(cellText=rows, colLabels=cols, cellLoc="center", colLoc="center", loc="upper center",
                 bbox=list(bbox), colWidths=col_widths)
    t.auto_set_font_size(False)
    t.set_fontsize(fontsize)
    for (r, c), cell in t.get_celld().items():
        cell.set_edgecolor("#dddddd")
        if r == 0:
            cell.set_facecolor(HEADER)
            cell.set_text_props(color="white", fontweight="bold")
        else:
            cell.set_facecolor(ALT if r % 2 == 0 else "white")
            if colors and (r - 1, c) in colors:
                cell.set_text_props(color=colors[(r - 1, c)], fontweight="bold")
    return t


def _summary_page(pdf, m, title, reference):
    fig = plt.figure(figsize=(8.27, 11.69))
    fig.suptitle(f"Backtest Summary - {title}", fontsize=16, fontweight="bold", y=0.96)
    ax = fig.add_axes((0.04, 0.07, 0.92, 0.85))
    b = m["bench"]
    ref = reference or {}
    ex = m["exit_counts"]
    wm = m["weeks_by_mode"]
    rec = (f"{m['mdd_recovery_sessions']} sessions" if m["mdd_recovery_sessions"] is not None
           else f"not recovered ({m['mdd_unrecovered_sessions']})")
    brec = (f"{b['mdd_recovery_sessions']} sessions" if b["mdd_recovery_sessions"] is not None
            else f"not recovered ({b['mdd_unrecovered_sessions']})")
    h = lambda x: f"{_pct(x[0])} / {x[1]:.2f} / {_pct(x[2])}"
    rows = [
        ("Initial Capital", _money(m["start_value"]), _money(m["start_value"]), ""),
        ("Final Equity", _money(m["end_value"]), _money(m["start_value"] * b["growth_of_1"]), ""),
        ("₹1 becomes", f"×{m['growth_of_1']:.2f}", f"×{b['growth_of_1']:.2f}", ref.get("growth", "")),
        ("CAGR", _pct(m["cagr"]), _pct(b["cagr"]), ref.get("cagr", "")),
        ("Sharpe (daily, annualised)", f"{m['sharpe']:.2f}", f"{b['sharpe']:.2f}", ref.get("sharpe", "")),
        ("Annual Volatility", _pct(m["annual_volatility"]), _pct(b["annual_volatility"]), ""),
        ("Max Drawdown", _pct(m["max_drawdown_pct"]), _pct(b["max_drawdown_pct"]), ref.get("mdd", "")),
        ("MDD peak -> trough", f"{m['mdd_peak'].date()} -> {m['mdd_trough'].date()}",
         f"{b['mdd_peak'].date()} -> {b['mdd_trough'].date()}", ref.get("mdd_dates", "")),
        ("MDD recovery", rec, brec, ref.get("recovery", "")),
        ("Return / MDD", f"{m['return_over_mdd']:.2f}", f"{b['return_over_mdd']:.2f}", ref.get("ret_mdd", "")),
        ("Apr-22 -> Jun-24: CAGR / Sharpe / MDD", h(m["h1"]), h(b["h1"]), ref.get("h1", "")),
        ("Jul-24 -> end: CAGR / Sharpe / MDD", h(m["h2"]), h(b["h2"]), ref.get("h2", "")),
        ("Positive weeks", f"{m['positive_weeks']} / {m['total_weeks']}", f"{b['positive_weeks']} / {b['total_weeks']}",
         ref.get("pos_weeks", "")),
        ("Max win / loss streak (weeks)", "%d / %d" % m["weekly_streaks"], "%d / %d" % b["weekly_streaks"],
         ref.get("streaks", "")),
        ("Positive months", f"{m['positive_months']} / {m['total_months']}", "", ""),
        ("Trades (core / sector)", f"{m['total_trades']} ({m['core_trades']} / {m['sector_trades']})", "",
         ref.get("trades", "")),
        ("Win rate", _pct(m.get("win_rate")), "", ref.get("win", "")),
        ("Avg trade / avg win / avg loss", f"{m.get('avg_return_pct', 0):+.2f}% / {m.get('avg_win_pct', 0):+.2f}% / "
         f"{m.get('avg_loss_pct', 0):+.2f}%", "", ref.get("avg", "")),
        ("Profit factor (returns) / ex-top-3", f"{m.get('profit_factor', np.nan):.2f} / {m.get('profit_factor_ex_top3', np.nan):.2f}",
         "", ref.get("pf", "")),
        ("Trade streaks (win / loss)", "%d / %d" % m.get("trade_streaks", (0, 0)), "", ref.get("tstreaks", "")),
        ("Avg holding (calendar days)", f"{m.get('avg_days_held', np.nan):.0f}", "", ref.get("hold", "")),
        ("Total PnL / Avg PnL per trade", f"{_money(m.get('total_pnl'))} / {_money(m.get('avg_pnl_per_trade'))}", "", ""),
        ("Max win / Max loss (₹)", f"{_money(m.get('max_win'))} / {_money(m.get('max_loss'))}", "", ""),
        ("Exits: rebalance / ratio<ST / core ratios<ST / -7% stop / <wk VAH profit / end",
         f"{ex.get('rebalance', 0)} / {ex.get('ratio < Supertrend', 0)} / {ex.get('core ratios < Supertrend', 0) + ex.get('core ratios < hourly Supertrend', 0)} / "
         f"{ex.get('-7% stop', 0)} / "
         f"{ex.get('ratio < prev-week VAH (profit)', 0)} / {ex.get('end', 0)}",
         "", ref.get("exits", "")),
        ("Weeks by mode: core / sectors / cash",
         f"{wm.get('core', 0)} / {wm.get('sectors', 0)} / {wm.get('cash', 0)}", "", ref.get("weeks", "")),
        ("Avg exposure (non-cash)", _pct(m["avg_exposure"]), "100.0%", ""),
        ("Total fees paid", _money(m["total_fees_paid"]), "", ""),
    ]
    _table(ax, rows, ["Metric", "Strategy", "NIFTYBEES B&H", "Study PDF" if reference else ""],
           fontsize=7.5, bbox=(0.0, 0.08, 1.0, 0.92), col_widths=[0.34, 0.25, 0.2, 0.21])
    sub = (f"Period: {m['start_date'].date()} -> {m['end_date'].date()}   Friday decision, trade next session close; "
           f"stop / Supertrend exits next open\nCore: NIFTYBEES, HDFCSML250, SILVERBEES, GOLDBEES   Sectors: 15 ETFs "
           f"(ratio vs NIFTYBEES)   Cost: {cost_label()}   Cash: LIQUID565 ({config.CASH_RATE:.2%}/yr)")
    ax.text(0.5, 0.0, sub, transform=ax.transAxes, ha="center", va="bottom", fontsize=7, color="#555555")
    pdf.savefig(fig)
    plt.close(fig)


def _equity_drawdown_page(pdf, eq, m):
    pv, bv = eq["portfolio_value"], eq["benchmark_value"]
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(11.69, 8.27), sharex=True, gridspec_kw={"height_ratios": [2, 1]})
    ax1.plot(eq.index, pv, color="#1f77b4", linewidth=1.2, label=f"Strategy ×{m['growth_of_1']:.2f}")
    ax1.plot(eq.index, bv, color="#7f7f7f", linewidth=1.0, label=f"NIFTYBEES ×{m['bench']['growth_of_1']:.2f}")
    ax1.fill_between(eq.index, pv, m["start_value"], color="#1f77b4", alpha=0.12)
    ax1.axhline(m["start_value"], color="gray", linestyle="--", linewidth=1, label="Initial Capital")
    ax1.yaxis.set_major_formatter(FuncFormatter(_money_short))
    ax1.set_title("Equity Curve", fontsize=14, fontweight="bold")
    ax1.set_ylabel("Equity (₹)")
    ax1.legend(loc="upper left")
    ax1.grid(True, alpha=0.3)
    ax2.fill_between(eq.index, compute_drawdown(pv) * 100, 0, color="#d62728", alpha=0.5, label="Strategy")
    ax2.plot(eq.index, compute_drawdown(bv) * 100, color="#555555", linewidth=0.8, label="NIFTYBEES")
    ax2.set_title("Drawdown (%)", fontsize=14, fontweight="bold")
    ax2.set_ylabel("Drawdown %")
    ax2.legend(loc="lower left", fontsize=8)
    ax2.grid(True, alpha=0.3)
    fig.tight_layout()
    pdf.savefig(fig)
    plt.close(fig)


def _allocation_page(pdf, eq):
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(11.69, 8.27), sharex=True, gridspec_kw={"height_ratios": [2, 1]})
    core = eq["core_value"] / eq["portfolio_value"] * 100
    sec = eq["sector_value"] / eq["portfolio_value"] * 100
    ax1.stackplot(eq.index, core, sec, colors=["#1f77b4", "#2ca02c"], alpha=0.5,
                  labels=["Core ETF (100% switch)", "Sector ETFs (1/3 slots)"])
    ax1.set_ylim(0, 105)
    ax1.set_title("Capital Allocation (rest in LIQUID565 cash)", fontsize=14, fontweight="bold")
    ax1.set_ylabel("% of equity")
    ax1.legend(loc="lower left", fontsize=8)
    ax1.grid(True, alpha=0.3)
    codes = eq["mode"].map({"core": 2, "sectors": 1, "cash": 0})
    ax2.fill_between(eq.index, 0, 1, where=codes == 2, color="#1f77b4", alpha=0.6, step="post", label="core")
    ax2.fill_between(eq.index, 0, 1, where=codes == 1, color="#2ca02c", alpha=0.6, step="post", label="sectors")
    ax2.fill_between(eq.index, 0, 1, where=codes == 0, color="#bbbbbb", alpha=0.6, step="post", label="cash")
    ax2.set_yticks([])
    ax2.set_title("Mode timeline", fontsize=14, fontweight="bold")
    ax2.legend(loc="upper left", fontsize=8, ncol=3)
    fig.tight_layout()
    pdf.savefig(fig)
    plt.close(fig)


def _heatmap(pdf, pivot, title, cmap, vmin, vmax, label):
    fig, ax = plt.subplots(figsize=(11.69, max(4, 0.6 * len(pivot) + 2)))
    im = ax.imshow(pivot.values, cmap=cmap, vmin=vmin, vmax=vmax, aspect="auto")
    ax.set_xticks(range(12))
    ax.set_xticklabels(MONTH_LABELS)
    ax.set_yticks(range(len(pivot.index)))
    ax.set_yticklabels(pivot.index)
    for i in range(pivot.shape[0]):
        for j in range(pivot.shape[1]):
            val = pivot.values[i, j]
            if not np.isnan(val):
                ax.text(j, i, f"{val:.1f}%", ha="center", va="center", fontsize=8, fontweight="bold")
    ax.set_title(title, fontsize=14, fontweight="bold")
    fig.colorbar(im, ax=ax, label=label)
    fig.tight_layout()
    pdf.savefig(fig)
    plt.close(fig)


def _pivot(s):
    df = s.to_frame("v")
    df["year"], df["month"] = df.index.year, df.index.month
    return df.pivot(index="year", columns="month", values="v").reindex(columns=range(1, 13))


def _monthly_pages(pdf, eq):
    pv = eq["portfolio_value"]
    monthly = pv.resample("ME").last()
    ret = monthly.pct_change()
    ret.iloc[0] = monthly.iloc[0] / pv.iloc[0] - 1.0
    p = _pivot(ret * 100)
    f = p.values[~np.isnan(p.values)]
    vmax = max(abs(f.min()), abs(f.max()), 1.0)
    _heatmap(pdf, p, "Monthly Returns Heatmap (%)", "RdYlGn", -vmax, vmax, "Return %")
    dd = _pivot(compute_drawdown(pv).resample("ME").min() * 100)
    f = dd.values[~np.isnan(dd.values)]
    _heatmap(pdf, dd, "Monthly Max Drawdown Heatmap (%)", "Reds_r", min(f.min(), -1.0), 0, "Max Drawdown %")


def _yearly_page(pdf, eq):
    cy = calendar_years(eq)
    fig = plt.figure(figsize=(8.27, 11.69))
    fig.suptitle("Year-by-Year Performance", fontsize=20, fontweight="bold", y=0.95)
    ax = fig.add_axes((0.08, 0.08, 0.84, 0.8))
    rows, colors = [], {}
    for k, (yr, r) in enumerate(cy.iterrows()):
        rows.append((str(yr), _pct(r.strategy, sign=True), _pct(r.niftybees, sign=True),
                     f"{r.difference * 100:+.1f} pts", _pct(r.max_drawdown)))
        colors[(k, 1)] = "#1a7a1a" if r.strategy >= 0 else "#c0392b"
        colors[(k, 3)] = "#1a7a1a" if r.difference >= 0 else "#c0392b"
        colors[(k, 4)] = "#c0392b"
    _table(ax, rows, ["Year", "Strategy", "NIFTYBEES", "Difference", "Strategy Max DD"], fontsize=11,
           bbox=(0.0, 0.55, 1.0, 0.4), colors=colors)
    pdf.savefig(fig)
    plt.close(fig)


def _pnl_distribution_page(pdf, tr):
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(15, 6))
    if not tr.empty:
        ax1.hist(tr["pnl_pct"], bins=40, color="#1f77b4", edgecolor="white")
        ax1.axvline(tr["pnl_pct"].mean(), color="green", linestyle="--", label=f"Mean: {tr['pnl_pct'].mean():+.2f}%")
        ax1.legend()
        o = tr.sort_values("entry_date")
        rw = o["pnl"].gt(0).rolling(20, min_periods=1).mean().to_numpy() * 100
        x = pd.to_datetime(o["entry_date"])
        ax2.plot(x, rw, color="orange", linewidth=1)
        ax2.axhline(50, color="gray", linestyle="--", linewidth=1)
        ax2.fill_between(x, rw, 50, where=(rw >= 50), color="green", alpha=0.2)
        ax2.fill_between(x, rw, 50, where=(rw < 50), color="red", alpha=0.2)
        ax2.set_ylim(0, 100)
    ax1.set_title("Trade Return Distribution (% after costs)", fontsize=13, fontweight="bold")
    ax1.set_xlabel("Return %")
    ax1.set_ylabel("Count")
    ax2.set_title("Rolling Win Rate (20-trade)", fontsize=13, fontweight="bold")
    ax2.set_ylabel("Win Rate %")
    fig.tight_layout()
    pdf.savefig(fig)
    plt.close(fig)


def _cumulative_pnl_page(pdf, tr):
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(15, 6))
    if not tr.empty:
        o = tr.sort_values("exit_date")
        cum = o["pnl"].cumsum().to_numpy()
        n = np.arange(1, len(cum) + 1)
        ax1.plot(n, cum, color="#1f77b4", linewidth=1.2)
        ax1.fill_between(n, cum, 0, color="#2ca02c", alpha=0.15)
        ax1.yaxis.set_major_formatter(FuncFormatter(_lakh))
        bs = tr.groupby("symbol")["pnl"].sum().sort_values()
        top = pd.concat([bs.head(5), bs.tail(5)]).sort_values()
        top = top[~top.index.duplicated()]
        ax2.barh(top.index, top.values, color=["#d62728" if v < 0 else "#2ca02c" for v in top.values])
        span = max(abs(top.values.min()), abs(top.values.max()), 1.0)
        ax2.set_xlim(min(top.values.min(), 0) - 0.2 * span, top.values.max() + 0.2 * span)
        for i, v in enumerate(top.values):
            ax2.text(v, i, f" {_lakh(v)}", va="center", ha="left" if v >= 0 else "right", fontsize=9)
        ax2.axvline(0, color="black", linewidth=0.8)
        ax2.xaxis.set_major_formatter(FuncFormatter(_lakh))
    ax1.set_title("Cumulative PnL", fontsize=13, fontweight="bold")
    ax1.set_xlabel("Trade #")
    ax1.set_ylabel("Cumulative PnL (₹)")
    ax1.grid(True, alpha=0.3)
    ax2.set_title("Top ETFs by Total PnL", fontsize=13, fontweight="bold")
    ax2.set_xlabel("Total PnL (₹)")
    ax2.grid(True, axis="x", alpha=0.3)
    fig.tight_layout()
    pdf.savefig(fig)
    plt.close(fig)


def _breakdown_page(pdf, tr):
    if tr.empty:
        return
    fig = plt.figure(figsize=(8.27, 11.69))
    fig.suptitle("Trade Breakdown", fontsize=18, fontweight="bold", y=0.97)
    bl = by_leg(tr)
    ax = fig.add_axes((0.05, 0.84, 0.9, 0.1))
    _table(ax, [(r.leg, r.trades, _pct(r.win_rate, 0), f"{r.avg_pct:+.2f}%", f"{r.avg_win_pct:+.2f}%",
                 f"{r.avg_loss_pct:+.2f}%", f"{r.avg_days:.0f}", _money(r.pnl)) for r in bl.itertuples()],
           ["Leg", "Trades", "Win", "Avg", "Avg win", "Avg loss", "Avg days", "PnL"], fontsize=8)
    et = exit_table(tr)
    ax = fig.add_axes((0.05, 0.70, 0.9, 0.11))
    _table(ax, [(k, int(r.trades), f"{r.avg_pct:+.2f}%", _pct(r.win_rate, 0)) for k, r in et.iterrows()],
           ["Exit", "Trades", "Avg return", "Win rate"], fontsize=8)
    pe = etf_table(tr)
    ax = fig.add_axes((0.05, 0.03, 0.9, 0.64))
    _table(ax, [(r.symbol, r.leg, r.trades, _pct(r.win_rate, 0), f"{r.avg_pct:+.2f}%", f"{r.sum_pct:+.1f}%",
                 _money(r.pnl)) for r in pe.itertuples()],
           ["ETF", "Leg", "Trades", "Win", "Avg", "Sum of returns", "PnL (₹)"], fontsize=8)
    pdf.savefig(fig)
    plt.close(fig)


def _robustness_page(pdf, rob: pd.DataFrame):
    fig = plt.figure(figsize=(8.27, 11.69))
    fig.suptitle("Robustness (Full Strategy)", fontsize=18, fontweight="bold", y=0.95)
    ax = fig.add_axes((0.05, 0.08, 0.9, 0.82))
    rows = [(r.test, _pct(r.cagr), f"{r.sharpe:.2f}", _pct(r.max_drawdown), f"×{r.growth_of_1:.2f}", r.trades,
             r.study) for r in rob.itertuples()]
    _table(ax, rows, ["Test", "CAGR", "Sharpe", "Max DD", "₹1 ->", "Trades", "Study CAGR / Sharpe"], fontsize=8,
           bbox=(0.0, 1 - 0.045 * (len(rows) + 1), 1.0, 0.045 * (len(rows) + 1)),
           col_widths=[0.34, 0.1, 0.09, 0.1, 0.09, 0.08, 0.2])
    pdf.savefig(fig)
    plt.close(fig)


def _trade_list_pages(pdf, tr):
    o = tr.sort_values("entry_date", ascending=False)
    per = 45
    for k in range(0, len(o), per):
        chunk = o.iloc[k:k + per]
        fig = plt.figure(figsize=(8.27, 11.69))
        fig.suptitle(f"Full trade list ({len(o)}) - {k + 1}-{k + len(chunk)}", fontsize=14, fontweight="bold", y=0.97)
        ax = fig.add_axes((0.03, 0.03, 0.94, 0.91))
        rows, colors = [], {}
        for j, r in enumerate(chunk.itertuples()):
            rows.append((str(r.entry_date), str(r.exit_date), r.symbol, r.leg, r.days_held, f"{r.entry_price:.2f}",
                         f"{r.exit_price:.2f}", r.exit_reason, f"{r.pnl_pct:+.2f}"))
            colors[(j, 8)] = "#1a7a1a" if r.pnl_pct > 0 else "#c0392b"
        h = 0.02 * (len(rows) + 1)
        _table(ax, rows, ["Entry", "Exit", "ETF", "Leg", "Days", "Entry ₹", "Exit ₹", "Exit reason", "Return %"],
               fontsize=7, bbox=(0.0, 1 - h, 1.0, h), colors=colors,
               col_widths=[0.11, 0.11, 0.13, 0.07, 0.06, 0.1, 0.1, 0.18, 0.09])
        pdf.savefig(fig)
        plt.close(fig)


def generate_report(path, equity_df, trade_df, metrics, title="ETF Ratio Rotation", reference=None, robustness=None):
    with PdfPages(path) as pdf:
        _summary_page(pdf, metrics, title, reference)
        _equity_drawdown_page(pdf, equity_df, metrics)
        _allocation_page(pdf, equity_df)
        _monthly_pages(pdf, equity_df)
        _yearly_page(pdf, equity_df)
        _pnl_distribution_page(pdf, trade_df)
        _cumulative_pnl_page(pdf, trade_df)
        _breakdown_page(pdf, trade_df)
        if robustness is not None:
            _robustness_page(pdf, robustness)
        _trade_list_pages(pdf, trade_df)
    print(f"[report] Saved: {path}")
