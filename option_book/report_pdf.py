"""Multi-page A4 PDF report for the NIFTY Option Book backtest (results/backtest.pdf).
backtest.py calls write_pdf() at the end of every run."""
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
COL = {"S1": "#1f77b4", "S2": "#ff7f0e", "BOOK": "#111111"}
plt.rcParams.update({"font.size": 8, "axes.titleweight": "bold", "axes.titlesize": 10})


def rupee(x, dec=0):
    if x is None or not np.isfinite(x):
        return "-"
    s = f"{abs(x):,.{dec}f}"
    return f"-₹{s}" if x < 0 else f"₹{s}"


def kfmt(x, _=None):
    return f"{x / 1e3:,.0f}k"


def _table(ax, rows, cols, widths=None, fs=8, scale=1.3, color_col=None, values=None):
    t = ax.table(cellText=rows, colLabels=cols, loc="upper center", cellLoc="center", colWidths=widths)
    t.auto_set_font_size(False)
    t.set_fontsize(fs)
    t.scale(1, scale)
    for (r, c), cell in t.get_celld().items():
        cell.set_edgecolor("#d0d4da")
        if r == 0:
            cell.set_facecolor(HDR)
            cell.set_text_props(color="white", fontweight="bold")
        elif r % 2 == 0:
            cell.set_facecolor("#f4f6f8")
        if r and color_col is not None and c == color_col and values is not None:
            v = values[r - 1]
            if np.isfinite(v):
                cell.set_text_props(color="#1a7f37" if v > 0 else "#c62828")
    return t


def _datefmt(ax):
    ax.xaxis.set_major_locator(mdates.MonthLocator(interval=3))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y-%m"))


# ------------------------------------------------------------------ pages
def page_metrics(pdf, bk, res):
    fig = plt.figure(figsize=A4)
    fig.suptitle("NIFTY Option Book Backtest", fontsize=16, fontweight="bold", y=0.965)
    fig.text(0.5, 0.94, "Sleeve 1: 09:20 ATM short straddle (0/1 DTE)  ·  Sleeve 2: multi-timeframe Supertrend ATM option buy",
             ha="center", fontsize=8.5, color="#444")
    ax = fig.add_axes([0.06, 0.2, 0.88, 0.71])
    ax.axis("off")
    _table(ax, [[a, b] for a, b in res["headline"]], ["Metric", "Value"], widths=[0.52, 0.48], fs=8.2, scale=1.55)
    fut = sum(1 for d in bk.days if bk.sig_src.get(d) == "futures")
    prx = sum(1 for d in bk.days if bk.sig_src.get(d) == "proxy")
    p = C.SLEEVE1
    foot = (f"Data: upstox NIFTY weekly chain (1-min) {len(set(bk.s1['expiry'])) if len(bk.s1) else 0} expiries traded | "
            f"sleeve-2 signal: NIFTY front-month futures ÷ (1 + {C.CARRY_RATE:.1%}·T) on {fut} sessions, "
            f"option-chain parity forward on {prx} sessions (futures data ends 2026-06-18)\n"
            f"Sleeve 1: ATM from parity forward at {p['ref_time']}, sell CE+PE at {p['entry_time']} close, leg SL +{p['leg_sl_pct']:.0%}, "
            f"lock {p['lock_start']:,}/{p['lock_step']} ratchet, max loss {p['max_loss']:,}, exit {p['time_exit']}; lot from schedule\n"
            f"Sleeve 2: ATR {C.ATR_PERIOD} Wilder, factor {C.FACTOR_MODE} ({C.FACTOR_STD}), 5m flip + 1h + 4h gate, exit 5m & 15m against, "
            f"forced {C.S2_FORCED_EXIT} on expiry, qty {C.S2_QTY}, first weekly expiry after signal\n"
            f"Costs: S1 {C.S1_SLIPPAGE:.2%} slippage + NSE statutory; S2 {C.S2_SLIPPAGE:.2%} slippage (₹{C.S2_SLIP_FLOOR} floor) + ₹40 + 0.04% + STT 0.1% on exit. "
            f"Book = S1 day P&L + S2 P&L on exit day; % on fixed {rupee(C.CAPITAL)}.")
    import textwrap

    foot = "\n".join(textwrap.fill(line, 135) for line in foot.split("\n"))
    fig.text(0.5, 0.04, foot, ha="center", va="bottom", fontsize=6.3, color="#333", linespacing=1.5)
    pdf.savefig(fig)
    plt.close(fig)


