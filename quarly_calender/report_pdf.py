"""Multi-page A4 PDF report (same style as logic_14_Option_buy/report_pdf.py)
for the quarterly calendar backtest. Figures are per lot on ₹2.5L capital per lot.

backtest.py calls write_pdf(out) at the end of every run -> results/backtest.pdf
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

import backtest as B
import config as C

A4 = (8.27, 11.69)
A4L = (11.69, 8.27)
HDR = "#2e3b4e"
MAIN = "L0"
CELL_COLORS = {"L0": "#000000", "L1": "#1f77b4", "L2": "#ff7f0e", "L3": "#2ca02c", "L4": "#9467bd",
               "RULES_OFF": "#d62728", "HOLD_T1": "#8c564b"}
REASON_COLORS = {"target": "#2ca02c", "T-1": "#1f77b4", "floor": "#ff7f0e", "stop": "#d62728"}
plt.rcParams.update({"font.size": 8, "axes.titleweight": "bold", "axes.titlesize": 10})


def rupee(x, dec=0):
    s = f"{abs(x):,.{dec}f}"
    return f"-₹{s}" if x < 0 else f"₹{s}"


def kfmt(x, _=None):
    return f"{x / 1e3:.0f}k"


def _style(tb, header_rows=(0,)):
    for (r, c), cell in tb.get_celld().items():
        cell.set_edgecolor("#d0d4da")
        if r in header_rows:
            cell.set_facecolor(HDR)
            cell.set_text_props(color="white", fontweight="bold")
        elif r % 2 == 0:
            cell.set_facecolor("#f4f6f8")


# ------------------------------------------------------------------ data prep
def equity_frame(out, cell=MAIN) -> pd.DataFrame:
    s = out["summ"][cell]["eq"]
    e = pd.DataFrame({"pnl": s.values}, index=pd.to_datetime(s.index))
    e["equity"] = C.CAPITAL_PER_LOT + e["pnl"]
    e["dd_pct"] = 100 * (e["equity"] / e["equity"].cummax() - 1)
    e["dd_rs"] = e["equity"] - e["equity"].cummax()
    return e


def cycles_frame(out, cell=MAIN) -> pd.DataFrame:
    rows = []
    for r in out["base"][cell]:
        if r.entry is None:
            continue
        rows.append(dict(cycle=r.cycle, entry=pd.Timestamp(r.entry), exit=pd.Timestamp(r.exit), reason=r.reason,
                         resells=r.resells, net=r.pnl, half="IS" if r.entry <= out["is_end"] else "OOS",
                         stale=bool(r.stale_exit or r.stale_run > 2 or (r.stale_days > 2 and r.stale_run > 1)),
                         legs=" | ".join(f"{a[0]} {b} {k:g} {e:%d-%b} @{p:.1f}" for a, b, k, e, p in r.legs)))
    return pd.DataFrame(rows)


def metrics(out, eq, tr) -> list[tuple[str, str]]:
    cap = C.CAPITAL_PER_LOT
    ret = eq["pnl"].diff().fillna(eq["pnl"].iloc[0]) / cap
    years = (eq.index[-1] - eq.index[0]).days / 365.25
    final = eq["equity"].iloc[-1]
    cagr = (final / cap) ** (1 / years) - 1 if years > 0 else np.nan
    sharpe = ret.mean() / ret.std() * np.sqrt(252) if ret.std() > 0 else np.nan
    neg = ret[ret < 0]
    sortino = ret.mean() / neg.std() * np.sqrt(252) if len(neg) > 1 else np.nan
    wins, losses = tr[tr.net > 0], tr[tr.net <= 0]
    pf = wins.net.sum() / -losses.net.sum() if len(losses) and losses.net.sum() < 0 else np.inf
    m = eq["equity"].resample("ME").last()
    mret = m.diff()
    mret.iloc[0] = m.iloc[0] - cap
    lad = out["ladder"][MAIN]
    s = out["summ"][MAIN]
    res = [
        ("Initial Capital (per lot)", rupee(cap)),
        ("Final Equity (MTM)", rupee(final)),
        ("Total Return", f"{100 * (final / cap - 1):.2f}%"),
        ("CAGR", f"{100 * cagr:.2f}%"),
        ("Sharpe Ratio (daily MTM)", f"{sharpe:.2f}"),
        ("Sortino Ratio", f"{sortino:.2f}"),
        ("Max Drawdown (%)", f"{eq['dd_pct'].min():.2f}%"),
        ("Max Drawdown (₹)", rupee(-eq["dd_rs"].min())),
        ("Calmar (CAGR / MaxDD)", f"{-100 * cagr / eq['dd_pct'].min():.2f}"),
        ("Total Cycles", f"{len(tr)}"),
        ("Win Rate", f"{100 * len(wins) / len(tr):.1f}%"),
        ("Profit Factor (ex-top-3)", f"{pf:.2f} ({s['pf_ex3']:.2f})"),
        ("Total Net PnL", rupee(tr.net.sum())),
        ("In-sample / Out-of-sample PnL", f"{rupee(s['is_'])} / {rupee(s['oos'])}"),
        ("Slippage cost (vs 0% slippage run)", rupee(lad["0"] - lad[f"{C.SLIPPAGE_PCT:g}"])),
        ("Net at 2x cost / after statutory", f"{rupee(lad['0.005'])} / {rupee(lad['statutory'])}"),
        ("Avg PnL/Cycle", rupee(tr.net.mean())),
        ("Avg Win", rupee(wins.net.mean() if len(wins) else 0)),
        ("Avg Loss", rupee(losses.net.mean() if len(losses) else 0)),
        ("Max Win", rupee(tr.net.max())),
        ("Max Loss", rupee(tr.net.min())),
        ("Winners / Losers", f"{len(wins)} / {len(losses)}"),
        ("Positive Months", f"{(mret > 0).sum()}/{len(mret)}"),
        ("Short-leg re-sells", f"{int(tr.resells.sum())}"),
        ("Exits: target / T-1", f"{(tr.reason == 'target').sum()} / {(tr.reason == 'T-1').sum()}"),
        (f"Deflated Sharpe (k={C.TRIALS_K})", f"{s['dsr_dsr']:.2f}"),
    ]
    for n in C.CELLS:
        if n == MAIN:
            continue
        x = out["summ"][n]
        res.append((f"{n} (cycles / win% / PnL)", f"{x['n']} / {100 * x['win']:.0f}% / {rupee(x['total'])}"))
    return res


# ------------------------------------------------------------------ pages
def page_metrics(pdf, out, mets):
    fig = plt.figure(figsize=A4)
    fig.suptitle("NIFTY Quarterly Calendar Backtest (L0, per lot)", fontsize=16, fontweight="bold", y=0.965)
    ax = fig.add_axes([0.06, 0.12, 0.88, 0.8])
    ax.axis("off")
    tb = ax.table(cellText=[[a, b] for a, b in mets], colLabels=["Metric", "Value"], loc="upper center",
                  cellLoc="center", colWidths=[0.58, 0.42])
    tb.auto_set_font_size(False)
    tb.set_fontsize(8.5)
    tb.scale(1, 1.28)
    _style(tb)
    days = out["all_days"]
    foot = (f"Data: upstox NIFTY monthly-expiry chains s3://{C.S3_BUCKET}/{C.S3_CHAIN_PREFIX}   "
            f"Period: {days[0]} -> {days[-1]} ({len(out['ok_cycles'])} cycles)\n"
            f"Entry {C.SNAP_TIME} first trading day on/after the 1st Monday | long ATM CE+PE 3rd monthly | "
            f"short {C.SHORT_DELTA:.2f}-delta CE+PE current monthly | re-sell to {C.RESELL_DELTA:.2f} delta if "
            f"|delta| < {C.RESELL_LOW} or > {C.RESELL_HIGH}\n"
            f"L0 exit: ₹22k/lot net profit or T-1 day at {C.SNAP_TIME}. {C.LOTS_PER_SET} lots per set, lot size "
            f"{C.LOT_SIZE}; figures per lot. IS = entries to {C.IS_END}.\n"
            f"Costs: max(₹{C.SLIPPAGE_MIN}, {C.SLIPPAGE_PCT:.2%} of premium) slippage per leg per side. "
            f"Returns on fixed ₹{C.CAPITAL_PER_LOT / 1e5:.1f}L per lot, not compounded.")
    fig.text(0.5, 0.045, foot, ha="center", va="bottom", fontsize=6.5, color="#333")
    pdf.savefig(fig)
    plt.close(fig)


def _datefmt(ax):
    ax.xaxis.set_major_locator(mdates.MonthLocator(interval=3))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y-%m"))


def _oos_line(ax, out):
    ax.axvline(pd.Timestamp(out["is_end"]) + pd.Timedelta(days=1), color="grey", ls=":", lw=1)


def page_equity(pdf, out, eq):
    fig, (a1, a2) = plt.subplots(2, 1, figsize=A4L, sharex=True, gridspec_kw={"height_ratios": [2.4, 1]})
    a1.plot(eq.index, eq["equity"], color="#1f77b4", lw=1.2)
    a1.fill_between(eq.index, C.CAPITAL_PER_LOT, eq["equity"], alpha=0.15, color="#1f77b4")
    a1.axhline(C.CAPITAL_PER_LOT, ls="--", color="k", lw=0.8, label="Initial Capital (per lot)")
    _oos_line(a1, out)
    a1.text(pd.Timestamp(out["is_end"]), a1.get_ylim()[1], "  out-of-sample ->", va="top", fontsize=8, color="grey")
    a1.yaxis.set_major_formatter(lambda x, _: f"₹{x / 1e5:.2f}L")
    a1.set_title(f"Equity Curve - L0 (daily mark-to-market at {C.SNAP_TIME}, per lot)")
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


def page_cells(pdf, out):
    s = out["summ"]
    fig = plt.figure(figsize=A4L)
    gs = fig.add_gridspec(2, 2, height_ratios=[1.5, 1])
    a1 = fig.add_subplot(gs[0, :])
    for n, col in CELL_COLORS.items():
        e = s[n]["eq"]
        a1.plot(pd.to_datetime(e.index), e.values, color=col, lw=2 if n == MAIN else 1.1,
                ls="--" if n in ("RULES_OFF", "HOLD_T1") else "-", label=n)
    a1.axhline(0, color="grey", lw=0.6)
    _oos_line(a1, out)
    a1.yaxis.set_major_formatter(kfmt)
    a1.set_title("Cumulative PnL by Profit Rule (MTM, per lot)")
    a1.legend(loc="upper left", ncol=7)
    a1.grid(alpha=0.3)
    _datefmt(a1)
    a2 = fig.add_subplot(gs[1, 0])
    names = list(CELL_COLORS)[::-1]
    vals = [s[n]["total"] for n in names]
    bars = a2.barh(names, vals, color=[CELL_COLORS[n] for n in names])
    for b, v in zip(bars, vals):
        a2.text(v, b.get_y() + b.get_height() / 2, f" {kfmt(v)} ", va="center", ha="left" if v >= 0 else "right")
    a2.axvline(0, color="k", lw=0.8)
    a2.xaxis.set_major_formatter(kfmt)
    a2.margins(x=0.25)
    a2.set_title("Net PnL by Profit Rule")
    a2.grid(alpha=0.3, axis="x")
    a3 = fig.add_subplot(gs[1, 1])
    a3.axis("off")
    rows = [[n, x["n"], f"{100 * x['win']:.0f}%", f"{x['pf']:.2f}", f"{x['sharpe']:.2f}", rupee(x["mdd"]),
             rupee(x["is_"]), rupee(x["oos"])] for n, x in s.items()]
    t = a3.table(cellText=rows, colLabels=["Rule", "Cycles", "Win%", "PF", "Sharpe", "MaxDD", "IS", "OOS"],
                 loc="center", cellLoc="center")
    t.auto_set_font_size(False)
    t.set_fontsize(7.5)
    t.scale(1, 1.6)
    _style(t)
    a3.set_title("Rule Statistics (L1/L2 ratchet, L3 half-book, L4 breakeven stop; dashed = diagnostics)",
                 fontsize=8)
    fig.tight_layout()
    pdf.savefig(fig)
    plt.close(fig)


def page_locks(pdf, out):
    s, lad = out["summ"], out["ladder"]
    crit = B.criteria(out)
    fig = plt.figure(figsize=A4L)
    fig.suptitle("Profit Locks vs L0: Cost Ladder and Pre-set Pass Criteria", fontweight="bold", fontsize=12, y=0.96)
    ax = fig.add_axes([0.03, 0.52, 0.94, 0.38])
    ax.axis("off")
    head = ["Rule", "Total", "PF ex-top-3", "Total ex-top-3"] + [f"Slip {x:.2%}" for x in C.COST_LADDER] + \
           ["Statutory too", "Re-sells", f"DSR k={C.TRIALS_K}"]
    rows = [[n, rupee(x["total"]), f"{x['pf_ex3']:.2f}", rupee(x["ex3"])] +
            [rupee(lad[n][f"{v:g}"]) for v in C.COST_LADDER] +
            [rupee(lad[n]["statutory"]), x["resells"], f"{x['dsr_dsr']:.2f}"] for n, x in s.items()]
    t = ax.table(cellText=rows, colLabels=head, loc="upper center", cellLoc="center")
    t.auto_set_font_size(False)
    t.set_fontsize(8)
    t.scale(1, 1.7)
    _style(t)
    ax2 = fig.add_axes([0.03, 0.12, 0.94, 0.34])
    ax2.axis("off")
    keys = list(crit[0]["crit"])
    rows = [[r["name"]] + ["yes" if r["crit"][k] else "no" for k in keys] +
            [rupee(r["gain"]), rupee(r["gain_ex3"]), "PASS" if r["passed"] else "FAIL"] for r in crit]
    wrap = {"beats L0 in IS": "beats L0\nin IS", "beats L0 in OOS": "beats L0\nin OOS",
            "MDD not worse": "MDD not\nworse", "positive at 2x cost": "positive at\n2x cost",
            "gain vs L0 ex-top-3 >= 0": "gain vs L0\nex-top-3 >= 0", ">= 12 cycles": ">= 12\ncycles"}
    t2 = ax2.table(cellText=rows, colLabels=["Lock"] + [wrap.get(k, k) for k in keys] +
                   ["Gain vs L0", "Gain vs L0\nex top-3", "Verdict"], loc="upper center", cellLoc="center")
    t2.auto_set_font_size(False)
    t2.set_fontsize(8)
    t2.scale(1, 1.9)
    _style(t2)
    for c in range(len(keys) + 4):
        t2[0, c].set_height(t2[0, c].get_height() * 1.8)
    for (r, c), cell in t2.get_celld().items():
        if r > 0:
            txt = cell.get_text().get_text()
            if txt in ("yes", "PASS"):
                cell.set_text_props(color="#1a7f37", fontweight="bold")
            elif txt in ("no", "FAIL"):
                cell.set_text_props(color="#c62828", fontweight="bold")
    passed = [r["name"] for r in crit if r["passed"]]
    msg = (f"Passed: {', '.join(passed)}" if passed else
           "No lock passes every pre-set test -> keep L0 (₹22k/lot target). Paper-trade only.")
    fig.text(0.03, 0.06, msg, fontsize=10, fontweight="bold", color="#1a7f37" if passed else "#c62828")
    pdf.savefig(fig)
    plt.close(fig)


def page_signals(pdf, out, tr):
    ch = out["ch"]
    px = {}
    for cy in out["cycles"]:
        for d in cy.days:
            f = ch.forward(cy.short_exp, d)
            if f is not None:
                px[pd.Timestamp(d)] = f
    px = pd.Series(px).sort_index()
    fig, (a0, a1) = plt.subplots(2, 1, figsize=A4L, sharex=True, gridspec_kw={"height_ratios": [2, 1]})
    a0.plot(px.index, px.values, color="k", lw=0.9, label=f"NIFTY monthly forward {C.SNAP_TIME}")
    a0.scatter(tr.entry, px.reindex(tr.entry).values, marker="^", s=30, color="#1f77b4", label="Entry", zorder=3)
    for reason, col in REASON_COLORS.items():
        g = tr[tr.reason == reason]
        if len(g):
            a0.scatter(g.exit, px.reindex(g.exit).values, marker="v", s=30, color=col, label=f"Exit: {reason}", zorder=3)
    _oos_line(a0, out)
    a0.set_title("NIFTY with L0 Entries / Exits")
    a0.legend(ncol=5, loc="upper left", fontsize=7)
    cols = ["#2ca02c" if v > 0 else "#d62728" for v in tr.net]
    a1.bar(tr.entry, tr.net, width=18, color=cols, align="edge")
    for x, n in zip(tr.entry, tr.resells):
        a1.text(x + pd.Timedelta(days=9), 0, str(n), ha="center", va="bottom", fontsize=6.5, color="#333")
    a1.axhline(0, color="k", lw=0.6)
    a1.yaxis.set_major_formatter(kfmt)
    a1.set_title("L0 PnL per Cycle (number = short-leg re-sells)")
    for a in (a0, a1):
        a.grid(alpha=0.3)
    _datefmt(a1)
    fig.tight_layout()
    pdf.savefig(fig)
    plt.close(fig)


def _heat(ax, piv, title, cmap, label, center=0.0, fmt="{:.1f}%"):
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
                ax.text(j, i, fmt.format(vals[i, j]), ha="center", va="center", fontsize=8)
    ax.set_title(title)
    plt.colorbar(im, ax=ax, label=label)


def _pivot(series):
    df = pd.DataFrame({"y": series.index.year, "m": series.index.month, "v": series.values})
    return df.pivot(index="y", columns="m", values="v").reindex(columns=range(1, 13))


def page_monthly(pdf, eq):
    m_end = eq["equity"].resample("ME").last()
    prev = m_end.shift(1)
    prev.iloc[0] = C.CAPITAL_PER_LOT
    mret = 100 * (m_end - prev) / C.CAPITAL_PER_LOT
    mdd = eq.groupby(pd.Grouper(freq="ME"))["dd_pct"].min()
    fig, (a1, a2) = plt.subplots(2, 1, figsize=A4L)
    _heat(a1, _pivot(mret), "Monthly Returns Heatmap (% of ₹2.5L per lot)", "RdYlGn", "Return %")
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
        start = eq["equity"][eq.index.year < y].iloc[-1] if (eq.index.year < y).any() else C.CAPITAL_PER_LOT
        t = tr[tr.exit.dt.year == y]
        rows.append([y, f"{100 * (g['equity'].iloc[-1] - start) / C.CAPITAL_PER_LOT:+.1f}%", f"{g['dd_pct'].min():.1f}%",
                     len(t), f"{100 * (t.net > 0).mean():.0f}%" if len(t) else "-", rupee(t.net.sum())])
    for h in ("IS", "OOS"):
        t = tr[tr.half == h]
        rows.append([h, f"{100 * t.net.sum() / C.CAPITAL_PER_LOT:+.1f}%", "-", len(t),
                     f"{100 * (t.net > 0).mean():.0f}%" if len(t) else "-", rupee(t.net.sum())])
    tb = ax.table(cellText=rows, colLabels=["Year", "Return", "Max Drawdown", "Cycles", "Win%", "Net PnL"],
                  loc="upper center", cellLoc="center")
    tb.auto_set_font_size(False)
    tb.set_fontsize(10)
    tb.scale(1, 2.4)
    _style(tb)
    ax.set_title("Year-by-Year Performance (L0, per lot)", fontsize=13, pad=20)
    fig.text(0.08, 0.38, f"Returns are on a fixed ₹{C.CAPITAL_PER_LOT / 1e5:.1f}L per lot (sizes do not grow with "
             "profits).\nPartial years: first and last year cover only the data available.\n"
             f"IS = entries up to {C.IS_END}; OOS = later entries.", fontsize=8, color="#444")
    pdf.savefig(fig)
    plt.close(fig)


def page_distribution(pdf, tr):
    fig, (a1, a2) = plt.subplots(1, 2, figsize=A4L)
    a1.hist(tr.net, bins=12, color="#1f77b4", alpha=0.8, edgecolor="white")
    a1.axvline(tr.net.mean(), color="red", ls="--", label=f"Mean: {rupee(tr.net.mean())}")
    a1.axvline(0, color="k", lw=0.8)
    a1.set_title("PnL Distribution (All Cycles, L0)")
    a1.set_xlabel("PnL per lot (₹)")
    a1.set_ylabel("Count")
    a1.legend()
    a1.grid(alpha=0.3)
    w = 6
    roll = 100 * (tr.set_index("exit").net > 0).rolling(w).mean()
    a2.plot(roll.index, roll.values, color="#2ca02c")
    a2.axhline(50, color="grey", ls="--", lw=0.8)
    a2.set_ylim(0, 100)
    a2.set_title(f"Rolling Win Rate ({w}-cycle)")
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
    a1.plot(range(1, len(c) + 1), c.values, color="#1f77b4", marker="o", ms=3)
    a1.fill_between(range(1, len(c) + 1), 0, c.values, color="#2ca02c", alpha=0.15)
    a1.yaxis.set_major_formatter(kfmt)
    a1.set_title("Cumulative PnL (closed cycles, L0)")
    a1.set_xlabel("Cycle #")
    a1.set_ylabel("Cumulative PnL per lot (₹)")
    a1.grid(alpha=0.3)
    s = tr.sort_values("net")
    pick = pd.concat([s.tail(5), s.head(5)]).drop_duplicates().sort_values("net")
    labels = [f"{r.entry:%b-%y} ({r.reason})" for r in pick.itertuples()]
    cols = ["#2ca02c" if v > 0 else "#d62728" for v in pick.net]
    bars = a2.barh(labels, pick.net, color=cols)
    for b, v in zip(bars, pick.net):
        a2.text(v, b.get_y() + b.get_height() / 2, f" {rupee(v)} ", va="center", ha="left" if v >= 0 else "right",
                fontsize=7)
    a2.axvline(0, color="k", lw=0.8)
    a2.xaxis.set_major_formatter(kfmt)
    a2.margins(x=0.25)
    a2.set_title("Best / Worst Cycles by Net PnL")
    a2.grid(alpha=0.3, axis="x")
    fig.tight_layout()
    pdf.savefig(fig)
    plt.close(fig)


def page_cycle_matrix(pdf, out):
    names = list(C.CELLS)
    pc = {}
    for n in names:
        for r in out["base"][n]:
            if r.entry:
                pc.setdefault(r.cycle, {})[n] = r.pnl
    cyc = sorted(pc)
    fig = plt.figure(figsize=A4L)
    ax = fig.add_axes([0.03, 0.04, 0.94, 0.88])
    ax.axis("off")
    rows = [[pd.Period(c, "M").strftime("%b-%y")] + [rupee(pc[c][n]) for n in names] for c in cyc]
    rows.append(["Total"] + [rupee(sum(pc[c][n] for c in cyc)) for n in names])
    t = ax.table(cellText=rows, colLabels=["Cycle"] + names, loc="upper center", cellLoc="center")
    t.auto_set_font_size(False)
    t.set_fontsize(7.5)
    t.scale(1, 1.3)
    _style(t)
    for (r, c), cell in t.get_celld().items():
        if 0 < r <= len(cyc) and c > 0:
            v = pc[cyc[r - 1]][names[c - 1]]
            cell.set_text_props(color="#1a7f37" if v > 0 else "#c62828")
        if r == len(cyc) + 1:
            cell.set_text_props(fontweight="bold")
    fig.suptitle("PnL per Cycle by Profit Rule (per lot)", fontweight="bold", fontsize=11, y=0.975)
    pdf.savefig(fig)
    plt.close(fig)


def page_trades(pdf, tr):
    per = 24
    cols = ["#", "Entry", "Exit", "Exit why", "Half", "Re-sells", "Entry legs (L = long 3rd monthly, S = short)", "Net"]
    for start in range(0, len(tr), per):
        chunk = tr.iloc[start: start + per]
        fig = plt.figure(figsize=A4L)
        ax = fig.add_axes([0.02, 0.03, 0.96, 0.9])
        ax.axis("off")
        rows = [[i + 1, f"{r.entry:%d-%b-%y}", f"{r.exit:%d-%b-%y}", r.reason + (" *" if r.stale else ""), r.half,
                 r.resells, r.legs.replace("LONG", "L").replace("SHORT", "S"), rupee(r.net)]
                for i, r in chunk.iterrows()]
        t = ax.table(cellText=rows, colLabels=cols, loc="upper center", cellLoc="left",
                     colWidths=[0.03, 0.07, 0.07, 0.07, 0.04, 0.05, 0.59, 0.08])
        t.auto_set_font_size(False)
        t.set_fontsize(6.5)
        t.scale(1, 1.4)
        for (rr, cc), cell in t.get_celld().items():
            cell.set_edgecolor("#d0d4da")
            if rr == 0:
                cell.set_facecolor(HDR)
                cell.set_text_props(color="white", fontweight="bold")
            elif cc == 7:
                v = chunk.iloc[rr - 1].net
                cell.set_text_props(color="#1a7f37" if v > 0 else "#c62828")
        n = (len(tr) - 1) // per + 1
        fig.suptitle(f"Cycle Log - L0 ({start // per + 1}/{n})", fontweight="bold", fontsize=11, y=0.975)
        fig.text(0.02, 0.015, "* stale 3rd-monthly mark (exit mark stale or >2 days without a traded bar); "
                 "P&L uses the last known price.", fontsize=7, color="#444")
        pdf.savefig(fig)
        plt.close(fig)


def write_pdf(out, path=None):
    path = path or (C.RESULTS_DIR / "backtest.pdf")
    path.parent.mkdir(parents=True, exist_ok=True)
    tr = cycles_frame(out)
    if tr.empty:
        return None
    eq = equity_frame(out)
    eq.to_csv(C.RESULTS_DIR / "daily_equity.csv")
    tr.to_csv(C.RESULTS_DIR / "trades.csv", index=False)
    with PdfPages(path) as pdf:
        page_metrics(pdf, out, metrics(out, eq, tr))
        page_equity(pdf, out, eq)
        page_cells(pdf, out)
        page_locks(pdf, out)
        page_signals(pdf, out, tr)
        page_monthly(pdf, eq)
        page_yearly(pdf, eq, tr)
        page_distribution(pdf, tr)
        page_cum_top(pdf, tr)
        page_cycle_matrix(pdf, out)
        page_trades(pdf, tr)
    print(f"wrote {path}")
    return path


if __name__ == "__main__":
    write_pdf(B.run())
