"""Reports: CSVs, summary.txt (section 4.5 metrics), reconciliation against the
spec's reference trades, daily MTM equity, equity.png and a multi-page PDF."""
from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

import numpy as np
import pandas as pd
import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.colors import TwoSlopeNorm

import config as C
import data as D
import reference as R
from book import Fill, Trade, capital_base, fmt_rs, metrics, metrics_text

A4 = (8.27, 11.69)
A4L = (11.69, 8.27)
HDR = "#2e3b4e"
COLORS = {"NIFTY short": "#d62728", "NIFTY long": "#2ca02c", "BANKNIFTY short": "#ff7f0e",
          "BANKNIFTY long": "#1f77b4"}
plt.rcParams.update({"font.size": 8, "axes.titleweight": "bold", "axes.titlesize": 10})


# =================================================================== frames
def bucket(t: Trade) -> str:
    return f"{t.index} {t.side}"


def trades_frame(trades: list[Trade]) -> pd.DataFrame:
    rows = []
    for i, t in enumerate(sorted(trades, key=lambda x: x.entry), 1):
        m = t.meta
        r = dict(n=i, strategy=t.strategy, index=t.index, side=t.side, entry=t.entry, exit=t.exit,
                 exit_reason=t.exit_reason, lot=t.lot, gross_pts=round(t.gross_pts, 2), gross=round(t.gross),
                 costs=round(t.costs()), net=round(t.net()), net_slip_0_1=round(t.net(0.001)),
                 net_slip_0_5=round(t.net(0.005)), capital=round(t.capital),
                 ret_on_capital_pct=round(100 * t.net() / t.capital, 2) if t.capital else np.nan,
                 flags=",".join(sorted(t.flags)))
        for k, v in m.items():
            if isinstance(v, float):
                v = round(v, 2)
            r[k] = v
        if t.index == "BANKNIFTY":
            r["net_flat30"] = round(net_with_lot(t, C.BANKNIFTY_FLAT_LOT))
        r["events"] = " | ".join(t.events)
        r["fills"] = " ; ".join(f.label() for f in t.fills)
        rows.append(r)
    return pd.DataFrame(rows)


def fills_frame(trades: list[Trade]) -> pd.DataFrame:
    rows = []
    for i, t in enumerate(sorted(trades, key=lambda x: x.entry), 1):
        for f in t.fills:
            rows.append(dict(trade=i, index=t.index, side=t.side, ts=f.ts, expiry=f.expiry, type=f.typ,
                             strike=f.strike, action=f.side, lots=f.lots, lot=f.lot, price=f.price,
                             slippage_rs=round(f.cost(), 2), note=f.note))
    return pd.DataFrame(rows)


def net_with_lot(t: Trade, lot: int, pct=None) -> float:
    fs = [Fill(f.ts, f.expiry, f.typ, f.strike, f.side, f.price, f.lots, lot, f.note) for f in t.fills]
    return sum(f.cash for f in fs) - sum(f.cost(pct) for f in fs)


class _LotTrade:
    """Light wrapper so metrics() can run on BANKNIFTY flat-30 lots."""

    def __init__(self, t, lot):
        self.t, self._lot = t, lot
        self.entry, self.exit, self.capital = t.entry, t.exit, t.capital * lot / max(t.lot, 1)

    def net(self, pct=None):
        return net_with_lot(self.t, self._lot, pct) if self.t.index == "BANKNIFTY" else self.t.net(pct)

    @property
    def gross(self):
        return net_with_lot(self.t, self._lot, 0) if self.t.index == "BANKNIFTY" else self.t.gross

    def costs(self, pct=None):
        return self.gross - self.net(pct)


# =================================================================== reconciliation
def _match(trades, key):
    return {key(t): t for t in trades}


