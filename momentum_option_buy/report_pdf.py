"""Multi-page A4 PDF report for the Momentum Option Buying backtest (same layout as logic_14).

  python report_pdf.py      # runs the backtest and writes results/backtest.pdf
(backtest.py also calls write_pdf() at the end of every run.)
"""
from __future__ import annotations

from datetime import date

import matplotlib
import numpy as np
import pandas as pd

matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.colors import TwoSlopeNorm

import config as C
import data as D
from backtest import apply_costs, cells, drawdown, entries_table, stats

A4 = (8.27, 11.69)
A4L = (11.69, 8.27)
HDR = "#2e3b4e"
CELL_COLORS = {"NIFTY call": "#1f77b4", "NIFTY put": "#d62728", "SENSEX call": "#ff7f0e", "SENSEX put": "#9467bd"}
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
plt.rcParams.update({"font.size": 8, "axes.titleweight": "bold", "axes.titlesize": 10})


def rupee(x, dec=0):
    if x is None or not np.isfinite(x):
        return "—"
    s = f"{abs(x):,.{dec}f}"
    return f"-₹{s}" if x < 0 else f"₹{s}"


def lakh(x, _=None):
    return f"{x / 1e5:.2f}L"


def _style(tb, fs=8, scale=1.3, zebra=True):
    tb.auto_set_font_size(False)
    tb.set_fontsize(fs)
    tb.scale(1, scale)
    for (r, c), cell in tb.get_celld().items():
        cell.set_edgecolor("#d0d4da")
        if r == 0:
            cell.set_facecolor(HDR)
            cell.set_text_props(color="white", fontweight="bold")
        elif zebra and r % 2 == 0:
            cell.set_facecolor("#f4f6f8")


def _table(ax, rows, cols, fs=8, scale=1.3, widths=None, loc="upper center"):
    ax.axis("off")
    tb = ax.table(cellText=rows, colLabels=cols, loc=loc, cellLoc="center", colWidths=widths)
    _style(tb, fs, scale)
    return tb


def _datefmt(ax):
    ax.xaxis.set_major_locator(mdates.MonthLocator(interval=3))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y-%m"))


# ------------------------------------------------------------------ data prep
def daily_equity(tr: pd.DataFrame, sessions) -> pd.DataFrame:
    """Intraday system, flat every day by 15:28 -> daily realised P&L = daily MTM."""
    idx = pd.to_datetime(pd.Index(sorted(sessions)))
    e = pd.DataFrame(index=idx)
    for name, col in CELL_COLORS.items():
        ix, side = name.split()
        g = tr[(tr["index"] == ix) & (tr["side"] == side.upper())]
        e[name] = g.groupby(pd.to_datetime(g["date"]))["net"].sum().reindex(idx).fillna(0).cumsum()
    e["pnl"] = e[list(CELL_COLORS)].sum(axis=1)
    e["equity"] = C.CAPITAL + e["pnl"]
    e["dd_pct"] = 100 * (e["equity"] / e["equity"].cummax() - 1)
    e["dd_rs"] = e["equity"] - e["equity"].cummax()
    return e