def page_equity(pdf, b):
    x = pd.to_datetime(b.index)
    fig, (a1, a2) = plt.subplots(2, 1, figsize=A4L, sharex=True, gridspec_kw={"height_ratios": [2.4, 1]})
    a1.plot(x, b["equity"], color=COL["BOOK"], lw=1.6, label="Book (closed P&L)")
    a1.plot(x, b["equity_mtm"], color="#7f7f7f", lw=0.8, ls="--", label="Book incl. sleeve-2 open MTM")
    a1.plot(x, b["s1_cum"], color=COL["S1"], lw=1, label="Sleeve 1 straddle")
    a1.plot(x, b["s2_cum"], color=COL["S2"], lw=1, label="Sleeve 2 Supertrend")
    a1.axhline(0, color="k", lw=0.6)
    a1.yaxis.set_major_formatter(kfmt)
    a1.set_title("Cumulative net P&L (₹)")
    a1.legend(loc="upper left")
    a1.grid(alpha=0.3)
    a2.fill_between(x, 0, b["drawdown"], color="#d62728", alpha=0.45)
    a2.plot(x, b["drawdown"], color="darkred", lw=0.8)
    a2.yaxis.set_major_formatter(kfmt)
    a2.set_title("Drawdown from running peak (₹, closed book)")
    a2.grid(alpha=0.3)
    _datefmt(a2)
    fig.tight_layout()
    pdf.savefig(fig)
    plt.close(fig)


def page_sleeves(pdf, bk):
    s1, s2 = bk.s1_trades, bk.s2
    fig = plt.figure(figsize=A4L)
    gs = fig.add_gridspec(2, 2, height_ratios=[1, 1])
    a1 = fig.add_subplot(gs[0, 0])
    r1 = s1["exit_reason"].value_counts()
    a1.bar(r1.index, r1.values, color=COL["S1"])
    for i, (k, v) in enumerate(r1.items()):
        a1.text(i, v, f"{v}\n{rupee(s1[s1.exit_reason == k].net.sum())}", ha="center", va="bottom", fontsize=7)
    a1.set_title("Sleeve 1 exits (count, net)")
    a1.margins(y=0.3)
    a1.grid(alpha=0.3, axis="y")
    a2 = fig.add_subplot(gs[0, 1])
    r2 = s2["exit_reason"].value_counts()
    a2.bar(r2.index, r2.values, color=COL["S2"])
    for i, (k, v) in enumerate(r2.items()):
        a2.text(i, v, f"{v}\n{rupee(s2[s2.exit_reason == k].net.sum())}", ha="center", va="bottom", fontsize=7)
    a2.set_title("Sleeve 2 exits (count, net)")
    a2.margins(y=0.3)
    a2.grid(alpha=0.3, axis="y")
    a3 = fig.add_subplot(gs[1, :])
    a3.axis("off")
    rows = []
    for name, t in (("Sleeve 1 straddle", s1), ("  DTE 0", s1[s1.dte == 0]), ("  DTE 1", s1[s1.dte == 1]),
                    ("Sleeve 2 Supertrend", s2), ("  long call", s2[s2.side == "LONG"]), ("  long put", s2[s2.side == "SHORT"])):
        if not len(t):
            continue
        w, l = t[t.net > 0], t[t.net <= 0]
        pf = w.net.sum() / -l.net.sum() if len(l) and l.net.sum() < 0 else np.inf
        rows.append([name, len(t), f"{100 * len(w) / len(t):.0f}%", rupee(t.net.sum()), rupee(t.net.mean()),
                     rupee(w.net.mean() if len(w) else 0), rupee(l.net.mean() if len(l) else 0), f"{pf:.2f}",
                     rupee(t.net.max()), rupee(t.net.min()), rupee(t.charges.sum())])
    _table(a3, rows, ["Sleeve", "Trades", "Win%", "Net", "Avg", "Avg win", "Avg loss", "PF", "Best", "Worst", "Charges"],
           fs=8, scale=1.7)
    a3.set_title("Sleeve statistics", pad=4)
    fig.tight_layout()
    pdf.savefig(fig)
    plt.close(fig)


def _pivot(series):
    df = pd.DataFrame({"y": series.index.year, "m": series.index.month, "v": series.values})
    return df.pivot(index="y", columns="m", values="v").reindex(columns=range(1, 13))