def reconcile_weekly(trades: list[Trade]) -> pd.DataFrame:
    ref = pd.DataFrame(R.WEEKLY, columns=R.WEEKLY_COLS)
    ours = {t.meta["setup_week"]: t for t in trades if t.side == "short"}
    rows = []
    for r in ref.itertuples():
        t = ours.get(r.setup_week)
        row = dict(id=r.id, setup_week=r.setup_week, ref_entry=r.entry, ref_gross_pts=r.gross_pts, ref_net=r.net)
        if t is None:
            row.update(status="MISSING", note="no trade for this setup week")
            rows.append(row)
            continue
        m = t.meta
        legs = {f.note: f for f in t.fills}
        exits = [f for f in t.fills if f.note == "exit"]
        ex = {(f.strike): f.price for f in exits}
        diffs = {
            "static_poc": m["static_poc"] - r.static_poc, "static_val": m["static_val"] - r.static_val,
            "week_high": m["week_high"] - r.week_high, "week_low": m["week_low"] - r.week_low,
            "entry_poc": m["entry_poc"] - r.entry_poc, "trigger_high": m["trigger_high"] - r.trigger_high,
            "trigger_close": m["trigger_close"] - r.trigger_close,
        }
        same_strikes = m["itm"] == r.itm and m["atm"] == r.atm
        leg_d = []
        if same_strikes:
            leg_d = [legs["entry ITM"].price - r.itm_in, legs["entry ATM"].price - r.atm_in,
                     ex.get(float(r.itm), np.nan) - r.itm_out, ex.get(float(r.atm), np.nan) - r.atm_out]
            if pd.notna(r.conv_px) and "2:2 conversion" in legs:
                leg_d.append(legs["2:2 conversion"].price - r.conv_px)
        conv = m.get("conversion")
        row.update(
            our_entry=f"{t.entry:%Y-%m-%d %H:%M}", our_itm=m["itm"], ref_itm=r.itm, our_atm=m["atm"], ref_atm=r.atm,
            our_conv=f"{conv:%Y-%m-%d %H:%M}" if conv else "", ref_conv=r.conv_time if isinstance(r.conv_time, str) else "",
            our_gross_pts=round(t.gross_pts, 2), d_gross_pts=round(t.gross_pts - r.gross_pts, 2),
            our_lot=t.lot, our_net=round(t.net()), d_net=round(t.net() - r.net),
            max_level_diff=round(max(abs(v) for v in diffs.values()), 2),
            max_leg_diff=round(np.nanmax(np.abs(leg_d)), 2) if leg_d else np.nan,
            flags=",".join(sorted(t.flags)),
        )
        ok_entry = f"{t.entry:%Y-%m-%d %H:%M}" == r.entry
        ok_conv = row["our_conv"] == row["ref_conv"]
        # reference levels are printed to 2 decimals: <= 0.0105 is rounding
        if ok_entry and same_strikes and ok_conv and abs(row["d_gross_pts"]) < 0.005 and row["max_level_diff"] <= 0.0105:
            row["status"] = "EXACT"
        elif ok_entry and same_strikes and (np.isnan(row["max_leg_diff"]) or row["max_leg_diff"] <= R.TOL_WEEKLY):
            row["status"] = "WITHIN TOL"
        else:
            row["status"] = "MISMATCH"
        notes = []
        if not ok_entry:
            notes.append(f"entry {row['our_entry']} vs {r.entry}")
        if not same_strikes:
            notes.append(f"strikes {m['itm']:.0f}/{m['atm']:.0f} vs {r.itm}/{r.atm}")
        if not ok_conv:
            notes.append(f"2:2 {row['our_conv'] or 'none'} vs {row['ref_conv'] or 'none'}")
        if row["max_level_diff"] > 0.0105:
            notes.append(f"levels differ by up to {row['max_level_diff']:.2f}")
        if t.lot != r.lot:
            notes.append(f"lot {t.lot} vs {r.lot}")
        row["note"] = "; ".join(notes)
        rows.append(row)
    ref_weeks = set(ref["setup_week"])
    for t in trades:
        if t.meta["setup_week"] not in ref_weeks:
            rows.append(dict(id="extra", setup_week=t.meta["setup_week"], our_entry=f"{t.entry:%Y-%m-%d %H:%M}",
                             our_gross_pts=round(t.gross_pts, 2), our_net=round(t.net()), status="EXTRA",
                             flags=",".join(sorted(t.flags)), note=f"{t.side} trade not in reference"))
    return pd.DataFrame(rows)