def metrics(eq, tr, legs, skips) -> list[tuple[str, str]]:
    ret = eq["equity"].pct_change().dropna()
    years = (eq.index[-1] - eq.index[0]).days / 365.25
    final = eq["equity"].iloc[-1]
    cagr = (final / C.CAPITAL) ** (1 / years) - 1 if years > 0 and final > 0 else np.nan
    sharpe = ret.mean() / ret.std() * np.sqrt(252) if ret.std() > 0 else np.nan
    neg = ret[ret < 0]
    sortino = ret.mean() / neg.std() * np.sqrt(252) if len(neg) > 1 else np.nan
    wins, losses = tr[tr.net > 0], tr[tr.net <= 0]
    pf = wins.net.sum() / -losses.net.sum() if losses.net.sum() < 0 else np.inf
    m = eq["pnl"].resample("ME").last().diff()
    m.iloc[0] = eq["pnl"].resample("ME").last().iloc[0]
    l0 = legs.copy()
    l0["net0"] = apply_costs(l0, 0.0)
    gross = ((l0["exit_px"] - l0["entry_px"]) * l0["qty"]).sum()
    costs = gross - tr["net"].sum()
    out = [
        ("Capital base (fixed, not compounded)", rupee(C.CAPITAL)),
        ("Final Equity", rupee(final)),
        ("Total Return", f"{100 * (final / C.CAPITAL - 1):.2f}%"),
        ("CAGR", f"{100 * cagr:.2f}%"),
        ("Sharpe Ratio (daily)", f"{sharpe:.2f}"),
        ("Sortino Ratio", f"{sortino:.2f}"),
        ("Max Drawdown (%)", f"{eq['dd_pct'].min():.2f}%"),
        ("Max Drawdown (₹)", rupee(-eq["dd_rs"].min())),
        ("Calmar (CAGR / MaxDD)", f"{-100 * cagr / eq['dd_pct'].min():.2f}" if eq["dd_pct"].min() < 0 else "—"),
        ("Return / MaxDD (₹)", f"{tr.net.sum() / -eq['dd_rs'].min():.2f}" if eq["dd_rs"].min() < 0 else "—"),
        ("Total Trades (main leg + its hedge)", f"{len(tr)}"),
        ("Win Rate", f"{100 * len(wins) / len(tr):.1f}%"),
        ("Profit Factor", f"{pf:.2f}"),
        ("Total Net PnL", rupee(tr.net.sum())),
        ("Gross PnL (before costs)", rupee(gross)),
        (f"Total Costs (charges + {C.SLIPPAGE:.2%} slippage/side)", rupee(costs)),
        ("Net PnL @ 1% slippage", rupee(tr["net_1pct"].sum())),
        ("Net PnL without the 0-DTE hedge legs", rupee(tr["main_net"].sum())),
        ("Avg PnL/Trade", rupee(tr.net.mean())),
        ("Avg Win / Avg Loss", f"{rupee(wins.net.mean())} / {rupee(losses.net.mean())}"),
        ("Max Win / Max Loss", f"{rupee(tr.net.max())} / {rupee(tr.net.min())}"),
        ("Winners / Losers", f"{len(wins)} / {len(losses)}"),
        ("Positive Months", f"{(m > 0).sum()}/{(m != 0).sum()} traded"),
    ]
    for name in CELL_COLORS:
        ix, side = name.split()
        g = tr[(tr["index"] == ix) & (tr["side"] == side.upper())]
        wr = 100 * (g.net > 0).mean() if len(g) else 0
        out.append((f"{name} (trades / win% / PnL)", f"{len(g)} / {wr:.0f}% / {rupee(g.net.sum())}"))
    out.append(("Hedged entries / hedge legs net", f"{int(tr['hedged'].sum())} / {rupee(tr['hedge_net'].sum())}"))
    out.append(("Entries skipped (data)", f"{len(skips)}"))
    return out