def page_monthly(pdf, res):
    m = res["monthly"].copy()
    m.index = m.index.to_timestamp()
    fig, (a1, a2) = plt.subplots(2, 1, figsize=A4L)
    piv = _pivot(m["book"] / 1e3)
    vals = piv.values.astype(float)
    fin = vals[np.isfinite(vals)]
    lo, hi = min(fin.min(), -1), max(fin.max(), 1)
    im = a1.imshow(vals, cmap="RdYlGn", norm=TwoSlopeNorm(0, lo, hi), aspect="auto")
    a1.set_xticks(range(12), ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"])
    a1.set_yticks(range(len(piv.index)), piv.index)
    for i in range(vals.shape[0]):
        for j in range(vals.shape[1]):
            if np.isfinite(vals[i, j]):
                a1.text(j, i, f"{vals[i, j]:+.1f}k", ha="center", va="center", fontsize=8)
    a1.set_title("Monthly book P&L (₹ thousand)")
    plt.colorbar(im, ax=a1, label="₹k")
    x = np.arange(len(m))
    a2.bar(x - 0.2, m["sleeve1"], 0.4, color=COL["S1"], label="Sleeve 1")
    a2.bar(x + 0.2, m["sleeve2"], 0.4, color=COL["S2"], label="Sleeve 2")
    a2.plot(x, m["book"], "k.-", lw=1, label="Book")
    a2.set_xticks(x, [d.strftime("%b-%y") for d in m.index], rotation=60, fontsize=7)
    a2.axhline(0, color="k", lw=0.6)
    a2.yaxis.set_major_formatter(kfmt)
    a2.legend(loc="upper left", ncol=3)
    a2.grid(alpha=0.3, axis="y")
    a2.set_title("Monthly P&L by sleeve (₹)")
    fig.tight_layout()
    pdf.savefig(fig)
    plt.close(fig)


def page_yearly(pdf, bk, b):
    fig = plt.figure(figsize=A4)
    ax = fig.add_axes([0.06, 0.5, 0.88, 0.4])
    ax.axis("off")
    rows, vals = [], []
    for y, g in b.groupby(pd.to_datetime(b.index).year):
        s1 = bk.s1_trades[pd.to_datetime(bk.s1_trades["date"]).dt.year == y]
        s2 = bk.s2[pd.to_datetime(bk.s2["exit_date"]).dt.year == y]
        dd = (g["equity"] - g["equity"].cummax().clip(lower=g["equity"].iloc[0] - g["book_net"].iloc[0])).min()
        rows.append([y, rupee(g["sleeve1_net"].sum()), rupee(g["sleeve2_realised"].sum()), rupee(g["book_net"].sum()),
                     f"{100 * g['book_net'].sum() / C.CAPITAL:+.1f}%", rupee(dd), len(s1), len(s2)])
        vals.append(g["book_net"].sum())
    _table(ax, rows, ["Year", "Sleeve 1", "Sleeve 2", "Book", "Return", "Max DD (in year)", "S1 trades", "S2 trades"],
           fs=9.5, scale=2.3, color_col=3, values=vals)
    ax.set_title("Year-by-year", fontsize=13, pad=16)
    fig.text(0.06, 0.44, f"Returns on a fixed {rupee(C.CAPITAL)} (sizes do not compound). First / last year are partial.\n"
             "Sleeve-2 P&L is booked on its exit day, so its intra-trade drawdown is not in the book drawdown (spec §9).",
             fontsize=8, color="#444")
    pdf.savefig(fig)
    plt.close(fig)


def page_distribution(pdf, bk):
    s1, s2 = bk.s1_trades, bk.s2
    fig, ax = plt.subplots(2, 2, figsize=A4L)
    for a, t, name, col in ((ax[0, 0], s1, "Sleeve 1 day P&L", COL["S1"]), (ax[0, 1], s2, "Sleeve 2 trade P&L", COL["S2"])):
        a.hist(t.net, bins=40, color=col, alpha=0.85, edgecolor="white")
        a.axvline(t.net.mean(), color="red", ls="--", label=f"mean {rupee(t.net.mean())}")
        a.axvline(0, color="k", lw=0.8)
        a.set_title(name)
        a.legend()
        a.grid(alpha=0.3)
    c = s2.sort_values("net", ascending=False)["net"]
    share = c.cumsum()
    ax[1, 0].plot(range(1, len(c) + 1), share.values, color=COL["S2"])
    ax[1, 0].axhline(c.sum(), color="grey", ls="--", lw=0.8)
    ax[1, 0].yaxis.set_major_formatter(kfmt)
    ax[1, 0].set_title(f"Sleeve 2 concentration: top 3 trades {rupee(c.head(3).sum())} of {rupee(c.sum())}")
    ax[1, 0].set_xlabel("trades ranked best -> worst")
    ax[1, 0].grid(alpha=0.3)
    pick = pd.concat([s2.nlargest(6, "net"), s2.nsmallest(6, "net")]).drop_duplicates().sort_values("net")
    labels = [f"{pd.Timestamp(r.signal_time):%d-%b-%y} {r.option}" for r in pick.itertuples()]
    a = ax[1, 1]
    bars = a.barh(labels, pick.net, color=["#2ca02c" if v > 0 else "#d62728" for v in pick.net])
    for bb, v in zip(bars, pick.net):
        a.text(v, bb.get_y() + bb.get_height() / 2, f" {kfmt(v)} ", va="center", ha="left" if v >= 0 else "right", fontsize=7)
    a.axvline(0, color="k", lw=0.8)
    a.xaxis.set_major_formatter(kfmt)
    a.margins(x=0.2)
    a.set_title("Sleeve 2 best / worst trades")
    fig.tight_layout()
    pdf.savefig(fig)
    plt.close(fig)


def page_signals(pdf, bk):
    b5 = bk.b5[bk.b5["E"].dt.date >= bk.start]
    d = b5.groupby(b5["E"].dt.date).agg(close=("close", "last"), dir4h=("dir4h", "last"))
    x = pd.to_datetime(d.index)
    fig, (a1, a2) = plt.subplots(2, 1, figsize=A4L, sharex=True, gridspec_kw={"height_ratios": [3, 1]})
    a1.plot(x, d["close"], color="k", lw=0.8, label="NIFTY spot-equivalent (5m series, daily last)")
    prx = [pd.Timestamp(k) for k, v in bk.sig_src.items() if v == "proxy" and k >= bk.start]
    if prx:
        a1.axvspan(min(prx), max(prx), color="#ffe9c7", alpha=0.6, label="parity-proxy signal series")
    s2 = bk.s2_all
    for side, mk, col in (("LONG", "^", "#2ca02c"), ("SHORT", "v", "#d62728")):
        t = s2[s2.side == side]
        a1.scatter(pd.to_datetime(t.signal_time), t.close5, marker=mk, s=18, color=col, zorder=3, label=f"S2 {side.lower()} entry")
    a1.legend(loc="upper left", fontsize=7)
    a1.set_title("Sleeve-2 signal series and entries")
    a1.grid(alpha=0.3)
    a2.fill_between(x, 0, d["dir4h"], step="post", color="#8c564b", alpha=0.5)
    a2.set_yticks([-1, 0, 1])
    a2.set_title("4h Supertrend direction (entry gate)")
    a2.grid(alpha=0.3)
    _datefmt(a2)
    fig.tight_layout()
    pdf.savefig(fig)
    plt.close(fig)


def page_acceptance(pdf, res):
    sl, rc = res["slippage"], res["recon"]
    fig = plt.figure(figsize=A4L)
    fig.suptitle("Acceptance vs spec §8 (spec numbers = original backtest on its own data)", fontweight="bold", fontsize=11, y=0.97)
    a1 = fig.add_axes([0.02, 0.62, 0.96, 0.3])
    a1.axis("off")
    cols = ["Item", "Trades", "Spec"] + [c for c in sl.columns if c.startswith(("net@", "spec@"))]
    rows = [[r["item"], r["trades"], r["spec_trades"]] + [("" if r[c] == "" else rupee(float(r[c]))) for c in cols[3:]]
            for _, r in sl.iterrows()]
    _table(a1, rows, cols, widths=[0.14, 0.05, 0.05] + [0.076] * (len(cols) - 3), fs=7, scale=1.6)
    a1.set_title("Net P&L by slippage", fontsize=9)
    a2 = fig.add_axes([0.02, 0.03, 0.96, 0.55])
    a2.axis("off")
    rows = [[r.sleeve, r.key, str(r.spec)[:78], str(r.ours)[:78], rupee(r.spec_gross), rupee(r.gross) if pd.notna(r.gross) else "-",
             rupee(r.spec_net), rupee(r.net) if pd.notna(r.net) else "-"] for r in rc.itertuples()]
    t = _table(a2, rows, ["", "Key", "Spec", "This backtest", "Spec gross", "Gross", "Spec net", "Net"],
               widths=[0.03, 0.09, 0.33, 0.33, 0.055, 0.055, 0.055, 0.055], fs=5.8, scale=2.2)
    for (r, c), cell in t.get_celld().items():
        if c in (2, 3) and r:
            cell.set_text_props(ha="left")
    a2.set_title("Reference trades (§8.2 sleeve 2, §8.3 sleeve 1 NIFTY rows)", fontsize=9)
    pdf.savefig(fig)
    plt.close(fig)


def page_trades(pdf, title, rows, cols, widths, nets):
    per = 34
    n = (len(rows) - 1) // per + 1
    for start in range(0, len(rows), per):
        fig = plt.figure(figsize=A4L)
        ax = fig.add_axes([0.02, 0.03, 0.96, 0.9])
        ax.axis("off")
        _table(ax, rows[start:start + per], cols, widths=widths, fs=6.3, scale=1.25,
               color_col=len(cols) - 1, values=nets[start:start + per])
        fig.suptitle(f"{title} ({start // per + 1}/{n})", fontweight="bold", fontsize=11, y=0.975)
        pdf.savefig(fig)
        plt.close(fig)


def write_pdf(bk, res, path=None):
    path = path or (C.RESULTS_DIR / "backtest.pdf")
    b = res["daily"]
    with PdfPages(path) as pdf:
        page_metrics(pdf, bk, res)
        page_equity(pdf, b)
        page_sleeves(pdf, bk)
        page_monthly(pdf, res)
        page_yearly(pdf, bk, b)
        page_distribution(pdf, bk)
        if len(bk.b5):
            page_signals(pdf, bk)
        page_acceptance(pdf, res)
        s1 = bk.s1_trades.reset_index(drop=True)
        rows = [[i + 1, f"{pd.Timestamp(r.date):%d-%b-%y}", r.dte, f"{r.strike:.0f}", r.qty, f"{r.ce_entry:.2f}/{r.pe_entry:.2f}",
                 f"{r.ce_exit:.2f} {r.ce_exit_time}" if pd.notna(r.ce_exit) else "-",
                 f"{r.pe_exit:.2f} {r.pe_exit_time}" if pd.notna(r.pe_exit) else "-",
                 r.exit_reason, f"{r.peak_mtm:,.0f}", rupee(r.gross), rupee(r.charges), rupee(r.net)] for i, r in s1.iterrows()]
        page_trades(pdf, "Sleeve 1 trade log - NIFTY 09:20 straddle", rows,
                    ["#", "Date", "DTE", "Strike", "Qty", "CE/PE in", "CE out", "PE out", "Exit", "Peak MTM", "Gross", "Charges", "Net"],
                    [0.03, 0.07, 0.04, 0.06, 0.04, 0.11, 0.1, 0.1, 0.08, 0.07, 0.08, 0.07, 0.08], list(s1.net))
        s2 = bk.s2_all.reset_index(drop=True)
        rows = [[i + 1, f"{pd.Timestamp(r.signal_time):%d-%b-%y %H:%M}", r.side, f"{r.close5:,.2f} / {r.line5:,.2f}",
                 f"{r.dir1h:+d}/{r.dir4h:+d}", f"{r.option} {pd.Timestamp(r.expiry):%d-%b}", f"{r.entry_fill:.2f}",
                 f"{pd.Timestamp(r.exit_time):%d-%b-%y %H:%M}", r.exit_reason, f"{r.exit_fill:.2f}",
                 rupee(r.gross), rupee(r.net)] for i, r in s2.iterrows()]
        page_trades(pdf, "Sleeve 2 trade log - Supertrend MTF option buy", rows,
                    ["#", "Signal", "Side", "5m close / line", "1h/4h", "Option", "In", "Exit", "Reason", "Out", "Gross", "Net"],
                    [0.03, 0.1, 0.05, 0.13, 0.05, 0.11, 0.06, 0.1, 0.07, 0.06, 0.08, 0.08], list(s2.net))
    print(f"wrote {path}")
    return path