def reconcile_quarterly(trades: list[Trade]) -> pd.DataFrame:
    ref = pd.DataFrame(R.QUARTERLY, columns=R.QUARTERLY_COLS)
    rows, used = [], set()
    for r in ref.itertuples():
        cands = [t for t in trades if t.index == r.index and t.side == r.side and id(t) not in used]
        exact = [t for t in cands if f"{t.entry:%Y-%m-%d}" == r.entry]
        near = sorted(cands, key=lambda t: abs((t.entry.date() - date.fromisoformat(r.entry)).days))
        t = exact[0] if exact else (near[0] if near and abs((near[0].entry.date() - date.fromisoformat(r.entry)).days) <= 20 else None)
        row = dict(id=r.id, index=r.index, side=r.side, ref_entry=r.entry, ref_exit=r.exit, ref_reason=r.exit_reason,
                   ref_gross_pts=r.gross_pts, ref_lot=r.lot, ref_net=r.net)
        if t is None:
            row.update(status="MISSING", note="no matching trade")
            rows.append(row)
            continue
        used.add(id(t))
        m = t.meta
        ent = [f for f in t.fills if f.note.startswith("entry")]
        itm = next((f for f in ent if f.side == "BUY"), None)
        atm = next((f for f in ent if f.side == "SELL"), None)
        row.update(our_entry=f"{t.entry:%Y-%m-%d}", our_exit=f"{t.exit:%Y-%m-%d}", our_reason=t.exit_reason,
                   d_entry_close=round(m["entry_close"] - r.entry_close, 2), d_far_edge=round(m["far_edge"] - r.far_edge, 2),
                   our_itm=itm.strike if itm else None, ref_itm=r.itm, our_atm=atm.strike if atm else None, ref_atm=r.atm,
                   d_itm_px=round(itm.price - r.itm_px, 2) if itm and itm.strike == r.itm else np.nan,
                   d_atm_px=round(atm.price - r.atm_px, 2) if atm and atm.strike == r.atm else np.nan,
                   our_gross_pts=round(t.gross_pts, 2), d_gross_pts=round(t.gross_pts - r.gross_pts, 2),
                   our_lot=t.lot, our_net=round(t.net()), our_net_flat30=round(net_with_lot(t, 30)) if t.index == "BANKNIFTY" else round(t.net()),
                   flags=",".join(sorted(t.flags)))
        same = (row["our_entry"] == r.entry and row["our_exit"] == r.exit and t.exit_reason == r.exit_reason
                and itm and itm.strike == r.itm and atm and atm.strike == r.atm)
        if same and abs(row["d_gross_pts"]) < 0.005:
            row["status"] = "EXACT"
        elif same and abs(row["d_gross_pts"]) <= R.TOL_QUARTERLY * 6:
            row["status"] = "WITHIN TOL"
        else:
            row["status"] = "MISMATCH"
        notes = []
        if row["our_entry"] != r.entry:
            notes.append(f"entry {row['our_entry']} vs {r.entry}")
        if row["our_exit"] != r.exit or t.exit_reason != r.exit_reason:
            notes.append(f"exit {row['our_exit']} {t.exit_reason} vs {r.exit} {r.exit_reason}")
        if itm and (itm.strike != r.itm or atm.strike != r.atm):
            notes.append(f"entry strikes {itm.strike:.0f}/{atm.strike:.0f} vs {r.itm}/{r.atm}")
        if abs(row["d_far_edge"]) > 0.01:
            notes.append(f"far edge {m['far_edge']:,.2f} vs {r.far_edge:,.2f}")
        lots = sorted({f.lot for f in t.fills})
        if lots != [r.lot]:
            notes.append(f"lots {lots} vs flat {r.lot}")
        row["note"] = "; ".join(notes)
        rows.append(row)
    for t in trades:
        if id(t) not in used:
            rows.append(dict(id="extra", index=t.index, side=t.side, our_entry=f"{t.entry:%Y-%m-%d}",
                             our_exit=f"{t.exit:%Y-%m-%d}", our_reason=t.exit_reason, our_gross_pts=round(t.gross_pts, 2),
                             our_net=round(t.net()), status="EXTRA", flags=",".join(sorted(t.flags)),
                             note="trade not in reference"))
    return pd.DataFrame(rows)