# ------------------------------------------------------------------ pages
def page_metrics(pdf, mets, start, end):
    fig = plt.figure(figsize=A4)
    fig.suptitle("Momentum Option Buying — NIFTY & SENSEX", fontsize=15, fontweight="bold", y=0.965)
    ax = fig.add_axes([0.06, 0.14, 0.88, 0.79])
    _table(ax, [[a, b] for a, b in mets], ["Metric", "Value"], fs=8.5, scale=1.3, widths=[0.58, 0.42])
    hedge = ", ".join(k for k, v in C.HEDGE_ENABLED.items() if v) or "off"
    foot = (f"Data: upstox 1-min option chains (S3) · underlying = option-implied {C.UNDERLYING} "
            f"(median of {C.PARITY_STRIKES} ATM parity strikes), {C.BAR_MINUTES}-min candles\n"
            f"Period: {start} -> {end} · NIFTY every day, SENSEX on its expiry day only · {C.LOTS} lots · "
            f"strike with LTP closest to ₹{C.TARGET_PREMIUM:.0f}\n"
            f"Call: ST{C.ST_CALL} green, RSI>{C.CALL_RSI_MIN:.0f}, close>R1, close>BB({C.BB_LEN},{C.BB_STD}), "
            f"W%R>{C.CALL_WILLR_MIN:.0f} · stop -{C.CALL_STOP_PCT:.0%} trailed +{C.CALL_TRAIL_RAISE:.0%} per "
            f"+{C.CALL_TRAIL_STEP:.0%}\n"
            f"Put: BB lower, RSI<{C.PUT_RSI_MAX:.0f}, close<S1, ADX<{C.PUT_ADX_MAX:.0f}, ST{C.ST_PUT} red, "
            f"candle >= {C.PUT_FIRST_BAR} · stop -{C.PUT_STOP_PCT:.0%} · Supertrend exit · flat {C.TIME_EXIT}\n"
            f"0-DTE hedge ({hedge}): {C.HEDGE_DELTA:.2f}Δ opposite option held to {C.TIME_EXIT} · "
            f"costs: statutory charges + {C.SLIPPAGE:.2%} slippage per side")
    fig.text(0.5, 0.035, foot, ha="center", va="bottom", fontsize=6.5, color="#333")
    pdf.savefig(fig)
    plt.close(fig)


def page_equity(pdf, eq):
    fig, (a1, a2) = plt.subplots(2, 1, figsize=A4L, sharex=True, gridspec_kw={"height_ratios": [2.4, 1]})
    a1.plot(eq.index, eq["equity"], color="#1f77b4", lw=1.2)
    a1.fill_between(eq.index, C.CAPITAL, eq["equity"], alpha=0.15, color="#1f77b4")
    a1.axhline(C.CAPITAL, ls="--", color="k", lw=0.8, label="Capital base")
    a1.yaxis.set_major_formatter(lambda x, _: f"₹{x / 1e5:.2f}L")
    a1.set_title("Equity Curve (daily, all positions flat by 15:28)")
    a1.set_ylabel("Equity (₹)")
    a1.legend(loc="upper left")
    a1.grid(alpha=0.3)
    a2.fill_between(eq.index, 0, eq["dd_pct"], color="#d62728", alpha=0.45)
    a2.plot(eq.index, eq["dd_pct"], color="darkred", lw=0.8)
    a2.set_title(f"Drawdown (% of equity) · max {eq['dd_pct'].min():.1f}% / {rupee(eq['dd_rs'].min())}")
    a2.set_ylabel("Drawdown %")
    a2.grid(alpha=0.3)
    _datefmt(a2)
    fig.tight_layout()
    pdf.savefig(fig)
    plt.close(fig)


