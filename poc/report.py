"""Multi-page PDF backtest report (matplotlib only), styled after the
SENTINEL report: summary table, equity/drawdown, exposure, monthly heatmaps,
year-by-year table, trade distributions, cumulative PnL + per-symbol PnL.
"""
import matplotlib
matplotlib.use("Agg")

import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages

import config
from metrics import drawdown_series, yearly_returns

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
          "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

HEADER_BG = "#2b3d4f"
ROW_ALT = "#eef2f4"
PAGE = (8.27, 11.69)          # A4 portrait
WIDE = (11.69, 8.27)         # A4 landscape


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------
def _fmt_money(x):
    if x is None or (isinstance(x, float) and not np.isfinite(x)):
        return "-"
    s = "-" if x < 0 else ""
    return f"{s}${abs(x):,.0f}"


def _fmt_pct(x, d=1):
    if x is None or (isinstance(x, float) and not np.isfinite(x)):
        return "-"
    return f"{x*100:.{d}f}%"


def _fmt_num(x, d=2):
    if x is None or (isinstance(x, float) and not np.isfinite(x)):
        return "-"
    return f"{x:.{d}f}"


def _styled_table(ax, col_labels, rows, col_widths, font_size=9,
                  colour_col=None):
    ax.axis("off")
    tbl = ax.table(cellText=rows, colLabels=col_labels, colWidths=col_widths,
                   cellLoc="center", loc="center")
    tbl.auto_set_font_size(False)
    tbl.set_fontsize(font_size)
    tbl.scale(1, 1.6)
    n_rows = len(rows)
    for (r, c), cell in tbl.get_celld().items():
        cell.set_edgecolor("#c8d0d6")
        if r == 0:
            cell.set_facecolor(HEADER_BG)
            cell.set_text_props(color="white", fontweight="bold")
        else:
            cell.set_facecolor(ROW_ALT if r % 2 == 0 else "white")
            if colour_col is not None and c == colour_col:
                txt = rows[r - 1][c]
                neg = isinstance(txt, str) and txt.strip().startswith("-")
                cell.set_text_props(color="#b02a2a" if neg else "#1a7a3a", fontweight="bold")
    return tbl


def _monthly_return_matrix(equity: pd.Series):
    m = equity.resample("ME").last()
    # seed with the very first equity point so the first partial month has a base
    seed = pd.Series([equity.iloc[0]], index=[equity.index[0] - pd.offsets.MonthEnd(1)])
    m = pd.concat([seed, m])
    ret = m.pct_change().dropna() * 100
    years = sorted({d.year for d in ret.index})
    mat = pd.DataFrame(index=years, columns=range(1, 13), dtype=float)
    for d, v in ret.items():
        mat.loc[d.year, d.month] = v
    return mat


def _monthly_drawdown_matrix(equity: pd.Series):
    dd = drawdown_series(equity) * 100
    g = dd.groupby([dd.index.year, dd.index.month]).min()
    years = sorted({y for y, _ in g.index})
    mat = pd.DataFrame(index=years, columns=range(1, 13), dtype=float)
    for (y, mth), v in g.items():
        mat.loc[y, mth] = v
    return mat


def _heatmap(ax, mat, title, cmap, vmin=None, vmax=None, center0=False):
    data = mat.values.astype(float)
    if center0:
        lim = np.nanmax(np.abs(data)) if np.isfinite(data).any() else 1.0
        vmin, vmax = -lim, lim
    im = ax.imshow(data, aspect="auto", cmap=cmap, vmin=vmin, vmax=vmax)
    ax.set_xticks(range(12)); ax.set_xticklabels(MONTHS)
    ax.set_yticks(range(len(mat.index))); ax.set_yticklabels(mat.index)
    ax.set_title(title, fontweight="bold")
    for i in range(data.shape[0]):
        for j in range(data.shape[1]):
            v = data[i, j]
            if not np.isfinite(v):
                continue
            rng = (vmax - vmin) if (vmax is not None and vmin is not None) else 1
            dark = abs(v - (0 if center0 else vmax)) > 0.6 * rng
            ax.text(j, i, f"{v:.1f}%", ha="center", va="center", fontsize=6.5,
                    color="white" if dark else "black")
    plt.colorbar(im, ax=ax, fraction=0.025, pad=0.01)