# =================================================================== daily MTM equity
def daily_equity(trades: list[Trade]) -> pd.DataFrame:
    """Mark-to-market P&L at each day's EOD (net of costs already incurred)."""
    if not trades:
        return pd.DataFrame()
    syms = sorted({t.index for t in trades})
    days = sorted(set().union(*[set(D.futures_1min(s)["date"]) for s in syms]))
    first = min(t.entry for t in trades).date()
    last = max(t.exit for t in trades).date()
    days = [d for d in days if first <= d <= last]
    chains = {s: D.Chains(s, cache_files=4) for s in syms}
    fut = {s: None for s in syms}
    fills = sorted([(f, t) for t in trades for f in t.fills], key=lambda x: x[0].ts)
    j, cash, pos, last_px = 0, {}, {}, {}
    rows = []
    for d in days:
        while j < len(fills) and fills[j][0].ts.date() <= d:
            f, t = fills[j]
            b = bucket(t)
            cash[b] = cash.get(b, 0.0) + f.cash - f.cost()
            key = (b, t.index, f.expiry, f.typ, f.strike, f.lot)
            pos[key] = pos.get(key, 0) + (f.lots if f.side == "BUY" else -f.lots)
            if pos[key] == 0:
                del pos[key]
            last_px[(t.index, f.expiry, f.typ, f.strike)] = f.price
            j += 1
        mtm = {}
        eods = {}
        for (b, s, e, ty, k, lot), n in pos.items():
            pk = (s, e, ty, k)
            px = None
            if ty == "FUT":
                if fut[s] is None:
                    fut[s] = D.futures_contract_daily(s)
                r = fut[s][(fut[s]["expiry"] == e) & (fut[s]["date"] == d)]
                px = float(r["last"].iloc[0]) if len(r) else None
            else:
                if (s, e) not in eods:
                    eods[(s, e)] = chains[s].eod(e, d)
                sn = eods[(s, e)]
                if sn is not None:
                    r = sn[(sn["type"] == ty) & (sn["strike"] == k)]
                    px = float(r["close"].iloc[0]) if len(r) else None
            px = last_px.get(pk) if px is None else px
            last_px[pk] = px
            mtm[b] = mtm.get(b, 0.0) + n * lot * px
        r = {"date": pd.Timestamp(d)}
        for b in set(cash) | set(mtm):
            r[b] = cash.get(b, 0.0) + mtm.get(b, 0.0)
        rows.append(r)
    e = pd.DataFrame(rows).set_index("date").fillna(0.0).sort_index()
    e = e.reindex(columns=sorted(e.columns))
    e["pnl"] = e.sum(axis=1)
    e["dd_rs"] = e["pnl"] - e["pnl"].cummax().clip(lower=0)
    return e