def page_cells(pdf, eq, tr, years):
    fig = plt.figure(figsize=A4L)
    gs = fig.add_gridspec(2, 2, height_ratios=[1.4, 1], width_ratios=[1, 1.6])
    a1 = fig.add_subplot(gs[0, :])
    for name, col in CELL_COLORS.items():
        a1.plot(eq.index, eq[name], color=col, lw=1.2, label=f"{name} ({lakh(eq[name].iloc[-1])})")
    a1.plot(eq.index, eq["pnl"], color="black", lw=2, label=f"All ({lakh(eq['pnl'].iloc[-1])})")
    a1.axhline(0, color="grey", lw=0.6)
    a1.yaxis.set_major_formatter(lakh)
    a1.set_title("Cumulative Net PnL by Index / Side")
    a1.legend(loc="upper left", ncol=5)
    a1.grid(alpha=0.3)
    _datefmt(a1)
    a2 = fig.add_subplot(gs[1, 0])
    vals = [eq[n].iloc[-1] for n in CELL_COLORS]
    bars = a2.barh(list(CELL_COLORS), vals, color=list(CELL_COLORS.values()))
    for b, v in zip(bars, vals):
        a2.text(v, b.get_y() + b.get_height() / 2, f" {lakh(v)} ", va="center", ha="left" if v >= 0 else "right")
    a2.axvline(0, color="k", lw=0.8)
    a2.xaxis.set_major_formatter(lakh)
    a2.margins(x=0.3)
    a2.set_title("Net PnL by Cell")
    a2.grid(alpha=0.3, axis="x")
    a3 = fig.add_subplot(gs[1, 1])
    rows = []
    for name, g in cells(tr):
        s = stats(g, "net", years)
        if not s["Trades"]:
            rows.append([name, 0] + ["—"] * 6)
            continue
        rows.append([name, s["Trades"], f"{s['Win%']:.0f}%", rupee(s["Net"]), rupee(g["net_1pct"].sum()),
                     f"{s['PF']:.2f}" if np.isfinite(s["PF"]) else "—", rupee(s["MaxDD"]),
                     f"{rupee(s['AvgWin'])} / {rupee(s['AvgLoss'])}"])
    _table(a3, rows, ["Cell", "Trades", "Win%", "Net", "Net @1%", "PF", "Max DD", "Avg win / loss"],
           fs=7, scale=1.45, widths=[0.15, 0.08, 0.07, 0.13, 0.13, 0.07, 0.13, 0.24], loc="center")
    a3.set_title(f"Cell Statistics (net of charges + {C.SLIPPAGE:.2%} slippage)", fontsize=9)
    fig.tight_layout()
    pdf.savefig(fig)
    plt.close(fig)


def page_signals(pdf, tr):
    fig, axes = plt.subplots(len(C.TRADE_INDICES), 1, figsize=A4L, squeeze=False)
    for ax, ix in zip(axes[:, 0], C.TRADE_INDICES):
        f = D.load_forward(ix)
        dly = f.groupby("date")["price"].last()
        dly.index = pd.to_datetime(dly.index)
        dly = dly[(dly.index >= pd.Timestamp(C.BACKTEST_START)) & (dly.index <= pd.Timestamp(C.BACKTEST_END))]
        ax.plot(dly.index, dly.values, color="k", lw=0.9, label=f"{ix} (daily close of the forward)")
        g = tr[tr["index"] == ix]
        for side, mk, col in (("CALL", "^", "#2ca02c"), ("PUT", "v", "#d62728")):
            x = g[g["side"] == side]
            d = pd.to_datetime(x["date"])
            y = dly.reindex(d).values
            win = x["net"].to_numpy() > 0
            ax.scatter(d[win], y[win], marker=mk, s=30, color=col, label=f"{side.lower()} win", zorder=3)
            ax.scatter(d[~win], y[~win], marker=mk, s=45, facecolors="white", edgecolors=col, linewidths=1.4,
                       label=f"{side.lower()} loss", zorder=3)
        ax.set_title(f"{ix} with Entries (filled = winner, hollow = loser)")
        ax.legend(ncol=5, loc="upper left", fontsize=7)
        ax.grid(alpha=0.3)
        _datefmt(ax)
    fig.tight_layout()
    pdf.savefig(fig)
    plt.close(fig)


def _heat(ax, piv, title, cmap, label, fmt, center=0.0):
    vals = piv.values.astype(float)
    finite = vals[np.isfinite(vals)]
    lo, hi = (finite.min(), finite.max()) if finite.size else (-1, 1)
    if center is None:
        im = ax.imshow(vals, cmap=cmap, vmin=min(lo, -1), vmax=0, aspect="auto")
    else:
        lo, hi = min(lo, center - 1e-9), max(hi, center + 1e-9)
        im = ax.imshow(vals, cmap=cmap, norm=TwoSlopeNorm(center, lo, hi), aspect="auto")
    ax.set_xticks(range(12), MONTHS)
    ax.set_yticks(range(len(piv.index)), piv.index)
    for i in range(vals.shape[0]):
        for j in range(vals.shape[1]):
            if np.isfinite(vals[i, j]):
                ax.text(j, i, fmt(i, j, vals[i, j]), ha="center", va="center", fontsize=7.5)
    ax.set_title(title)
    plt.colorbar(im, ax=ax, label=label)


