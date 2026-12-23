"""Multi-page A4 PDF report for the NIFTY VAL-Reclaim 2+2 backtest
(same layout as logic_14_Option_buy/report_pdf.py).

  python report_pdf.py      # runs the backtest and writes results/backtest.pdf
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
SIDE_COLORS = {"LONG": "#1f77b4", "SHORT": "#ff7f0e"}
SIDE_NAMES = {"LONG": "Long (buy ATM CE)", "SHORT": "Short (buy ATM PE)"}
GROUP_COLORS = {"a": "#2ca02c", "b": "#9467bd"}
GROUP_NAMES = {"a": f"Group A intraday ({C.LOTS_A} lots)", "b": f"Group B overnight ({C.LOTS_B} lots)"}
plt.rcParams.update({"font.size": 8, "axes.titleweight": "bold", "axes.titlesize": 10})


def rupee(x, dec=0):
    if x is None or not np.isfinite(x):
        return "-"
    s = f"{abs(x):,.{dec}f}"
    return f"-₹{s}" if x < 0 else f"₹{s}"


def lakh(x, _=None):
    return f"{x / 1e5:.2f}L"


def _style(tb, font=8, scale=1.3):
    tb.auto_set_font_size(False)
    tb.set_fontsize(font)
    tb.scale(1, scale)
    for (r, c), cell in tb.get_celld().items():
        cell.set_edgecolor("#d0d4da")
        if r == 0:
            cell.set_facecolor(HDR)
            cell.set_text_props(color="white", fontweight="bold")
        elif r % 2 == 0:
            cell.set_facecolor("#f4f6f8")


# ------------------------------------------------------------------ data prep
def trades_frame(t: pd.DataFrame) -> pd.DataFrame:
    tr = t[t["priced"]].copy()
    tr["net"] = tr["pnl"]
    tr["costs"] = tr["a_cost"] + tr["b_cost"]
    tr["gross"] = tr["net"] + tr["costs"]
    tr["exit"] = tr[["a_exit", "b_exit"]].max(axis=1)
    tr["hold_days"] = (tr["exit"].dt.normalize() - tr["entry_time"].dt.normalize()).dt.days
    return tr.sort_values("signal").reset_index(drop=True)


def daily_equity(tr: pd.DataFrame, f: pd.DataFrame) -> pd.DataFrame:
    """Realised equity per trading day: each lot group is booked on its exit date."""
    days = pd.DatetimeIndex(f["date"].unique())
    days = days[(days >= pd.Timestamp(C.START)) & (days <= pd.Timestamp(C.END))]
    e = pd.DataFrame(index=days)
    for side in SIDE_COLORS:
        x = tr[tr.side == side]
        book = pd.concat([x.set_index(x["a_exit"].dt.normalize())["a_pnl"],
                          x.set_index(x["b_exit"].dt.normalize())["b_pnl"]])
        e[side] = book.groupby(level=0).sum().reindex(days, fill_value=0).cumsum()
    for g in GROUP_COLORS:
        e[g] = tr.set_index(tr[f"{g}_exit"].dt.normalize())[f"{g}_pnl"].groupby(level=0).sum() \
            .reindex(days, fill_value=0).cumsum()
    e["pnl"] = e["LONG"] + e["SHORT"]
    e["equity"] = C.CAPITAL + e["pnl"]
    e["dd_rs"] = e["equity"] - e["equity"].cummax().clip(lower=C.CAPITAL)
    e["dd_pct"] = 100 * e["dd_rs"] / e["equity"].cummax().clip(lower=C.CAPITAL)
    e.index.name = "date"
    return e


def _streak(mask):
    best = cur = 0
    for v in mask:
        cur = cur + 1 if v else 0
        best = max(best, cur)
    return best


def _dd_recovery_days(eq):
    """Calendar days from the max-drawdown trough back to a new high (None if not recovered)."""
    trough = eq["dd_rs"].idxmin()
    peak = eq["equity"][:trough].max()
    after = eq["equity"][trough:]
    rec = after[after >= peak]
    return (rec.index[0] - trough).days if len(rec) else None


def metrics(eq: pd.DataFrame, tr: pd.DataFrame, t_all: pd.DataFrame) -> list[tuple[str, str]]:
    ret = eq["equity"].pct_change().dropna()
    years = (eq.index[-1] - eq.index[0]).days / 365.25
    final = eq["equity"].iloc[-1]
    cagr = (final / C.CAPITAL) ** (1 / years) - 1 if years > 0 else np.nan
    sharpe = ret.mean() / ret.std() * np.sqrt(252) if ret.std() > 0 else np.nan
    neg = ret[ret < 0]
    sortino = ret.mean() / neg.std() * np.sqrt(252) if len(neg) > 1 else np.nan
    wins, losses = tr[tr.net > 0], tr[tr.net <= 0]
    pf = wins.net.sum() / -losses.net.sum() if len(losses) and losses.net.sum() < 0 else np.inf
    m = eq["pnl"].resample("ME").last().diff()
    m.iloc[0] = eq["pnl"].resample("ME").last().iloc[0]
    rec = _dd_recovery_days(eq)
    out = [
        ("Initial Capital (reference only)", rupee(C.CAPITAL)),
        ("Final Equity (realised)", rupee(final)),
        ("Total Return", f"{100 * (final / C.CAPITAL - 1):.2f}%"),
        ("CAGR", f"{100 * cagr:.2f}%"),
        ("Sharpe Ratio (daily, realised)", f"{sharpe:.2f}"),
        ("Sortino Ratio", f"{sortino:.2f}"),
        ("Max Drawdown (%)", f"{eq['dd_pct'].min():.2f}%"),
        ("Max Drawdown (₹)", rupee(eq["dd_rs"].min())),
        ("MDD recovery", f"{rec} days" if rec is not None else "not recovered"),
        ("Calmar (CAGR / MaxDD)", f"{-100 * cagr / eq['dd_pct'].min():.2f}" if eq["dd_pct"].min() < 0 else "-"),
        ("Total Trades (signals / unpriced)", f"{len(tr)}  ({len(t_all)} / {len(t_all) - len(tr)})"),
        ("Win Rate", f"{100 * len(wins) / len(tr):.1f}%"),
        ("Profit Factor", f"{pf:.2f}"),
        ("Total Net PnL", rupee(tr.net.sum())),
        ("Total Costs (fee per spec §6)", rupee(tr.costs.sum())),
        ("Avg PnL/Trade", rupee(tr.net.mean())),
        ("Avg Win / Avg Loss", f"{rupee(wins.net.mean())} / {rupee(losses.net.mean())}"),
        ("Max Win / Max Loss", f"{rupee(tr.net.max())} / {rupee(tr.net.min())}"),
        ("Max win / loss streak", f"{_streak(tr.net > 0)} / {_streak(tr.net <= 0)}"),
        ("Positive Months (with trades)", f"{(m[m != 0] > 0).sum()}/{(m != 0).sum()}"),
        ("Avg holding (calendar days)", f"{tr.hold_days.mean():.1f}"),
    ]
    for s, name in SIDE_NAMES.items():
        g = tr[tr.side == s]
        wr = 100 * (g.net > 0).mean() if len(g) else 0
        out.append((f"{name} (trades / win% / PnL)", f"{len(g)} / {wr:.0f}% / {rupee(g.net.sum())}"))
    for g, name in GROUP_NAMES.items():
        out.append((f"{name} PnL", rupee(tr[f"{g}_pnl"].sum())))
    return out


# ------------------------------------------------------------------ pages
def page_metrics(pdf, mets, eq):
    fig = plt.figure(figsize=A4)
    fig.suptitle("NIFTY VAL-Reclaim 2+2 Backtest", fontsize=16, fontweight="bold", y=0.965)
    ax = fig.add_axes([0.06, 0.15, 0.88, 0.78])
    ax.axis("off")
    tb = ax.table(cellText=[[a, b] for a, b in mets], colLabels=["Metric", "Value"], loc="upper center",
                  cellLoc="center", colWidths=[0.55, 0.45])
    _style(tb, 8.5, 1.32)
    foot = (f"Signals: NIFTY continuous futures 1-min, carry-adjusted (÷ 1 + {C.CARRY_RATE} × dte/365); days < {C.MIN_BARS_PER_DAY} bars dropped.\n"
            f"Levels: previous completed week / quarter volume profile (bin {C.BIN_FRAC:.2%} of median, VA {C.VALUE_AREA:.0%}); "
            f"SMA{C.SMA_DAYS} regime; last {C.N_CANDLES} completed 15-min candles breakout.\n"
            f"Entry {C.ENTRY_FROM}–{C.ENTRY_TO} on next 1-min close; ATM option (parity forward, nearest expiry ≥ {C.MIN_EXPIRY_DAYS} days), "
            f"lot {C.LOT_SIZE}, {C.LOTS_A}+{C.LOTS_B} lots; stop = 4-candle low/high, target {C.TARGET_R:g}R.\n"
            f"Group A exits at {C.EOD_TIME} same day; group B held up to {C.EOD_TIME} of the last trading day before expiry.\n"
            f"Costs: fee(p) per unit per side (spec §6) × {C.COST_MULT:g}. Period {C.START} → {C.END}. "
            f"Returns on a fixed ₹{C.CAPITAL / 1e5:.0f}L, not compounded; equity is realised (booked at exit).")
    fig.text(0.5, 0.03, foot, ha="center", va="bottom", fontsize=6.3, color="#333")
    pdf.savefig(fig)
    plt.close(fig)


def _datefmt(ax):
    ax.xaxis.set_major_locator(mdates.MonthLocator(interval=3))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y-%m"))


def page_equity(pdf, eq):
    fig, (a1, a2) = plt.subplots(2, 1, figsize=A4L, sharex=True, gridspec_kw={"height_ratios": [2.4, 1]})
    a1.plot(eq.index, eq["equity"], color="#1f77b4", lw=1.2, drawstyle="steps-post")
    a1.fill_between(eq.index, C.CAPITAL, eq["equity"], alpha=0.15, color="#1f77b4", step="post")
    a1.axhline(C.CAPITAL, ls="--", color="k", lw=0.8, label="Initial Capital")
    a1.yaxis.set_major_formatter(lambda x, _: f"₹{x / 1e5:.2f}L")
    a1.set_title("Equity Curve (realised, booked at each lot group's exit)")
    a1.set_ylabel("Equity (₹)")
    a1.legend(loc="upper left")
    a1.grid(alpha=0.3)
    a2.fill_between(eq.index, 0, eq["dd_pct"], color="#d62728", alpha=0.45, step="post")
    a2.plot(eq.index, eq["dd_pct"], color="darkred", lw=0.8, drawstyle="steps-post")
    a2.set_title("Drawdown (%)")
    a2.set_ylabel("Drawdown %")
    a2.grid(alpha=0.3)
    _datefmt(a2)
    fig.tight_layout()
    pdf.savefig(fig)
    plt.close(fig)


def page_split(pdf, eq, tr):
    fig = plt.figure(figsize=A4L)
    gs = fig.add_gridspec(2, 2, height_ratios=[1.5, 1])
    a1 = fig.add_subplot(gs[0, :])
    for s, col in SIDE_COLORS.items():
        a1.plot(eq.index, eq[s], color=col, lw=1.2, label=SIDE_NAMES[s], drawstyle="steps-post")
    for g, col in GROUP_COLORS.items():
        a1.plot(eq.index, eq[g], color=col, lw=1.0, ls="--", label=GROUP_NAMES[g], drawstyle="steps-post")
    a1.plot(eq.index, eq["pnl"], color="black", lw=2, label="Total", drawstyle="steps-post")
    a1.axhline(0, color="grey", lw=0.6)
    a1.yaxis.set_major_formatter(lakh)
    a1.set_title("Cumulative PnL: Long vs Short, Intraday vs Overnight lots")
    a1.legend(loc="upper left", ncol=3)
    a1.grid(alpha=0.3)
    _datefmt(a1)

    a2 = fig.add_subplot(gs[1, 0])
    labels = [SIDE_NAMES["LONG"], SIDE_NAMES["SHORT"], GROUP_NAMES["a"], GROUP_NAMES["b"]]
    vals = [tr[tr.side == "LONG"].net.sum(), tr[tr.side == "SHORT"].net.sum(), tr.a_pnl.sum(), tr.b_pnl.sum()]
    cols = [SIDE_COLORS["LONG"], SIDE_COLORS["SHORT"], GROUP_COLORS["a"], GROUP_COLORS["b"]]
    bars = a2.barh(labels, vals, color=cols)
    for b, v in zip(bars, vals):
        a2.text(v, b.get_y() + b.get_height() / 2, f" {lakh(v)} ", va="center", ha="left" if v >= 0 else "right")
    a2.axvline(0, color="k", lw=0.8)
    a2.xaxis.set_major_formatter(lakh)
    a2.margins(x=0.3)
    a2.invert_yaxis()
    a2.set_title("Net PnL by Side / Lot Group")
    a2.grid(alpha=0.3, axis="x")

    a3 = fig.add_subplot(gs[1, 1])
    a3.axis("off")
    rows = []
    reasons = pd.concat([tr[["a_reason"]].rename(columns={"a_reason": "r"}).assign(g="A"),
                         tr[["b_reason"]].rename(columns={"b_reason": "r"}).assign(g="B")])
    for s in SIDE_COLORS:
        x = tr[tr.side == s]
        rows.append([s, len(x), f"{100 * (x.net > 0).mean():.0f}%" if len(x) else "-", rupee(x.net.mean() if len(x) else 0),
                     rupee(x.net.max() if len(x) else 0), rupee(x.net.min() if len(x) else 0)])
    t = a3.table(cellText=rows, colLabels=["Side", "Trades", "Win%", "Avg", "Best", "Worst"], loc="upper center",
                 cellLoc="center", bbox=[0, 0.6, 1, 0.38])
    _style(t, 7.5, 1)
    ct = pd.crosstab(reasons.g, reasons.r)
    t2 = a3.table(cellText=[[g] + list(ct.loc[g]) for g in ct.index], colLabels=["Group"] + list(ct.columns),
                  loc="lower center", cellLoc="center", bbox=[0, 0.05, 1, 0.38])
    _style(t2, 7.5, 1)
    a3.set_title("Side statistics  ·  exit reasons per lot group", fontsize=8)
    fig.tight_layout()
    pdf.savefig(fig)
    plt.close(fig)


def page_signals(pdf, tr, f):
    d = f[(f.date >= pd.Timestamp(C.START)) & (f.date <= pd.Timestamp(C.END))]
    daily = d.groupby("date").agg(close=("close", "last"), pw_val=("pw_val", "last"), pw_poc=("pw_poc", "last"),
                                  pw_vah=("pw_vah", "last"), pq_vah=("pq_vah", "last"), pq_val=("pq_val", "last"))
    sma = f.groupby("date")["close"].last().rolling(C.SMA_DAYS).mean().reindex(daily.index)
    fig, (a1, a2) = plt.subplots(2, 1, figsize=A4L, sharex=True, gridspec_kw={"height_ratios": [2.2, 1]})
    a1.plot(daily.index, daily.close, color="k", lw=0.9, label="NIFTY fut (carry-adj) close")
    a1.plot(sma.index, sma, color="#888", lw=0.9, ls="--", label=f"SMA{C.SMA_DAYS}")
    a1.step(daily.index, daily.pq_vah, color="#2ca02c", lw=0.8, where="post", label="prev-Q VAH")
    a1.step(daily.index, daily.pq_val, color="#d62728", lw=0.8, where="post", label="prev-Q VAL")
    for s, mk in (("LONG", "^"), ("SHORT", "v")):
        x = tr[tr.side == s]
        win = x.net > 0
        a1.scatter(x.entry_time[win], x.entry_idx[win], marker=mk, s=40, color=SIDE_COLORS[s], edgecolor="k",
                   lw=0.4, zorder=3, label=f"{s} win")
        a1.scatter(x.entry_time[~win], x.entry_idx[~win], marker=mk, s=40, facecolor="white",
                   edgecolor=SIDE_COLORS[s], lw=1, zorder=3, label=f"{s} loss")
    a1.set_title("NIFTY with entries and previous-quarter value area")
    a1.legend(ncol=4, loc="upper left", fontsize=7)
    a1.grid(alpha=0.3)
    a2.bar(tr.entry_time, tr.net, width=3, color=["#2ca02c" if v > 0 else "#d62728" for v in tr.net])
    a2.axhline(0, color="k", lw=0.6)
    a2.yaxis.set_major_formatter(lambda x, _: f"{x / 1e3:.0f}k")
    a2.set_title("Net PnL per trade (at entry date)")
    a2.grid(alpha=0.3)
    _datefmt(a2)
    fig.tight_layout()
    pdf.savefig(fig)
    plt.close(fig)


def _heat(ax, piv, title, cmap, label, fmt, center=0.0):
    vals = piv.values.astype(float)
    finite = vals[np.isfinite(vals)]
    lo, hi = (finite.min(), finite.max()) if finite.size else (-1, 1)
    if center is not None:
        lo, hi = min(lo, center - 1e-9), max(hi, center + 1e-9)
        im = ax.imshow(vals, cmap=cmap, norm=TwoSlopeNorm(center, lo, hi), aspect="auto")
    else:
        im = ax.imshow(vals, cmap=cmap, vmin=min(lo, -1e-9), vmax=0, aspect="auto")
    ax.set_xticks(range(12), ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"])
    ax.set_yticks(range(len(piv.index)), piv.index)
    for i in range(vals.shape[0]):
        for j in range(vals.shape[1]):
            if np.isfinite(vals[i, j]):
                ax.text(j, i, fmt(vals[i, j]), ha="center", va="center", fontsize=8)
    ax.set_title(title)
    plt.colorbar(im, ax=ax, label=label)


def _pivot(series):
    df = pd.DataFrame({"y": series.index.year, "m": series.index.month, "v": series.values})
    return df.pivot(index="y", columns="m", values="v").reindex(columns=range(1, 13))


def page_monthly(pdf, eq, tr):
    mp = tr.groupby(tr["exit"].dt.to_period("M"))["net"].sum()
    rng = pd.period_range(C.START, C.END, freq="M")
    mp = mp.reindex(rng, fill_value=0)
    mp.index = mp.index.to_timestamp("M")
    mret = 100 * mp / C.CAPITAL
    mdd = eq.groupby(pd.Grouper(freq="ME"))["dd_pct"].min()
    fig, (a1, a2) = plt.subplots(2, 1, figsize=A4L)
    _heat(a1, _pivot(mret), "Monthly Net PnL (% of capital, by exit month)", "RdYlGn", "Return %",
          lambda v: f"{v:.1f}%")
    _heat(a2, _pivot(mdd), "Monthly Max Drawdown (%)", "Reds_r", "Max Drawdown %", lambda v: f"{v:.1f}%", center=None)
    fig.tight_layout()
    pdf.savefig(fig)
    plt.close(fig)


def page_monthly_table(pdf, tr):
    p = tr.copy()
    p["month"] = p["signal"].dt.to_period("M")
    rows = []
    run = 0.0
    for m in pd.period_range(C.START, C.END, freq="M"):
        x = p[p.month == m]
        lo, sh = x[x.side == "LONG"], x[x.side == "SHORT"]
        tot = x.net.sum()
        run += tot
        rows.append([m.strftime("%b-%y"), len(x), int((x.net > 0).sum()), len(lo), rupee(lo.net.sum()) if len(lo) else "",
                     len(sh), rupee(sh.net.sum()) if len(sh) else "", rupee(tot), rupee(run)])
    fig = plt.figure(figsize=A4)
    ax = fig.add_axes([0.05, 0.04, 0.9, 0.88])
    ax.axis("off")
    tb = ax.table(cellText=rows, colLabels=["Month", "Trades", "Wins", "Long n", "Long ₹", "Short n", "Short ₹", "Total", "Running"],
                  loc="upper center", cellLoc="center")
    _style(tb, 7.5, 1.22)
    for r in range(1, len(rows) + 1):
        v = p[p.month == pd.Period(rows[r - 1][0], "M")].net.sum() if rows[r - 1][1] else 0
        tb[r, 7].set_text_props(color="#1a7f37" if v > 0 else ("#c62828" if v < 0 else "#333"))
    ax.set_title("Monthly Breakdown (by signal month, as in spec §7)", fontsize=12, pad=12)
    pdf.savefig(fig)
    plt.close(fig)


def page_yearly(pdf, eq, tr):
    fig = plt.figure(figsize=A4)
    ax = fig.add_axes([0.08, 0.55, 0.84, 0.35])
    ax.axis("off")
    rows = []
    for y, g in eq.groupby(eq.index.year):
        start = eq["equity"][eq.index.year < y].iloc[-1] if (eq.index.year < y).any() else C.CAPITAL
        t = tr[tr.exit.dt.year == y]
        rows.append([y, f"{100 * (g['equity'].iloc[-1] - start) / C.CAPITAL:+.1f}%", f"{g['dd_pct'].min():.1f}%",
                     len(t), f"{100 * (t.net > 0).mean():.0f}%" if len(t) else "-",
                     f"{(t.side == 'LONG').sum()} / {(t.side == 'SHORT').sum()}", rupee(t.net.sum())])
    tb = ax.table(cellText=rows, colLabels=["Year", "Return", "Max DD", "Trades", "Win%", "Long / Short", "Net PnL"],
                  loc="upper center", cellLoc="center")
    _style(tb, 10, 2.4)
    ax.set_title("Year-by-Year Performance", fontsize=13, pad=20)
    fig.text(0.08, 0.5, f"Returns are on a fixed ₹{C.CAPITAL / 1e5:.0f}L (sizes fixed at {C.LOTS_A + C.LOTS_B} lots × {C.LOT_SIZE}).\n"
             "Partial years: first and last year cover only the test window.\n"
             "Premium at risk per trade is ~4 × 65 × option price (₹25k–₹70k); the capital figure is only a yardstick.",
             fontsize=8, color="#444", va="top")
    pdf.savefig(fig)
    plt.close(fig)


def page_distribution(pdf, tr):
    fig, (a1, a2) = plt.subplots(1, 2, figsize=A4L)
    a1.hist(tr.net, bins=20, color="#1f77b4", alpha=0.8, edgecolor="white")
    a1.axvline(tr.net.mean(), color="red", ls="--", label=f"Mean: {rupee(tr.net.mean())}")
    a1.axvline(0, color="k", lw=0.8)
    a1.set_title("PnL Distribution (All Trades)")
    a1.set_xlabel("PnL (₹)")
    a1.set_ylabel("Count")
    a1.legend()
    a1.grid(alpha=0.3)
    w = min(10, max(5, len(tr) // 4))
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
    a1.plot(range(1, len(c) + 1), c.values, color="#1f77b4", marker="o", ms=2.5)
    a1.fill_between(range(1, len(c) + 1), 0, c.values, color="#2ca02c", alpha=0.15)
    a1.yaxis.set_major_formatter(lakh)
    a1.set_title("Cumulative PnL (closed trades)")
    a1.set_xlabel("Trade #")
    a1.set_ylabel("Cumulative PnL (₹)")
    a1.grid(alpha=0.3)
    s = tr.sort_values("net")
    pick = pd.concat([s.tail(6), s.head(6)]).drop_duplicates().sort_values("net")
    labels = [f"{r.side} {r.strike:.0f}{r.opt} {r.signal:%d-%b-%y}" for r in pick.itertuples()]
    cols = ["#2ca02c" if v > 0 else "#d62728" for v in pick.net]
    bars = a2.barh(labels, pick.net, color=cols)
    for b, v in zip(bars, pick.net):
        a2.text(v, b.get_y() + b.get_height() / 2, f" {v / 1e3:.1f}k ", va="center", ha="left" if v >= 0 else "right", fontsize=7)
    a2.axvline(0, color="k", lw=0.8)
    a2.xaxis.set_major_formatter(lambda x, _: f"{x / 1e3:.0f}k")
    a2.margins(x=0.15)
    a2.set_title("Best / Worst Trades by Net PnL")
    a2.grid(alpha=0.3, axis="x")
    fig.tight_layout()
    pdf.savefig(fig)
    plt.close(fig)


def page_reference(pdf):
    p = C.RESULTS_DIR / "compare_reference.csv"
    if C.COST_MULT != 1 or not p.exists():
        return
    cmp = pd.read_csv(p, parse_dates=["signal"])
    both = cmp[cmp.status == "match"]
    fig = plt.figure(figsize=A4)
    fig.suptitle("Replication check vs spec reference (§8)", fontsize=13, fontweight="bold", y=0.965)
    summ = [["Reference signals matched", f"{len(both)} / {(cmp.status != 'EXTRA').sum()}"],
            ["Missing (in reference, not here)", f"{(cmp.status == 'MISSING').sum()}"],
            ["Extra (here, not in reference)", f"{(cmp.status == 'EXTRA').sum()}"],
            ["Exit times + reasons equal (matched)", f"{int(both.exit_match.sum())} / {len(both)}"],
            ["PnL within ₹50 (matched)", f"{int((both.pnl_diff.abs() <= 50).sum())} / {len(both)}"],
            ["Total PnL here vs reference", f"{rupee(cmp.pnl.sum())} vs {rupee(cmp.pnl_ref.sum())}"]]
    ax = fig.add_axes([0.1, 0.72, 0.8, 0.2])
    ax.axis("off")
    _style(ax.table(cellText=summ, colLabels=["Check", "Result"], loc="upper center", cellLoc="center",
                    colWidths=[0.6, 0.4]), 9, 1.5)
    bad = cmp[cmp.status != "match"]
    rows = [[f"{r.signal:%Y-%m-%d %H:%M}", r.status, r.side if isinstance(r.side, str) else r.side_ref,
             rupee(r.pnl), rupee(r.pnl_ref)] for r in bad.itertuples()]
    if rows:
        ax2 = fig.add_axes([0.1, 0.38, 0.8, 0.3])
        ax2.axis("off")
        _style(ax2.table(cellText=rows, colLabels=["Signal minute", "Status", "Side", "PnL here", "PnL ref"],
                         loc="upper center", cellLoc="center"), 8.5, 1.4)
        ax2.set_title("Unmatched signals", fontsize=10)
    fig.text(0.1, 0.3,
             "Every unmatched signal traces to the previous-QUARTER value area (weekly levels all match):\n"
             "• Q2-2025: 8 days in our continuous-futures file have only 250 bars and are dropped by the < 300-bar rule,\n"
             "   so prev-Q VAH = 25,167 here vs 25,265 in the reference → extra long on 2025-07-23.\n"
             "• Q2-2026: here VAH/VAL = 24,370 / 23,439 vs reference 24,216 / 23,332 (the reference feed appears to differ\n"
             "   in late June 2026) → the 3 Aug-2026 longs fail 'close > prev-Q VAH', and the Sep-22 short fires at 11:46\n"
             "   instead of 12:50.\n"
             "Matching exactly needs the reference futures cache (.cache/fut_idx/nifty_cf_YYYY.parquet.gz).",
             fontsize=7.5, color="#333", va="top")
    pdf.savefig(fig)
    plt.close(fig)


def page_trades(pdf, tr):
    per = 30
    cols = ["#", "Signal", "Side", "Option", "Expiry", "Entry ₹", "Group A exit", "A ₹", "Group B exit", "B ₹", "Net"]
    for start in range(0, len(tr), per):
        chunk = tr.iloc[start: start + per]
        fig = plt.figure(figsize=A4L)
        ax = fig.add_axes([0.02, 0.03, 0.96, 0.9])
        ax.axis("off")
        rows = []
        for i, r in chunk.iterrows():
            rows.append([i + 1, f"{r.signal:%d-%b-%y %H:%M}", r.side, f"{r.strike:.0f}{r.opt}", f"{r.expiry:%d-%b-%y}",
                         f"{r.entry_px:.2f}", f"{r.a_exit:%d-%b %H:%M} {r.a_reason} @{r.a_px:.2f}", rupee(r.a_pnl),
                         f"{r.b_exit:%d-%b %H:%M} {r.b_reason} @{r.b_px:.2f}", rupee(r.b_pnl), rupee(r.net)])
        t = ax.table(cellText=rows, colLabels=cols, loc="upper center", cellLoc="left",
                     colWidths=[0.03, 0.1, 0.05, 0.07, 0.07, 0.06, 0.2, 0.07, 0.2, 0.07, 0.08])
        _style(t, 6.5, 1.3)
        for (rr, cc), cell in t.get_celld().items():
            if rr and cc == 10:
                v = chunk.iloc[rr - 1].net
                cell.set_text_props(color="#1a7f37" if v > 0 else "#c62828")
        n = (len(tr) - 1) // per + 1
        fig.suptitle(f"Trade Log ({start // per + 1}/{n})", fontweight="bold", fontsize=11, y=0.975)
        pdf.savefig(fig)
        plt.close(fig)


def write_pdf(t: pd.DataFrame, f: pd.DataFrame, path=None):
    path = path or (C.RESULTS_DIR / "backtest.pdf")
    path.parent.mkdir(parents=True, exist_ok=True)
    tr = trades_frame(t)
    if tr.empty:
        return None
    eq = daily_equity(tr, f)
    sfx = "" if C.COST_MULT == 1 else f"_cost{C.COST_MULT:g}x"
    eq.to_csv(C.RESULTS_DIR / f"daily_equity{sfx}.csv")
    with PdfPages(path) as pdf:
        page_metrics(pdf, metrics(eq, tr, t), eq)
        page_equity(pdf, eq)
        page_split(pdf, eq, tr)
        page_signals(pdf, tr, f)
        page_monthly(pdf, eq, tr)
        page_monthly_table(pdf, tr)
        page_yearly(pdf, eq, tr)
        page_distribution(pdf, tr)
        page_cum_top(pdf, tr)
        page_reference(pdf)
        page_trades(pdf, tr)
    print(f"wrote {path}")
    return path


if __name__ == "__main__":
    import backtest

    backtest.main()