# =================================================================== text
def summary_text(name: str, trades: list[Trade], notes: list[str], extra: str = "") -> str:
    m = metrics(trades)
    out = [f"{name}", "=" * len(name), "",
           f"Data: futures source '{C.FUT_SOURCE}', short days {'dropped' if C.DROP_SHORT_DAYS else 'kept'}, "
           f"proxy after the futures data (flagged per trade)",
           f"Costs: slippage {C.SLIPPAGE_PCT:.2%} of premium per leg per side (min ₹{C.SLIPPAGE_MIN} per leg order)", ""]
    out.append(metrics_text(m, f"All trades @ {C.SLIPPAGE_PCT:.2%} slippage"))
    # stress
    out.append("Slippage stress (same trades, same capital base)")
    cap = capital_base(trades) if trades else 0
    out.append("  slippage     net         PF    win%   MDD        ret/MDD")
    for pct in C.STRESS_SLIPPAGE:
        mm = metrics(trades, pct, cap)
        if mm.get("trades"):
            out.append(f"  {pct:6.2%}  {fmt_rs(mm['net']):>11}  {mm['pf']:6.2f}  {mm['win_pct']:5.0f}  {fmt_rs(mm['mdd']):>10}  {mm['ret_mdd']:6.2f}")
    out.append("")
    # buckets
    bks = sorted({bucket(t) for t in trades})
    if len(bks) > 1:
        out.append("By index / side")
        out.append("  bucket             trades  win%         net    gross pts")
        for b in bks:
            g = [t for t in trades if bucket(t) == b]
            mm = metrics(g)
            out.append(f"  {b:18s} {mm['trades']:6d} {mm['win_pct']:5.0f} {fmt_rs(mm['net']):>11} {sum(t.gross_pts for t in g):+11.2f}")
        out.append("")
    clean = [t for t in trades if "proxy_levels" not in t.flags]
    if len(clean) != len(trades):
        out.append(metrics_text(metrics(clean), f"Excluding trades that touch chain-proxy data ({len(trades) - len(clean)} trades)"))
    if any(t.index == "BANKNIFTY" for t in trades):
        lt = [_LotTrade(t, C.BANKNIFTY_FLAT_LOT) for t in trades]
        mm = metrics(lt)
        out.append(f"BANKNIFTY lots: actual exchange lot per expiry (above) vs flat {C.BANKNIFTY_FLAT_LOT} (reference): "
                   f"net {fmt_rs(m['net'])} vs {fmt_rs(mm['net'])}, MDD {fmt_rs(m['mdd'])} vs {fmt_rs(mm['mdd'])}")
        out.append("")
    if extra:
        out.append(extra)
    if notes:
        out.append("Data notes")
        out += [f"  {n}" for n in notes]
    return "\n".join(out) + "\n"


# =================================================================== PDF
def _table(ax, rows, cols, widths=None, fs=7.5, scale=1.3, colour_col=None, vals=None):
    tb = ax.table(cellText=rows, colLabels=cols, loc="upper center", cellLoc="center", colWidths=widths)
    tb.auto_set_font_size(False)
    tb.set_fontsize(fs)
    tb.scale(1, scale)
    for (r, c), cell in tb.get_celld().items():
        cell.set_edgecolor("#d0d4da")
        if r == 0:
            cell.set_facecolor(HDR)
            cell.set_text_props(color="white", fontweight="bold")
        elif r % 2 == 0:
            cell.set_facecolor("#f4f6f8")
        if colour_col is not None and r > 0 and c == colour_col and vals is not None:
            v = vals[r - 1]
            cell.set_text_props(color="#1a7f37" if v > 0 else "#c62828")
    return tb


def _datefmt(ax):
    ax.xaxis.set_major_locator(mdates.MonthLocator(interval=3))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y-%m"))