def _pivot(series):
    df = pd.DataFrame({"y": series.index.year, "m": series.index.month, "v": series.values})
    return df.pivot(index="y", columns="m", values="v").reindex(columns=range(1, 13))


def page_monthly(pdf, eq, tr):
    t = tr.assign(dt=pd.to_datetime(tr["date"]))
    grp = t.groupby(pd.Grouper(key="dt", freq="ME"))
    mpnl = grp["net"].sum()
    mcnt = grp["net"].size()
    mpnl = mpnl.reindex(pd.date_range(eq.index[0], eq.index[-1], freq="ME")).fillna(0)
    mcnt = mcnt.reindex(mpnl.index).fillna(0)
    piv_k, piv_n = _pivot(mpnl / 1000), _pivot(mcnt)
    mdd = eq.groupby(pd.Grouper(freq="ME"))["dd_pct"].min()
    fig, (a1, a2) = plt.subplots(2, 1, figsize=A4L)
    _heat(a1, piv_k, "Monthly Net PnL (₹ thousands, trades in brackets)",
          "RdYlGn", "₹ thousands", lambda i, j, v: f"{v:+.1f}k\n({int(piv_n.values[i, j])})")
    _heat(a2, _pivot(mdd), "Monthly Max Drawdown Heatmap (% of equity)", "Reds_r", "Max Drawdown %",
          lambda i, j, v: f"{v:.1f}%", center=None)
    fig.tight_layout()
    pdf.savefig(fig)
    plt.close(fig)


def page_yearly(pdf, eq, tr, legs):
    fig = plt.figure(figsize=A4)
    fig.suptitle("Year-by-Year, Slippage and Hedge", fontsize=13, fontweight="bold", y=0.97)
    t = tr.assign(year=pd.to_datetime(tr["date"]).dt.year)
    # yearly
    rows = []
    for y, g in eq.groupby(eq.index.year):
        start = eq["pnl"][eq.index.year < y].iloc[-1] if (eq.index.year < y).any() else 0.0
        x = t[t["year"] == y]
        rows.append([y, f"{100 * (g['pnl'].iloc[-1] - start) / C.CAPITAL:+.1f}%", f"{g['dd_pct'].min():.1f}%",
                     len(x), f"{100 * (x.net > 0).mean():.0f}%" if len(x) else "-", rupee(x.net.sum())]
                    + [rupee(x.loc[(x["index"] == n.split()[0]) & (x["side"] == n.split()[1].upper()), "net"].sum())
                       for n in CELL_COLORS])
    ax = fig.add_axes([0.04, 0.70, 0.92, 0.22])
    _table(ax, rows, ["Year", "Return", "Max DD", "Trades", "Win%", "Net PnL"] + list(CELL_COLORS), fs=7.5, scale=1.9)
    ax.set_title("Year-by-Year Performance", fontsize=10)
    # slippage ladder
    rows = []
    for s in C.SLIPPAGE_LADDER:
        es = entries_table(legs, s)
        rows.append([f"{s:.2%}"] + [rupee(es.loc[es["entry_id"].isin(g["entry_id"]), "net"].sum())
                                    for _, g in cells(tr)])
    ax = fig.add_axes([0.04, 0.42, 0.92, 0.22])
    _table(ax, rows, ["Slippage/side"] + [n for n, _ in cells(tr)], fs=7, scale=1.7)
    ax.set_title("Slippage Ladder (net PnL)", fontsize=10)
    # hedge effect
    rows = []
    for name, g in cells(tr):
        _, ddh = drawdown(g.groupby("date")["net"].sum()) if len(g) else (None, pd.Series([0.0]))
        _, ddn = drawdown(g.groupby("date")["main_net"].sum()) if len(g) else (None, pd.Series([0.0]))
        rows.append([name, len(g), int(g["hedged"].sum()), rupee(g["main_net"].sum()), rupee(g["net"].sum()),
                     rupee(g["main_1pct"].sum()), rupee(g["net_1pct"].sum()), rupee(ddn.min()), rupee(ddh.min())])
    ax = fig.add_axes([0.04, 0.09, 0.92, 0.27])
    _table(ax, rows, ["Cell", "Trades", "Hedged", "Net no hedge", "Net hedge", "@1% no hedge", "@1% hedge",
                      "MDD no hedge", "MDD hedge"], fs=7, scale=1.7)
    ax.set_title(f"Effect of the 0-DTE Hedge (hedge legs net {rupee(tr['hedge_net'].sum())})", fontsize=10)
    fig.text(0.04, 0.04, f"Returns on the fixed {rupee(C.CAPITAL)} capital base (sizes do not grow with profits). "
             "'No hedge' = the same trades without their hedge legs.", fontsize=7, color="#444")
    pdf.savefig(fig)
    plt.close(fig)