# --------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------
def generate_report(path, equity_df, trades_df, metrics, bench_equity=None, signals_df=None):
    eq = equity_df["equity"].astype(float)
    closed = trades_df[trades_df["status"] == "closed"].copy() if not trades_df.empty else trades_df.copy()
    if not closed.empty:
        closed["exit_date"] = pd.to_datetime(closed["exit_date"])
        closed = closed.sort_values("exit_date")

    dd = drawdown_series(eq)
    max_dd_dollars = float((eq.cummax() - eq).max())
    n_open = int((trades_df["status"] == "open").sum()) if not trades_df.empty else 0
    total_pnl = float(closed["pnl"].sum()) if not closed.empty else 0.0
    wins = closed[closed["pnl"] > 0] if not closed.empty else closed
    losses = closed[closed["pnl"] <= 0] if not closed.empty else closed

    sub1 = (f"Universe: {config.UNIVERSE_CSV} (21 leveraged ETFs, long only)   "
            f"Period: {metrics['start_date']} -> {metrics['end_date']}")
    sub2 = (f"Book: top {config.MAX_POSITIONS} equal-weight (equity/{config.POSITION_SIZE_DIVISOR})   "
            f"Hold: {config.HOLD_DAYS} trading days   Cost: {config.COST_BPS_PER_SIDE:.0f} bps/side   "
            f"Daily adaptation of a 1h spec (RS lookback {config.RS_LOOKBACK_DAYS}d)")

    with PdfPages(path) as pdf:
        # ---- page 1: summary table -----------------------------------------
        fig = plt.figure(figsize=PAGE)
        fig.suptitle("Backtest Summary (Long Only)", fontsize=20, fontweight="bold", y=0.955)
        fig.text(0.5, 0.905, sub1, ha="center", fontsize=8, color="#444")
        fig.text(0.5, 0.888, sub2, ha="center", fontsize=8, color="#444")
        ax = fig.add_axes((0.08, 0.05, 0.84, 0.82))

        rows = [
            ["Initial Capital", _fmt_money(metrics["initial_capital"])],
            ["Final Equity", _fmt_money(metrics["final_equity"])],
            ["Total Return", _fmt_pct(metrics["total_return"], 2)],
            ["CAGR", _fmt_pct(metrics["cagr"], 2)],
            ["Sharpe Ratio", _fmt_num(metrics["sharpe"])],
            ["Sortino Ratio", _fmt_num(metrics["sortino"])],
            ["Ann. Volatility", _fmt_pct(metrics["annual_volatility"])],
            ["Max Drawdown (%)", _fmt_pct(metrics["max_drawdown"], 2)],
            ["Max Drawdown ($)", _fmt_money(max_dd_dollars)],
            ["Calmar Ratio", _fmt_num(metrics["calmar"])],
            ["Total Trades", str(metrics["num_trades"])],
            ["Win Rate", _fmt_pct(metrics["win_rate"])],
            ["Profit Factor", _fmt_num(metrics["profit_factor"])],
            ["Total PnL (closed)", _fmt_money(total_pnl)],
            ["Avg PnL / Trade", _fmt_money(metrics["avg_trade_pnl"])],
            ["Avg Win", _fmt_money(float(wins["pnl"].mean()) if len(wins) else None)],
            ["Avg Loss", _fmt_money(float(losses["pnl"].mean()) if len(losses) else None)],
            ["Max Win", _fmt_money(float(closed["pnl"].max()) if not closed.empty else None)],
            ["Max Loss", _fmt_money(float(closed["pnl"].min()) if not closed.empty else None)],
            ["Winners / Losers", f"{len(wins)} / {len(losses)}"],
            ["Positive Months", f"{metrics['positive_months']}/{metrics['total_months']}"],
            ["Time Exits / Still Open", f"{metrics['num_trades']} / {n_open}"],
            ["Avg Positions Held", _fmt_num(metrics["avg_positions"])],
            ["Days Fully Invested", _fmt_pct(metrics["pct_days_full"])],
            ["Total Costs Paid", _fmt_money(metrics["total_costs_paid"])],
        ]
        if "benchmark_cagr" in metrics:
            rows += [
                [f"{metrics['benchmark_symbol']} CAGR", _fmt_pct(metrics["benchmark_cagr"], 2)],
                [f"{metrics['benchmark_symbol']} Total Return", _fmt_pct(metrics["benchmark_total_return"], 2)],
                [f"{metrics['benchmark_symbol']} Max Drawdown", _fmt_pct(metrics["benchmark_max_drawdown"], 2)],
            ]
        _styled_table(ax, ["Metric", "Value"], rows, [0.55, 0.45], font_size=9)
        pdf.savefig(fig); plt.close(fig)

        # ---- page 2: equity curve + drawdown -----------------------------
        fig, (a1, a2) = plt.subplots(2, 1, figsize=WIDE, height_ratios=[2.3, 1],
                                     gridspec_kw={"hspace": 0.25})
        a1.plot(eq.index, eq.values, color="#1f4e9c", lw=1.2, label="Strategy")
        a1.fill_between(eq.index, eq.values, eq.min(), color="#1f4e9c", alpha=0.08)
        if bench_equity is not None:
            b = bench_equity.reindex(eq.index).ffill()
            a1.plot(b.index, b.values, color="#c46a1b", lw=1.0, alpha=0.85,
                    label=f"{config.BENCHMARK_SYMBOL} buy&hold")
        a1.axhline(metrics["initial_capital"], color="grey", ls="--", lw=0.9, label="Initial Capital")
        _shade_flat(a1, equity_df)
        a1.set_yscale("log"); a1.set_ylabel("Equity ($)")
        a1.set_title("Equity Curve", fontweight="bold"); a1.legend(fontsize=8); a1.grid(alpha=0.3)

        a2.fill_between(dd.index, dd.values * 100, 0, color="#c0392b", alpha=0.45)
        a2.plot(dd.index, dd.values * 100, color="#c0392b", lw=0.7)
        a2.set_ylabel("Drawdown %"); a2.set_title("Drawdown (%)", fontweight="bold"); a2.grid(alpha=0.3)
        pdf.savefig(fig); plt.close(fig)

        # ---- page 3: exposure & positions ------------------------------
        fig, (a1, a2) = plt.subplots(2, 1, figsize=WIDE, height_ratios=[1, 1],
                                     gridspec_kw={"hspace": 0.25})
        npos = equity_df["n_positions"]
        a1.step(npos.index, npos.values, where="post", color="#2e6f40", lw=0.9)
        a1.fill_between(npos.index, npos.values, 0, step="post", color="#8fc7a0", alpha=0.6)
        a1.set_ylabel("# positions"); a1.set_ylim(0, config.MAX_POSITIONS + 0.5)
        a1.set_yticks(range(config.MAX_POSITIONS + 1))
        a1.set_title("Open Positions", fontweight="bold"); a1.grid(alpha=0.3)

        inv = (equity_df["positions_value"] / equity_df["equity"] * 100).clip(0, 200)
        a2.fill_between(inv.index, inv.values, 0, color="#8fc7a0", alpha=0.6)
        a2.plot(inv.index, inv.values, color="#2e6f40", lw=0.8)
        a2.axhline(inv.mean(), color="grey", ls="--", lw=0.9, label=f"avg {inv.mean():.0f}%")
        a2.set_ylabel("Exposure %"); a2.set_title("Capital Invested (% of equity)", fontweight="bold")
        a2.legend(fontsize=8); a2.grid(alpha=0.3)
        pdf.savefig(fig); plt.close(fig)

        # ---- page 4: monthly returns heatmap -------------------------
        fig, ax = plt.subplots(figsize=WIDE)
        _heatmap(ax, _monthly_return_matrix(eq), "Monthly Returns Heatmap (%)",
                 cmap="RdYlGn", center0=True)
        fig.tight_layout(); pdf.savefig(fig); plt.close(fig)

        # ---- page 5: monthly max drawdown heatmap ----------------
        fig, ax = plt.subplots(figsize=WIDE)
        ddm = _monthly_drawdown_matrix(eq)
        _heatmap(ax, ddm, "Monthly Max Drawdown Heatmap (%)", cmap="Reds_r",
                 vmin=float(np.nanmin(ddm.values)) if np.isfinite(ddm.values).any() else -1.0, vmax=0.0)
        fig.tight_layout(); pdf.savefig(fig); plt.close(fig)

        # ---- page 6: year-by-year table -----------------------------
        fig = plt.figure(figsize=PAGE)
        fig.suptitle("Year-by-Year Performance", fontsize=20, fontweight="bold", y=0.93)
        ax = fig.add_axes((0.12, 0.1, 0.76, 0.72))
        yr = yearly_returns(eq)
        yrows = [[str(int(r.year)),
                  ("+" if r["return"] >= 0 else "") + f"{r['return']*100:.1f}%",
                  f"{r['max_drawdown']*100:.1f}%"] for _, r in yr.iterrows()]
        _styled_table(ax, ["Year", "Return", "Max Drawdown"], yrows,
                      [0.3, 0.35, 0.35], font_size=11, colour_col=1)
        pdf.savefig(fig); plt.close(fig)

        # ---- page 7: pnl distribution + rolling win rate ------------
        fig, (a1, a2) = plt.subplots(1, 2, figsize=WIDE)
        if not trades_df.empty:
            a1.hist(trades_df["pnl"].astype(float), bins=40, color="#3b6ea5", alpha=0.85)
            mean_pnl = float(trades_df["pnl"].mean())
            a1.axvline(mean_pnl, color="#1a7a3a", ls="--", lw=1.2, label=f"Mean: {_fmt_money(mean_pnl)}")
            a1.legend(fontsize=8)
        a1.axvline(0, color="k", lw=0.8)
        a1.set_xlabel("PnL ($)"); a1.set_ylabel("Count")
        a1.set_title("PnL Distribution (All Trades)", fontweight="bold"); a1.grid(alpha=0.3)

        if not closed.empty:
            rw = (closed["pnl"] > 0).rolling(20).mean() * 100
            a2.plot(closed["exit_date"], rw, color="#d08a1e", lw=1.0)
            a2.fill_between(closed["exit_date"], rw, 50, where=(rw >= 50), color="#8fc7a0", alpha=0.6)
            a2.fill_between(closed["exit_date"], rw, 50, where=(rw < 50), color="#e3a3a3", alpha=0.6)
            a2.axhline(50, color="grey", ls="--", lw=0.9)
        a2.set_ylim(0, 100); a2.set_ylabel("Win Rate %")
        a2.set_title("Rolling Win Rate (20-trade)", fontweight="bold"); a2.grid(alpha=0.3)
        fig.tight_layout(); pdf.savefig(fig); plt.close(fig)

        # ---- page 8: cumulative pnl + per-symbol pnl ---------------
        fig, (a1, a2) = plt.subplots(1, 2, figsize=WIDE)
        if not closed.empty:
            cum = closed["pnl"].cumsum().reset_index(drop=True)
            a1.plot(range(1, len(cum) + 1), cum.values, color="#1f4e9c", lw=1.1)
            a1.fill_between(range(1, len(cum) + 1), cum.values, 0, color="#1f4e9c", alpha=0.1)
            a1.axhline(0, color="k", lw=0.8)
        a1.set_xlabel("Trade #"); a1.set_ylabel("Cumulative PnL ($)")
        a1.set_title("Cumulative PnL", fontweight="bold"); a1.grid(alpha=0.3)

        if not closed.empty:
            per = closed.groupby("symbol")["pnl"].sum().sort_values()
            pick = pd.concat([per.head(5), per.tail(5)]).drop_duplicates()
            colours = ["#b02a2a" if v < 0 else "#1a7a3a" for v in pick.values]
            a2.barh(range(len(pick)), pick.values, color=colours)
            a2.set_yticks(range(len(pick))); a2.set_yticklabels(pick.index)
            for i, v in enumerate(pick.values):
                a2.text(v, i, f" {_fmt_money(v)} ", va="center",
                        ha="left" if v >= 0 else "right", fontsize=8)
            a2.axvline(0, color="k", lw=0.8)
        a2.set_xlabel("Total PnL ($)")
        a2.set_title("Top / Bottom Symbols by Total PnL", fontweight="bold"); a2.grid(alpha=0.3)
        fig.tight_layout(); pdf.savefig(fig); plt.close(fig)

    print(f"[report] wrote {path}")


def _shade_flat(ax, equity_df):
    """Light vertical bands over stretches with zero open positions (fully in cash)."""
    flat = equity_df["n_positions"] == 0
    if not flat.any():
        return
    idx = equity_df.index
    in_band = False
    start = None
    for i, d in enumerate(idx):
        if flat.iloc[i] and not in_band:
            in_band, start = True, d
        elif not flat.iloc[i] and in_band:
            ax.axvspan(start, idx[i - 1], color="#d9a441", alpha=0.12)
            in_band = False
    if in_band:
        ax.axvspan(start, idx[-1], color="#d9a441", alpha=0.12)