def write_pdf(path: Path, name: str, trades: list[Trade], eq: pd.DataFrame, recon: pd.DataFrame | None, notes):
    m = metrics(trades)
    tr = trades_frame(trades)
    with PdfPages(path) as pdf:
        # ---- 1. metrics
        fig = plt.figure(figsize=A4)
        fig.suptitle(name, fontsize=14, fontweight="bold", y=0.97)
        ax = fig.add_axes([0.06, 0.08, 0.88, 0.84])
        ax.axis("off")
        cap = m["capital"]
        rows = [["Trades / wins", f"{m['trades']} / {m['wins']} ({m['win_pct']:.0f}%)"],
                ["Net P&L", fmt_rs(m["net"])], ["Gross / costs", f"{fmt_rs(m['gross'])} / {fmt_rs(m['costs'])}"],
                ["Profit factor", f"{m['pf']:.2f}"], ["Capital (peak deployed)", fmt_rs(cap)],
                ["Return on capital", f"{m['ret_pct']:.1f}%  ({m['ret_pct_yr']:.1f}% / yr)"],
                ["Max drawdown", f"{fmt_rs(m['mdd'])}  ({m['mdd_pct']:.1f}% of capital)"],
                ["Drawdown recovery", m["recovery"]],
                ["Return / MDD", f"{m['ret_mdd']:.2f} total, {m['ret_mdd_yr']:.2f} per year"],
                ["Max winning / losing streak", f"{m['max_win_streak']} / {m['max_loss_streak']}"],
                ["Worst losing run", fmt_rs(m["worst_losing_run"])],
                ["Without best 3 trades", f"{fmt_rs(m['net_ex_best3'])} ({m['trades_ex_best3']} trades)"],
                ["Avg / best / worst trade", f"{fmt_rs(m['avg'])} / {fmt_rs(m['best'])} / {fmt_rs(m['worst'])}"]]
        for pct in C.STRESS_SLIPPAGE:
            mm = metrics(trades, pct, cap)
            rows.append([f"Net @ {pct:.2%} slippage", f"{fmt_rs(mm['net'])}  (PF {mm['pf']:.2f}, ret/MDD {mm['ret_mdd']:.2f})"])
        for y, r in m["years"].items():
            rows.append([f"{y}", f"{r['trades']} trades  {fmt_rs(r['net'])}  ({r['ret_pct']:.1f}%)  MDD {fmt_rs(r['mdd'])}"])
        if any(t.index == "BANKNIFTY" for t in trades):
            mm = metrics([_LotTrade(t, C.BANKNIFTY_FLAT_LOT) for t in trades])
            rows.append([f"Net with BANKNIFTY flat {C.BANKNIFTY_FLAT_LOT} lot", fmt_rs(mm["net"])])
        _table(ax, rows, ["Metric", "Value"], [0.42, 0.58], fs=8.5, scale=1.45)
        foot = (f"Futures source: {C.FUT_SOURCE}; days after 2026-06-18 use an option-chain parity proxy (flagged). "
                f"Slippage {C.SLIPPAGE_PCT:.2%}/leg/side. Capital = net debit x lot + {C.SHORT_MARGIN_PCT:.0%} of ATM notional "
                f"per short lot; base = peak concurrent capital. Metrics on closed-trade equity by exit date.")
        fig.text(0.5, 0.03, foot, ha="center", fontsize=6.5, wrap=True, color="#333")
        pdf.savefig(fig)
        plt.close(fig)
        # ---- 2. equity + drawdown
        if len(eq):
            fig, (a1, a2) = plt.subplots(2, 1, figsize=A4L, sharex=True, gridspec_kw={"height_ratios": [2.4, 1]})
            for b in [c for c in eq.columns if c in COLORS]:
                a1.plot(eq.index, eq[b], lw=1, color=COLORS[b], label=b)
            a1.plot(eq.index, eq["pnl"], lw=2, color="black", label="total (daily MTM)")
            ce = m["equity"]
            a1.step(ce.index, ce.values, where="post", lw=1, ls="--", color="grey", label="closed-trade equity")
            a1.axhline(0, color="grey", lw=0.6)
            a1.set_title("Cumulative net P&L (₹)")
            a1.legend(loc="upper left", fontsize=7)
            a1.grid(alpha=0.3)
            a2.fill_between(eq.index, 0, eq["dd_rs"], color="#d62728", alpha=0.45)
            a2.set_title("Drawdown (₹, daily MTM)")
            a2.grid(alpha=0.3)
            _datefmt(a2)
            fig.tight_layout()
            pdf.savefig(fig)
            plt.close(fig)
        # ---- 3. monthly heatmap + yearly + distribution
        fig, axs = plt.subplots(2, 2, figsize=A4L)
        mon = tr.groupby(pd.to_datetime(tr["exit"]).dt.to_period("M"))["net"].sum()
        piv = pd.DataFrame({"y": mon.index.year, "m": mon.index.month, "v": mon.values}).pivot(index="y", columns="m", values="v").reindex(columns=range(1, 13))
        vals = piv.values.astype(float)
        fin = vals[np.isfinite(vals)]
        lo, hi = (min(fin.min(), -1), max(fin.max(), 1)) if fin.size else (-1, 1)
        a = axs[0, 0]
        a.imshow(vals, cmap="RdYlGn", norm=TwoSlopeNorm(0, lo, hi), aspect="auto")
        a.set_xticks(range(12), list("JFMAMJJASOND"))
        a.set_yticks(range(len(piv.index)), piv.index)
        for i in range(vals.shape[0]):
            for j in range(12):
                if np.isfinite(vals[i, j]):
                    a.text(j, i, f"{vals[i, j] / 1e3:.0f}k", ha="center", va="center", fontsize=6.5)
        a.set_title("Net P&L by exit month (₹)")
        a = axs[0, 1]
        ys = list(m["years"].items())
        a.bar([str(y) for y, _ in ys], [r["net"] for _, r in ys], color=["#2ca02c" if r["net"] > 0 else "#d62728" for _, r in ys])
        for k, (y, r) in enumerate(ys):
            a.text(k, r["net"], f"{fmt_rs(r['net'])}\n{r['trades']} tr", ha="center", va="bottom" if r["net"] >= 0 else "top", fontsize=7)
        a.axhline(0, color="k", lw=0.6)
        a.set_title("Net by year")
        a.margins(y=0.25)
        a = axs[1, 0]
        a.hist(tr["net"], bins=min(30, max(5, len(tr))), color="#1f77b4", alpha=0.8, edgecolor="white")
        a.axvline(0, color="k", lw=0.8)
        a.set_title("Trade net P&L distribution (₹)")
        a = axs[1, 1]
        s = tr.sort_values("net")
        pick = pd.concat([s.tail(6), s.head(6)]).drop_duplicates().sort_values("net")
        labels = [f"{r.index[:4]} {r.side} {pd.Timestamp(r.entry):%d-%b-%y}" for r in pick.itertuples()]
        a.barh(labels, pick["net"], color=["#2ca02c" if v > 0 else "#d62728" for v in pick["net"]])
        a.axvline(0, color="k", lw=0.6)
        a.set_title("Best / worst trades (₹)")
        fig.tight_layout()
        pdf.savefig(fig)
        plt.close(fig)
        # ---- 4. reconciliation
        if recon is not None and len(recon):
            cols = [c for c in ["id", "ref_entry", "our_entry", "status", "ref_gross_pts", "our_gross_pts", "d_gross_pts",
                                "ref_net", "our_net", "note"] if c in recon.columns]
            per = 26
            for st in range(0, len(recon), per):
                ch = recon.iloc[st:st + per]
                fig = plt.figure(figsize=A4L)
                ax = fig.add_axes([0.02, 0.04, 0.96, 0.88])
                ax.axis("off")
                rows = []
                for r in ch.itertuples():
                    rr = []
                    for c in cols:
                        v = getattr(r, c, "")
                        if isinstance(v, float) and not np.isfinite(v):
                            v = ""
                        elif isinstance(v, float):
                            v = f"{v:,.2f}" if "pts" in c else f"{v:,.0f}"
                        rr.append(str(v)[:70])
                    rows.append(rr)
                w = {"note": 0.36, "id": 0.04}
                _table(ax, rows, cols, [w.get(c, 0.075) for c in cols], fs=6.5, scale=1.35)
                stat = recon["status"].value_counts().to_dict()
                fig.suptitle(f"Reconciliation vs spec reference trades  {stat}", fontweight="bold", fontsize=10, y=0.97)
                pdf.savefig(fig)
                plt.close(fig)
        # ---- 5. trade log
        per = 30
        for st in range(0, len(tr), per):
            ch = tr.iloc[st:st + per]
            fig = plt.figure(figsize=A4L)
            ax = fig.add_axes([0.01, 0.03, 0.98, 0.9])
            ax.axis("off")
            rows = []
            for r in ch.itertuples():
                legs = "; ".join(e.split(" ", 2)[2] for e in r.events.split(" | ")[:1])
                rows.append([r.n, r.index, r.side, f"{pd.Timestamp(r.entry):%d-%b-%y %H:%M}", f"{pd.Timestamp(r.exit):%d-%b-%y}",
                             r.exit_reason[:22], legs[:95], f"{r.gross_pts:+.2f}", r.lot, fmt_rs(r.net), (r.flags or "")[:14]])
            _table(ax, rows, ["#", "Index", "Side", "Entry", "Exit", "Exit reason", "Entry legs", "Pts", "Lot", "Net", "Flags"],
                   [0.025, 0.06, 0.04, 0.08, 0.06, 0.1, 0.42, 0.055, 0.03, 0.06, 0.07], fs=6, scale=1.3,
                   colour_col=9, vals=list(ch["net"]))
            fig.suptitle(f"Trade log ({st // per + 1}/{(len(tr) - 1) // per + 1})", fontweight="bold", fontsize=10, y=0.975)
            pdf.savefig(fig)
            plt.close(fig)
        if notes:
            fig = plt.figure(figsize=A4)
            fig.text(0.05, 0.95, "Data notes", fontsize=12, fontweight="bold", va="top")
            fig.text(0.05, 0.92, "\n".join(n[:120] for n in notes[:80]), fontsize=6.5, va="top", family="monospace")
            pdf.savefig(fig)
            plt.close(fig)


