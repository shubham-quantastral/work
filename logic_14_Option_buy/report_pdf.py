"""Multi-page A4 PDF report for the NIFTY Option Book backtest.

  python report_pdf.py            # runs the backtest and writes results/backtest.pdf
(backtest.py also calls write_pdf() at the end of every run.)
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.colors import TwoSlopeNorm

import config as C

A4 = (8.27, 11.69)
A4L = (11.69, 8.27)
HDR = "#2e3b4e"
SLEEVE_COLORS = {"ITM": "#1f77b4", "ITMP": "#ff7f0e", "BPS": "#2ca02c", "BCS": "#d62728", "STR": "#9467bd"}
plt.rcParams.update({"font.size": 8, "axes.titleweight": "bold", "axes.titlesize": 10})


def rupee(x, dec=0):
    s = f"{abs(x):,.{dec}f}"
    return f"-₹{s}" if x < 0 else f"₹{s}"


def lakh(x, _=None):
    return f"{x / 1e5:.1f}L"


# ------------------------------------------------------------------ data prep
def daily_equity(bt) -> pd.DataFrame:
    """Mark-to-market equity at each 15:25: realised cash - costs + open legs at 15:25."""
    fills = [(t.sleeve, f) for t in bt.trades for f in t.fills]
    days = bt.days
    last_px = {}
    rows = []
    fi = sorted(fills, key=lambda x: x[1].date)
    j = 0
    cash = {s: 0.0 for s in SLEEVE_COLORS}
    pos = {}  # (sleeve, exp, typ, k) -> signed qty (units)
    for d in days:
        while j < len(fi) and fi[j][1].date <= d:
            s, f = fi[j]
            cash[s] += f.cash - f.cost
            key = (s, f.expiry, f.typ, f.strike)
            pos[key] = pos.get(key, 0) + (1 if f.side == "BUY" else -1) * f.lots * f.lot
            if pos[key] == 0:
                del pos[key]
            j += 1
        mtm = {s: 0.0 for s in SLEEVE_COLORS}
        spot = float(bt.spot[d])
        for (s, exp, typ, k), q in pos.items():
            px = bt.chain.price(d, exp, typ, k)
            if px is None:
                px = last_px.get((exp, typ, k))
            if px is None:
                px = max(spot - k, 0) if typ == "CE" else max(k - spot, 0)
            last_px[(exp, typ, k)] = px
            mtm[s] += q * px
        r = {"date": pd.Timestamp(d)}
        for s in SLEEVE_COLORS:
            r[s] = cash[s] + mtm[s]
        rows.append(r)
    e = pd.DataFrame(rows).set_index("date")
    e["pnl"] = e[list(SLEEVE_COLORS)].sum(axis=1)
    e["equity"] = C.CAPITAL + e["pnl"]
    e["dd_pct"] = 100 * (e["equity"] / e["equity"].cummax() - 1)
    e["dd_rs"] = e["equity"] - e["equity"].cummax()
    return e


def trades_frame(bt) -> pd.DataFrame:
    from backtest import SLEEVES

    rows = [dict(sleeve=t.sleeve, name=SLEEVES[t.sleeve], entry=pd.Timestamp(t.entry), exit=pd.Timestamp(t.exit),
                 rsi=t.rsi, net=t.net, gross=t.gross, costs=t.costs, detail=t.detail, reason=t.exit_reason)
            for t in bt.trades]
    return pd.DataFrame(rows).sort_values(["exit", "entry"]).reset_index(drop=True)


def metrics(eq: pd.DataFrame, tr: pd.DataFrame, bt) -> list[tuple[str, str]]:
    ret = eq["equity"].pct_change().dropna()
    years = (eq.index[-1] - eq.index[0]).days / 365.25
    final = eq["equity"].iloc[-1]
    cagr = (final / C.CAPITAL) ** (1 / years) - 1 if years > 0 else np.nan
    sharpe = ret.mean() / ret.std() * np.sqrt(252) if ret.std() > 0 else np.nan
    neg = ret[ret < 0]
    sortino = ret.mean() / neg.std() * np.sqrt(252) if len(neg) > 1 else np.nan
    wins, losses = tr[tr.net > 0], tr[tr.net <= 0]
    pf = wins.net.sum() / -losses.net.sum() if len(losses) and losses.net.sum() < 0 else np.inf
    m = eq["equity"].resample("ME").last()
    mret = m.pct_change()
    mret.iloc[0] = m.iloc[0] / C.CAPITAL - 1
    rsi = bt.rsi.reindex(bt.days)
    out = [
        ("Initial Capital", rupee(C.CAPITAL)),
        ("Final Equity (MTM)", rupee(final)),
        ("Total Return", f"{100 * (final / C.CAPITAL - 1):.2f}%"),
        ("CAGR", f"{100 * cagr:.2f}%"),
        ("Sharpe Ratio (daily MTM)", f"{sharpe:.2f}"),
        ("Sortino Ratio", f"{sortino:.2f}"),
        ("Max Drawdown (%)", f"{eq['dd_pct'].min():.2f}%"),
        ("Max Drawdown (₹)", rupee(-eq["dd_rs"].min())),
        ("Calmar (CAGR / MaxDD)", f"{-100 * cagr / eq['dd_pct'].min():.2f}"),
        ("Total Trades", f"{len(tr)}"),
        ("Win Rate", f"{100 * len(wins) / len(tr):.1f}%"),
        ("Profit Factor", f"{pf:.2f}"),
        ("Total Net PnL", rupee(tr.net.sum())),
        ("Total Costs (statutory + slippage)", rupee(tr.costs.sum())),
        ("Avg PnL/Trade", rupee(tr.net.mean())),
        ("Avg Win", rupee(wins.net.mean() if len(wins) else 0)),
        ("Avg Loss", rupee(losses.net.mean() if len(losses) else 0)),
        ("Max Win", rupee(tr.net.max())),
        ("Max Loss", rupee(tr.net.min())),
        ("Winners / Losers", f"{len(wins)} / {len(losses)}"),
        ("Positive Months", f"{(mret > 0).sum()}/{len(mret)}"),
    ]
    from backtest import SLEEVES

    for s, name in SLEEVES.items():
        g = tr[tr.sleeve == s]
        wr = 100 * (g.net > 0).mean() if len(g) else 0
        out.append((f"{name} (trades / win% / PnL)", f"{len(g)} / {wr:.0f}% / {rupee(g.net.sum())}"))
    out += [
        ("Sessions / RSI>63 blocked", f"{len(bt.days)} / {(rsi > C.RSI_MAX).sum()}"),
    ]
    return out


# ------------------------------------------------------------------ pages
def page_metrics(pdf, mets, eq, bt):
    fig = plt.figure(figsize=A4)
    fig.suptitle("NIFTY Option Book Backtest", fontsize=16, fontweight="bold", y=0.965)
    ax = fig.add_axes([0.06, 0.12, 0.88, 0.8])
    ax.axis("off")
    mets = [m for m in mets if m[1] != ""]
    tb = ax.table(cellText=[[a, b] for a, b in mets], colLabels=["Metric", "Value"], loc="upper center",
                  cellLoc="center", colWidths=[0.58, 0.42])
    tb.auto_set_font_size(False)
    tb.set_fontsize(8.5)
    tb.scale(1, 1.32)
    for (r, c), cell in tb.get_celld().items():
        cell.set_edgecolor("#d0d4da")
        if r == 0:
            cell.set_facecolor(HDR)
            cell.set_text_props(color="white", fontweight="bold")
        elif r % 2 == 0:
            cell.set_facecolor("#f4f6f8")
    prof = (f"1-min NIFTY futures ({'carry-adjusted' if C.FUT_CARRY_ADJUST else 'actual price, no carry adjustment'}); "
            "option-chain parity proxy where futures missing")
    foot = (f"Data: {bt.data_desc}\nPeriod: {bt.days[0]} -> {bt.days[-1]}\n"
            f"Book: ITM call {C.ITM_LOTS} lots | ITM put {C.ITMP_LOTS if C.ITMP_ENABLED else 0} lots | bull put / bear call spread / short strangle {C.WEEKLY_LOTS} lots each | "
            f"entries 15:25, weekly exits 09:30 on expiry | RSI(14) > {C.RSI_MAX:.0f} blocks entries\n"
            f"Volume profile: {prof}   z-window {C.Z_WINDOW} (min {C.Z_MIN_PERIODS})\n"
            f"Costs: statutory half round trip + max(₹{C.SLIPPAGE_MIN}, {C.SLIPPAGE_PCT:.0%} of price) slippage per lot per side. "
            f"Returns on fixed ₹{C.CAPITAL / 1e5:.0f}L, not compounded.")
    fig.text(0.5, 0.045, foot, ha="center", va="bottom", fontsize=6.5, color="#333")
    pdf.savefig(fig)
    plt.close(fig)


def _datefmt(ax):
    ax.xaxis.set_major_locator(mdates.MonthLocator(interval=3))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y-%m"))


def page_equity(pdf, eq):
    fig, (a1, a2) = plt.subplots(2, 1, figsize=A4L, sharex=True, gridspec_kw={"height_ratios": [2.4, 1]})
    a1.plot(eq.index, eq["equity"], color="#1f77b4", lw=1.2)
    a1.fill_between(eq.index, C.CAPITAL, eq["equity"], alpha=0.15, color="#1f77b4")
    a1.axhline(C.CAPITAL, ls="--", color="k", lw=0.8, label="Initial Capital")
    a1.yaxis.set_major_formatter(lambda x, _: f"₹{x / 1e5:.2f}L")
    a1.set_title("Equity Curve (daily mark-to-market at 15:25)")
    a1.set_ylabel("Equity (₹)")
    a1.legend(loc="upper left")
    a1.grid(alpha=0.3)
    a2.fill_between(eq.index, 0, eq["dd_pct"], color="#d62728", alpha=0.45)
    a2.plot(eq.index, eq["dd_pct"], color="darkred", lw=0.8)
    a2.set_title("Drawdown (%)")
    a2.set_ylabel("Drawdown %")
    a2.grid(alpha=0.3)
    _datefmt(a2)
    fig.tight_layout()
    pdf.savefig(fig)
    plt.close(fig)


def page_sleeves(pdf, eq, tr):
    from backtest import SLEEVES

    fig = plt.figure(figsize=A4L)
    gs = fig.add_gridspec(2, 2, height_ratios=[1.5, 1])
    a1 = fig.add_subplot(gs[0, :])
    for s, col in SLEEVE_COLORS.items():
        a1.plot(eq.index, eq[s], color=col, lw=1.2, label=SLEEVES[s])
    a1.plot(eq.index, eq["pnl"], color="black", lw=2, label="Book")
    a1.axhline(0, color="grey", lw=0.6)
    a1.yaxis.set_major_formatter(lakh)
    a1.set_title("Cumulative PnL by Sleeve (MTM)")
    a1.legend(loc="upper left", ncol=5)
    a1.grid(alpha=0.3)
    _datefmt(a1)
    a2 = fig.add_subplot(gs[1, 0])
    g = tr.groupby("sleeve")["net"].sum().reindex(list(SLEEVE_COLORS))
    bars = a2.barh([SLEEVES[s] for s in g.index], g.values, color=[SLEEVE_COLORS[s] for s in g.index])
    for b, v in zip(bars, g.values):
        a2.text(v, b.get_y() + b.get_height() / 2, f" {lakh(v)}", va="center", ha="left" if v >= 0 else "right")
    a2.axvline(0, color="k", lw=0.8)
    a2.xaxis.set_major_formatter(lakh)
    a2.margins(x=0.25)
    a2.set_title("Net PnL by Sleeve")
    a2.grid(alpha=0.3, axis="x")
    a3 = fig.add_subplot(gs[1, 1])
    a3.axis("off")
    rows = []
    for s in SLEEVE_COLORS:
        x = tr[tr.sleeve == s]
        if x.empty:
            rows.append([s, 0, "-", "-", "-", "-"])
            continue
        rows.append([s, len(x), f"{100 * (x.net > 0).mean():.0f}%", rupee(x.net.mean()), rupee(x.net.max()), rupee(x.net.min())])
    t = a3.table(cellText=rows, colLabels=["Sleeve", "Trades", "Win%", "Avg", "Best", "Worst"], loc="center", cellLoc="center")
    t.auto_set_font_size(False)
    t.set_fontsize(7.5)
    t.scale(1, 1.6)
    for (r, c), cell in t.get_celld().items():
        cell.set_edgecolor("#d0d4da")
        if r == 0:
            cell.set_facecolor(HDR)
            cell.set_text_props(color="white", fontweight="bold")
    a3.set_title("Sleeve Statistics  (ITM = ITM call, ITMP = ITM put, BPS = bull put, BCS = bear call, STR = strangle)", fontsize=8)
    fig.tight_layout()
    pdf.savefig(fig)
    plt.close(fig)


def page_signals(pdf, bt):
    s = bt.scores.reindex(bt.days)
    idx = pd.to_datetime(pd.Index(bt.days))
    fig, ax = plt.subplots(4, 1, figsize=A4L, sharex=True)
    spot = bt.spot.reindex(bt.days).values
    ax[0].plot(idx, spot, color="k", lw=0.9, label="NIFTY 15:25")
    for sl, mk in (("ITM", "^"), ("ITMP", "D"), ("BPS", "o"), ("BCS", "v"), ("STR", "s")):
        ents = [pd.Timestamp(t.entry) for t in bt.trades if t.sleeve == sl]
        ys = [bt.spot[t.entry] for t in bt.trades if t.sleeve == sl]
        ax[0].scatter(ents, ys, marker=mk, s=22, color=SLEEVE_COLORS[sl], label=sl, zorder=3)
    ax[0].set_title("NIFTY with Entries")
    ax[0].legend(ncol=5, loc="upper left", fontsize=7)
    for a, col, name in ((ax[1], "poc_score", "POC score (ITM)"), (ax[2], "roc_score", "ROC score (spreads)"),
                         (ax[3], "compression", "Compression (strangle)")):
        a.plot(idx, s[col].values, lw=0.8)
        a.axhline(C.SCORE_THRESHOLD, color="g", ls="--", lw=0.7)
        if col == "roc_score":
            a.axhline(-C.SCORE_THRESHOLD, color="r", ls="--", lw=0.7)
        a.axhline(0, color="grey", lw=0.5)
        a.set_title(name)
    for a in ax:
        a.grid(alpha=0.3)
    _datefmt(ax[-1])
    fig.tight_layout()
    pdf.savefig(fig)
    plt.close(fig)


def _heat(ax, piv, title, cmap, label, center=0.0):
    vals = piv.values.astype(float)
    finite = vals[np.isfinite(vals)]
    lo, hi = (finite.min(), finite.max()) if finite.size else (-1, 1)
    if center is not None and lo >= center:
        lo = center - 1e-9
    if center is not None and hi <= center:
        hi = center + 1e-9
    if center is None:
        im = ax.imshow(vals, cmap=cmap, vmin=min(lo, -1), vmax=0, aspect="auto")
    else:
        im = ax.imshow(vals, cmap=cmap, norm=TwoSlopeNorm(center, lo, hi), aspect="auto")
    ax.set_xticks(range(12), ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"])
    ax.set_yticks(range(len(piv.index)), piv.index)
    for i in range(vals.shape[0]):
        for j in range(vals.shape[1]):
            if np.isfinite(vals[i, j]):
                ax.text(j, i, f"{vals[i, j]:.1f}%", ha="center", va="center", fontsize=8)
    ax.set_title(title)
    plt.colorbar(im, ax=ax, label=label)


def _pivot(series):
    df = pd.DataFrame({"y": series.index.year, "m": series.index.month, "v": series.values})
    return df.pivot(index="y", columns="m", values="v").reindex(columns=range(1, 13))


def page_monthly(pdf, eq):
    m_end = eq["equity"].resample("ME").last()
    prev = m_end.shift(1)
    prev.iloc[0] = C.CAPITAL
    mret = 100 * (m_end - prev) / C.CAPITAL  # on fixed capital (book is not compounded)
    mdd = eq.groupby(pd.Grouper(freq="ME"))["dd_pct"].min()
    fig, (a1, a2) = plt.subplots(2, 1, figsize=A4L)
    _heat(a1, _pivot(mret), "Monthly Returns Heatmap (% of capital)", "RdYlGn", "Return %")
    _heat(a2, _pivot(mdd), "Monthly Max Drawdown Heatmap (%)", "Reds_r", "Max Drawdown %", center=None)
    fig.tight_layout()
    pdf.savefig(fig)
    plt.close(fig)


def page_yearly(pdf, eq, tr):
    fig = plt.figure(figsize=A4)
    ax = fig.add_axes([0.08, 0.45, 0.84, 0.45])
    ax.axis("off")
    rows = []
    for y, g in eq.groupby(eq.index.year):
        start = eq["equity"][eq.index.year < y].iloc[-1] if (eq.index.year < y).any() else C.CAPITAL
        t = tr[tr.exit.dt.year == y]
        rows.append([y, f"{100 * (g['equity'].iloc[-1] - start) / C.CAPITAL:+.1f}%", f"{g['dd_pct'].min():.1f}%",
                     len(t), f"{100 * (t.net > 0).mean():.0f}%" if len(t) else "-", rupee(t.net.sum())])
    tb = ax.table(cellText=rows, colLabels=["Year", "Return", "Max Drawdown", "Trades", "Win%", "Net PnL"],
                  loc="upper center", cellLoc="center")
    tb.auto_set_font_size(False)
    tb.set_fontsize(10)
    tb.scale(1, 2.4)
    for (r, c), cell in tb.get_celld().items():
        cell.set_edgecolor("#d0d4da")
        if r == 0:
            cell.set_facecolor(HDR)
            cell.set_text_props(color="white", fontweight="bold")
    ax.set_title("Year-by-Year Performance", fontsize=13, pad=20)
    fig.text(0.08, 0.38, "Returns are on the fixed ₹10L book (sizes do not grow with profits).\n"
             "Partial years: first and last year cover only the data available.", fontsize=8, color="#444")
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
    roll = 100 * (tr.set_index("exit").net > 0).rolling(w).mean()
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
    pick = pd.concat([s.tail(6), s.head(6)]).drop_duplicates().sort_values("net")
    labels = [f"{r.sleeve} {r.entry:%d-%b-%y}" for r in pick.itertuples()]
    cols = ["#2ca02c" if v > 0 else "#d62728" for v in pick.net]
    bars = a2.barh(labels, pick.net, color=cols)
    for b, v in zip(bars, pick.net):
        a2.text(v, b.get_y() + b.get_height() / 2, f" {lakh(v)} ", va="center", ha="left" if v >= 0 else "right", fontsize=7)
    a2.axvline(0, color="k", lw=0.8)
    a2.xaxis.set_major_formatter(lakh)
    a2.margins(x=0.15)
    a2.set_title("Best / Worst Trades by Net PnL")
    a2.grid(alpha=0.3, axis="x")
    fig.tight_layout()
    pdf.savefig(fig)
    plt.close(fig)


def page_trades(pdf, tr):
    per = 34
    cols = ["#", "Entry", "Exit", "Sleeve", "RSI", "Detail", "Net"]
    for start in range(0, len(tr), per):
        chunk = tr.iloc[start : start + per]
        fig = plt.figure(figsize=A4L)
        ax = fig.add_axes([0.02, 0.03, 0.96, 0.9])
        ax.axis("off")
        rows = []
        for i, r in chunk.iterrows():
            det = r.detail if r.sleeve not in ("ITM", "ITMP") else f"{r.detail.split('|')[1].strip()} | {r.reason}"
            rows.append([i + 1, f"{r.entry:%d-%b-%y}", f"{r.exit:%d-%b-%y}", r.sleeve, f"{r.rsi:.1f}", det[:105], rupee(r.net)])
        t = ax.table(cellText=rows, colLabels=cols, loc="upper center", cellLoc="left",
                     colWidths=[0.03, 0.07, 0.07, 0.05, 0.04, 0.64, 0.08])
        t.auto_set_font_size(False)
        t.set_fontsize(6.5)
        t.scale(1, 1.25)
        for (rr, cc), cell in t.get_celld().items():
            cell.set_edgecolor("#d0d4da")
            if rr == 0:
                cell.set_facecolor(HDR)
                cell.set_text_props(color="white", fontweight="bold")
            elif cc == 6:
                v = chunk.iloc[rr - 1].net
                cell.set_text_props(color="#1a7f37" if v > 0 else "#c62828")
        n = (len(tr) - 1) // per + 1
        fig.suptitle(f"Trade Log ({start // per + 1}/{n})", fontweight="bold", fontsize=11, y=0.975)
        pdf.savefig(fig)
        plt.close(fig)


def write_pdf(bt, path=None):
    path = path or (C.RESULTS_DIR / "backtest.pdf")
    path.parent.mkdir(parents=True, exist_ok=True)
    tr = trades_frame(bt)
    if tr.empty:
        return None
    eq = daily_equity(bt)
    eq.to_csv(C.RESULTS_DIR / "daily_equity.csv")
    with PdfPages(path) as pdf:
        page_metrics(pdf, metrics(eq, tr, bt), eq, bt)
        page_equity(pdf, eq)
        page_sleeves(pdf, eq, tr)
        page_signals(pdf, bt)
        page_monthly(pdf, eq)
        page_yearly(pdf, eq, tr)
        page_distribution(pdf, tr)
        page_cum_top(pdf, tr)
        page_trades(pdf, tr)
    print(f"wrote {path}")
    return path


if __name__ == "__main__":
    import data as D
    from backtest import Backtest

    D.build_cache()
    write_pdf(Backtest().run())