def page_breakdown(pdf, tr):
    fig = plt.figure(figsize=A4L)
    gs = fig.add_gridspec(2, 2)
    # first candle vs later
    a1 = fig.add_subplot(gs[0, 0])
    names = list(CELL_COLORS)
    first, later = [], []
    for n in names:
        ix, side = n.split()
        g = tr[(tr["index"] == ix) & (tr["side"] == side.upper())]
        first.append(g.loc[g["first_bar"], "net"].sum())
        later.append(g.loc[~g["first_bar"], "net"].sum())
    y = np.arange(len(names))
    a1.barh(y - 0.2, first, 0.4, label=f"{C.SESSION_OPEN} candle (entry 09:18)", color="#1f77b4")
    a1.barh(y + 0.2, later, 0.4, label="later candles", color="#ff7f0e")
    a1.set_yticks(y, names)
    a1.axvline(0, color="k", lw=0.8)
    a1.xaxis.set_major_formatter(lakh)
    a1.set_title("Net PnL: first candle vs later")
    a1.legend(fontsize=7)
    a1.grid(alpha=0.3, axis="x")
    # exit reasons
    a2 = fig.add_subplot(gs[0, 1])
    er = tr.groupby(["index", "side", "exit_reason"]).agg(n=("net", "size"), net=("net", "sum"),
                                                          avg=("net", "mean")).reset_index()
    _table(a2, [[r["index"], r.side.lower(), r.exit_reason, r.n, rupee(r.net), rupee(r.avg)] for _, r in er.iterrows()],
           ["Index", "Side", "Exit", "Trades", "Net", "Avg"], fs=7.5, scale=1.4, loc="center")
    a2.set_title("Exit Reasons (main leg; net incl. hedge)", fontsize=9)
    # entry hour
    a3 = fig.add_subplot(gs[1, 0])
    h = tr.assign(hr=tr["entry_min"] // 60).groupby("hr")["net"].agg(["sum", "size"])
    b = a3.bar([f"{i:02d}:00" for i in h.index], h["sum"], color=["#2ca02c" if v > 0 else "#d62728" for v in h["sum"]])
    for bb, n in zip(b, h["size"]):
        a3.text(bb.get_x() + bb.get_width() / 2, bb.get_height(), f"{n}", ha="center",
                va="bottom" if bb.get_height() >= 0 else "top", fontsize=7)
    a3.axhline(0, color="k", lw=0.8)
    a3.yaxis.set_major_formatter(lakh)
    a3.set_title("Net PnL by Entry Hour (labels = trades)")
    a3.grid(alpha=0.3, axis="y")
    # holding time
    a4 = fig.add_subplot(gs[1, 1])
    hold = tr["exit_min"] - tr["entry_min"]
    col = np.where(tr["net"] > 0, "#2ca02c", "#d62728")
    a4.scatter(hold, tr["net"], c=col, s=14, alpha=0.8)
    a4.axhline(0, color="k", lw=0.8)
    a4.yaxis.set_major_formatter(lakh)
    a4.set_xlabel("Holding time (minutes)")
    a4.set_title("Net PnL vs Holding Time")
    a4.grid(alpha=0.3)
    fig.tight_layout()
    pdf.savefig(fig)
    plt.close(fig)


def page_distribution(pdf, tr):
    fig, (a1, a2) = plt.subplots(1, 2, figsize=A4L)
    a1.hist(tr.net, bins=30, color="#1f77b4", alpha=0.8, edgecolor="white")
    a1.axvline(tr.net.mean(), color="red", ls="--", label=f"Mean: {rupee(tr.net.mean())}")
    a1.axvline(0, color="k", lw=0.8)
    a1.set_title("PnL Distribution (All Trades)")
    a1.set_xlabel("PnL (₹)")
    a1.set_ylabel("Count")
    a1.legend()
    a1.grid(alpha=0.3)
    w = min(20, max(5, len(tr) // 4))
    s = tr.assign(dt=pd.to_datetime(tr["date"])).set_index("dt")["net"]
    roll = 100 * (s > 0).rolling(w).mean()
    a2.plot(roll.index, roll.values, color="#2ca02c")
    a2.axhline(50, color="grey", ls="--", lw=0.8)
    a2.set_ylim(0, 100)
    a2.set_title(f"Rolling Win Rate ({w}-trade)")
    a2.set_ylabel("Win Rate %")
    a2.grid(alpha=0.3)
    _datefmt(a2)
    plt.setp(a2.get_xticklabels(), rotation=30)
    fig.tight_layout()
    pdf.savefig(fig)
    plt.close(fig)


def page_cum_top(pdf, tr):
    fig, (a1, a2) = plt.subplots(1, 2, figsize=A4L, gridspec_kw={"width_ratios": [1, 1.15]})
    c = tr.net.cumsum()
    a1.plot(range(1, len(c) + 1), c.values, color="#1f77b4")
    a1.fill_between(range(1, len(c) + 1), 0, c.values, color="#2ca02c", alpha=0.15)
    a1.yaxis.set_major_formatter(lakh)
    a1.set_title("Cumulative PnL (closed trades)")
    a1.set_xlabel("Trade #")
    a1.set_ylabel("Cumulative PnL (₹)")
    a1.grid(alpha=0.3)
    s = tr.sort_values("net")
    pick = pd.concat([s.tail(6), s.head(6)]).drop_duplicates("entry_id").sort_values("net")
    labels = [f"{r['index']} {r.side.lower()} {pd.Timestamp(r.date):%d-%b-%y} {D.mm_str(r.entry_min)}"
              for _, r in pick.iterrows()]
    cols = ["#2ca02c" if v > 0 else "#d62728" for v in pick.net]
    bars = a2.barh(labels, pick.net, color=cols)
    for b, v in zip(bars, pick.net):
        a2.text(v, b.get_y() + b.get_height() / 2, f" {lakh(v)} ", va="center", ha="left" if v >= 0 else "right",
                fontsize=7)
    a2.axvline(0, color="k", lw=0.8)
    a2.xaxis.set_major_formatter(lakh)
    a2.margins(x=0.15)
    a2.set_title("Best / Worst Trades by Net PnL")
    a2.grid(alpha=0.3, axis="x")
    fig.tight_layout()
    pdf.savefig(fig)
    plt.close(fig)


def page_trades(pdf, tr, legs):
    hedge = legs[legs["leg"] == "HEDGE"].set_index("entry_id")
    per = 34
    cols = ["#", "Date", "Index", "Side", "DTE", "Strike", "Entry", "Exit", "Buy ₹", "Sell ₹", "Exit", "Qty",
            "Hedge", "Main net", "Net"]
    n = (len(tr) - 1) // per + 1
    for start in range(0, len(tr), per):
        chunk = tr.iloc[start:start + per]
        fig = plt.figure(figsize=A4L)
        ax = fig.add_axes([0.02, 0.03, 0.96, 0.9])
        rows = []
        for i, r in chunk.iterrows():
            hd = "—"
            if r.entry_id in hedge.index:
                h = hedge.loc[r.entry_id]
                hd = f"{h.opt_type} {h.strike:.0f} {h.entry_px:.1f}->{h.exit_px:.1f}"
            rows.append([i + 1, f"{pd.Timestamp(r.date):%d-%b-%y}", r["index"], r.side.lower(), int(r.dte),
                         f"{r.strike:.0f}", D.mm_str(r.entry_min), D.mm_str(r.exit_min), f"{r.entry_px:.2f}",
                         f"{r.exit_px:.2f}", r.exit_reason, int(r.qty), hd, rupee(r.main_net), rupee(r.net)])
        tb = ax.table(cellText=rows, colLabels=cols, loc="upper center", cellLoc="center",
                      colWidths=[0.03, 0.07, 0.06, 0.04, 0.03, 0.06, 0.05, 0.05, 0.06, 0.06, 0.05, 0.04, 0.19, 0.08,
                                 0.08])
        _style(tb, 6.5, 1.25, zebra=False)
        ax.axis("off")
        for (rr, cc), cell in tb.get_celld().items():
            if rr > 0 and cc in (13, 14):
                v = chunk.iloc[rr - 1]["main_net" if cc == 13 else "net"]
                cell.set_text_props(color="#1a7f37" if v > 0 else "#c62828")
        fig.suptitle(f"Trade Log ({start // per + 1}/{n})", fontweight="bold", fontsize=11, y=0.975)
        pdf.savefig(fig)
        plt.close(fig)


def write_pdf(legs: pd.DataFrame, skips: pd.DataFrame, sessions, start: date, end: date, path=None):
    path = path or (C.RESULTS_DIR / "backtest.pdf")
    path.parent.mkdir(parents=True, exist_ok=True)
    legs = legs.drop(columns=["net"], errors="ignore")
    tr = entries_table(legs, C.SLIPPAGE)
    if tr.empty:
        return None
    hi = entries_table(legs, 0.01).set_index("entry_id")
    tr["net_1pct"] = hi.loc[tr["entry_id"], "net"].to_numpy()
    tr["main_1pct"] = hi.loc[tr["entry_id"], "main_net"].to_numpy()
    years = max((pd.Timestamp(end) - pd.Timestamp(start)).days / 365.25, 1e-9)
    eq = daily_equity(tr, sessions)
    with PdfPages(path) as pdf:
        page_metrics(pdf, metrics(eq, tr, legs, skips), start, end)
        page_equity(pdf, eq)
        page_cells(pdf, eq, tr, years)
        page_signals(pdf, tr)
        page_monthly(pdf, eq, tr)
        page_yearly(pdf, eq, tr, legs)
        page_breakdown(pdf, tr)
        page_distribution(pdf, tr)
        page_cum_top(pdf, tr)
        page_trades(pdf, tr, legs)
    print(f"wrote {path}")
    return path


if __name__ == "__main__":
    from backtest import run

    s, e = date.fromisoformat(C.BACKTEST_START), date.fromisoformat(C.BACKTEST_END)
    legs, notes, skips, sigs, sessions = run(C.TRADE_INDICES, s, e)
    write_pdf(legs, skips, sessions, s, e)