def equity_png(path: Path, name: str, trades, eq):
    fig, ax = plt.subplots(figsize=(11, 5))
    if len(eq):
        for b in [c for c in eq.columns if c in COLORS]:
            ax.plot(eq.index, eq[b], lw=1, color=COLORS[b], label=b)
        ax.plot(eq.index, eq["pnl"], lw=2.2, color="black", label="total (MTM)")
    ce = metrics(trades)["equity"]
    ax.step(ce.index, ce.values, where="post", lw=1, ls="--", color="grey", label="closed-trade")
    ax.axhline(0, color="grey", lw=0.6)
    ax.set_title(f"{name} - cumulative net P&L (₹)")
    ax.legend(fontsize=7)
    ax.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(path, dpi=120)
    plt.close(fig)


# =================================================================== write one run
def write_run(out: Path, name: str, trades: list[Trade], notes: list[str], recon: pd.DataFrame | None = None,
              levels: dict | None = None, extra_csv: dict | None = None, extra_text: str = "") -> str:
    out.mkdir(parents=True, exist_ok=True)
    if not trades:
        (out / "summary.txt").write_text(f"{name}\n\nno trades\n")
        return "no trades"
    trades_frame(trades).to_csv(out / "trades.csv", index=False)
    fills_frame(trades).to_csv(out / "fills.csv", index=False)
    pd.DataFrame({"msg": notes}).to_csv(out / "data_notes.csv", index=False)
    for k, df in (levels or {}).items():
        df.to_csv(out / f"{k}.csv")
    for k, df in (extra_csv or {}).items():
        df.to_csv(out / f"{k}.csv", index=False)
    txt = summary_text(name, trades, notes, extra_text)
    if recon is not None:
        recon.to_csv(out / "reconciliation.csv", index=False)
        st = recon["status"].value_counts().to_dict()
        txt += "\nReconciliation vs spec reference trades: " + ", ".join(f"{k} {v}" for k, v in st.items()) + "\n"
        txt += recon[[c for c in ["id", "status", "ref_gross_pts", "our_gross_pts", "ref_net", "our_net", "note"]
                      if c in recon.columns]].to_string(index=False) + "\n"
    (out / "summary.txt").write_text(txt)
    eq = daily_equity(trades)
    eq.to_csv(out / "daily_equity.csv")
    equity_png(out / "equity.png", name, trades, eq)
    write_pdf(out / "backtest.pdf", name, trades, eq, recon, notes)
    return txt
