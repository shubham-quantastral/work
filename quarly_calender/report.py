"""HTML -> PDF report in the layout of quarly_calender.pdf (sections 1-5),
plus a comparison against the reference PDF's numbers.

Called by backtest.py; writes results/qcal_lock_report.html and .pdf
(PDF printed with headless Chrome).
"""
from __future__ import annotations

import html
import io
import shutil
import subprocess
from datetime import date

import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

import backtest as B
import config as C

# Numbers published in quarly_calender.pdf (other data store), for the comparison block.
REF = {
    "L0": dict(total=118084, is_=30849, oos=87235, win=0.75, pf=3.16, sharpe=1.30, mdd=-50452),
    "L1": dict(total=101048, is_=34620, oos=66428, win=0.70, pf=2.77, sharpe=1.08, mdd=-50452),
    "L2": dict(total=115756, is_=49329, oos=66428, win=0.70, pf=3.03, sharpe=1.22, mdd=-50452),
    "L3": dict(total=103677, is_=15904, oos=87773, win=0.80, pf=3.23, sharpe=1.25, mdd=-50452),
    "L4": dict(total=104003, is_=30849, oos=73153, win=0.70, pf=2.82, sharpe=1.16, mdd=-50452),
    "RULES_OFF": dict(total=-83182, is_=-27578, oos=-55604, win=0.55, pf=0.42, sharpe=-0.74, mdd=-89966),
    "HOLD_T1": dict(total=143051, is_=49329, oos=93722, win=0.75, pf=3.61, sharpe=1.44, mdd=-50452),
}
REF_L0_CYCLES = {"2025-02": 20975, "2025-03": 18823, "2025-04": 29198, "2025-05": -4080, "2025-06": 1233,
                 "2025-07": 2055, "2025-08": -16567, "2025-09": -20788, "2025-10": 13949, "2025-11": 587,
                 "2025-12": 11656, "2026-01": 10889, "2026-02": -4999, "2026-03": 21556, "2026-04": 11724,
                 "2026-05": -8296, "2026-06": 14568, "2026-07": 897, "2026-08": 581, "2026-09": 14124}

COLORS = {"L0": "#191919", "L1": "#257de0", "L2": "#f47230", "L3": "#00b894", "L4": "#d28e05",
          "RULES_OFF": "#ec4647", "HOLD_T1": "#6a4ce2"}


def rs(x, dec=0):
    if x is None or (isinstance(x, float) and not np.isfinite(x)):
        return "–"
    s = f"{abs(x):,.{dec}f}"
    return f"−₹{s}" if x < 0 else f"₹{s}"


def kfmt(x):
    return f"{'−' if x < 0 else ''}₹{abs(x) / 1000:.1f}k"


def f2(x):
    return "∞" if x == float("inf") else ("–" if not np.isfinite(x) else f"{x:.2f}".replace("-", "−"))


def mon(cycle):
    return pd.Period(cycle, "M").strftime("%b-%y")


def esc(s):
    return html.escape(str(s))


# ------------------------------------------------------------------ chart
def equity_svg(out) -> str:
    fig, ax = plt.subplots(figsize=(10, 4.6), dpi=100)
    for n, s in out["summ"].items():
        eq = s["eq"]
        x = pd.to_datetime(eq.index)
        diag = n in ("RULES_OFF", "HOLD_T1")
        ax.plot(x, eq.values, color=COLORS[n], lw=2.4 if n == "L0" else 1.6, ls="--" if diag else "-",
                label=f"{n}  {rs(eq.iloc[-1])}", zorder=5 if n == "L0" else 3)
    oos = pd.Timestamp(out["is_end"]) + pd.Timedelta(days=1)
    ax.axvline(oos, color="#999999", lw=1, ls=":")
    ax.text(oos, ax.get_ylim()[1], "  out-of-sample from here", va="top", fontsize=9, color="#666666")
    ax.axhline(0, color="#bbbbbb", lw=0.8)
    ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: rs(v)))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b-%y"))
    ax.xaxis.set_major_locator(mdates.MonthLocator(bymonth=[1, 4, 7, 10]))
    ax.grid(axis="y", color="#eeeeee")
    for sp in ("top", "right"):
        ax.spines[sp].set_visible(False)
    for sp in ("left", "bottom"):
        ax.spines[sp].set_color("#cccccc")
    ax.tick_params(colors="#666666", labelsize=9)
    ax.legend(loc="upper left", bbox_to_anchor=(1.0, 1.0), frameon=False, fontsize=9, labelcolor="#191919")
    fig.tight_layout()
    buf = io.StringIO()
    fig.savefig(buf, format="svg")
    plt.close(fig)
    svg = buf.getvalue()
    return svg[svg.index("<svg"):]


# ------------------------------------------------------------------ analysis text
def per_cycle(out):
    rows = {}
    for n, rs_ in out["base"].items():
        for r in rs_:
            if r.entry:
                rows.setdefault(r.cycle, {})[n] = r
    return rows


def mark_quality(r):
    bits = []
    if r.stale_exit:
        bits.append("exit mark stale")
    if r.stale_run > 2 or (r.stale_days > 2 and r.stale_run > 1):
        bits.append(f"{r.stale_days} stale days")
    return ", ".join(bits) or "-"


def observations(out, crit, pc):
    s = out["summ"]
    obs = []
    cycles = sorted(pc)
    l0 = {c: pc[c]["L0"].pnl for c in cycles}
    # 1. drawdown
    mdds = {n: s[n]["mdd"] for n in ["L0"] + C.JUDGED}
    same = max(mdds.values()) - min(mdds.values()) < 1
    p, t = s["L0"]["peak"], s["L0"]["trough"]
    dd_cycles = [c for c in cycles if p <= pc[c]["L0"].exit and pc[c]["L0"].entry <= t and l0[c] < 0]
    peaks = {c: max(pc[c]["HOLD_T1"].curve.values()) for c in dd_cycles}
    lowest_arm = min(C.CELLS["L1"]["arm"], C.CELLS["L3"]["bank"])
    never = [c for c in dd_cycles if peaks[c] < lowest_arm]
    txt = (f"<b>They {'never touched' if same else 'barely changed'} the drawdown.</b> The worst stretch runs "
           f"{p} to {t}: " + ", ".join(f"{mon(c)} {rs(l0[c])}" for c in dd_cycles) + ". ")
    if never:
        txt += (f"{', '.join(mon(c) for c in never)} never reached ₹{lowest_arm / 1000:.0f}k profit, so no lock "
                f"was armed. ")
    txt += ("MDD is " + rs(s['L0']['mdd']) + " in every cell. Locks protect profit you already have; they can't "
            "stop a month that loses from day one." if same else
            "MDD by cell: " + ", ".join(f"{n} {rs(v)}" for n, v in mdds.items()) + ".")
    obs.append(txt)
    # 2. where locks cost money / earned money
    lost, won = [], []
    for c in cycles:
        for n in C.JUDGED:
            d = pc[c][n].pnl - l0[c]
            if d < -1000:
                lost.append((c, n, d))
            elif d > 1000:
                won.append((c, n, d))
    if lost:
        by_c = {}
        for c, n, d in lost:
            by_c.setdefault(c, []).append(f"{n} {rs(pc[c][n].pnl)}")
        worst = sorted(by_c, key=lambda c: min(pc[c][n].pnl - l0[c] for n in C.JUDGED))[:4]
        obs.append("<b>They cost money in the good months.</b> " + " ".join(
            f"{mon(c)}: L0 {rs(l0[c])} vs " + ", ".join(by_c[c]) + "." for c in worst) +
            " The locks closed on an intra-cycle dip (or banked early) and the shorts then kept decaying "
            "without the position.")
    if won:
        by_c = {}
        for c, n, d in won:
            by_c.setdefault(c, []).append(f"{n} {rs(pc[c][n].pnl)}")
        txt = "<b>Where a lock did beat L0:</b> " + " ".join(
            f"{mon(c)}: L0 {rs(l0[c])} vs " + ", ".join(v) + "." for c, v in by_c.items())
        txt += (" Remove each cell's top-3 months against L0 and the gain is " +
                ", ".join(f"{r['name']} {rs(r['gain_ex3'])}" for r in crit) + ".")
        obs.append(txt)
    # 3. L3 trade-off
    obs.append(f"<b>Half-booking (L3)</b> wins {s['L3']['win']:.0%} of cycles vs L0's {s['L0']['win']:.0%}; total "
               f"{rs(s['L3']['total'])} vs {rs(s['L0']['total'])} (IS {rs(s['L3']['is_'])} vs {rs(s['L0']['is_'])}). "
               "Banking half at ₹11k trims the winners that would have run to ₹22k.")
    # 4. rules off
    ro = s["RULES_OFF"]
    obs.append(f"<b>Re-selling is the engine.</b> With the re-sell rules OFF the same calendar makes "
               f"{rs(ro['total'])}/lot, MDD {rs(ro['mdd'])} ({ro['recovery']}), vs L0 {rs(s['L0']['total'])}. "
               f"L0 made {s['L0']['resells']} re-sells over {s['L0']['n']} cycles.")
    # 5. hold
    h = s["HOLD_T1"]
    obs.append(f"<b>Diagnostic, not a recommendation:</b> holding to T−1 with no target made {rs(h['total'])} "
               f"(Sharpe {f2(h['sharpe'])}) vs L0 {rs(s['L0']['total'])}; ex-top-3 months it is "
               f"{rs(h['ex3'])} vs L0's {rs(s['L0']['ex3'])}. It was not a pre-set cell, so it cannot be adopted "
               f"from this test.")
    return obs


# ------------------------------------------------------------------ html
CSS = """
@page { size: A4; margin: 14mm 12mm; }
body { font-family: -apple-system, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; color:#191919; font-size:10.5px; line-height:1.45; }
h1 { font-size:20px; margin:0 0 4px; }
h2 { font-size:15px; margin:18px 0 6px; border-bottom:1px solid #ddd; padding-bottom:3px; page-break-after:avoid; }
h3 { font-size:12px; margin:12px 0 4px; page-break-after:avoid; }
.sub { color:#555; font-size:10px; margin-bottom:10px; }
.box { border-left:4px solid #191919; background:#f4f4f2; padding:8px 12px; margin:10px 0; }
.box.neg { border-color:#ec4647; } .box.pos { border-color:#008a17; }
table { border-collapse:collapse; width:100%; margin:6px 0 4px; font-size:9.3px; page-break-inside:auto; }
tr { page-break-inside:avoid; }
th { background:#2e3b4e; color:#fff; font-weight:600; padding:4px 5px; text-align:right; }
th:first-child, td:first-child { text-align:left; }
td { padding:3px 5px; border-bottom:1px solid #e6e6e6; text-align:right; white-space:nowrap; }
td.wrap { white-space:normal; }
tr.ref td { font-weight:600; background:#fafaf7; }
tr.diag td { color:#555; font-style:italic; }
.note { color:#666; font-size:9px; }
.yes { color:#008a17; font-weight:600; } .no { color:#c8102e; font-weight:600; }
ol li, ul li { margin-bottom:3px; }
svg { width:100%; height:auto; }
.foot { color:#666; font-size:9px; margin-top:14px; border-top:1px solid #ddd; padding-top:6px; }
"""


def table(head, rows, classes=None):
    h = "<table><tr>" + "".join(f"<th>{c}</th>" for c in head) + "</tr>"
    for i, r in enumerate(rows):
        cl = f' class="{classes[i]}"' if classes and classes[i] else ""
        h += f"<tr{cl}>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>"
    return h + "</table>"


def yn(b):
    return '<span class="yes">yes</span>' if b else '<span class="no">no</span>'


def build_html(out) -> str:
    s, lad = out["summ"], out["ladder"]
    crit = B.criteria(out)
    pc = per_cycle(out)
    cycles = sorted(pc)
    n_cyc = len(cycles)
    passed = [r for r in crit if r["passed"]]
    best = max(C.JUDGED, key=lambda n: s[n]["total"])
    l0 = s["L0"]
    stale = [c for c in cycles if mark_quality(pc[c]["L0"]) != "-"]
    clean = [pc[c]["L0"].pnl for c in cycles if c not in stale]
    first, last = mon(cycles[0]), mon(cycles[-1])
    today = date.today().isoformat()

    if passed:
        bottom = (f"<b>Bottom line:</b> {', '.join(r['name'] for r in passed)} passed every pre-set test against "
                  f"the ₹22k-per-lot target (L0). Treat as paper-trade candidate(s) only; {n_cyc} cycles.")
        cls = "pos"
    else:
        mdd_same = max(s[n]["mdd"] for n in C.JUDGED + ["L0"]) - min(s[n]["mdd"] for n in C.JUDGED + ["L0"]) < 1
        bottom = (f"<b>Bottom line:</b> none of the four profit locks beat the plain ₹22k-per-lot target. "
                  + ("The drawdown stayed exactly the same (" + rs(l0['mdd']) + " per lot in every cell). "
                     if mdd_same else "")
                  + f"Keep the base strategy (L0) as the paper-trade candidate: {rs(l0['total'])} per lot over "
                  f"{n_cyc} cycles. It has not been validated: {n_cyc} cycles, and this is variant "
                  f"#{C.TRIALS_K} on the same months.")
        cls = "neg"

    H = [f"<!DOCTYPE html><html><head><meta charset='utf-8'><title>Quarterly Calendar with Profit Locks - backtest"
         f"</title><style>{CSS}</style></head><body>"]
    H.append("<h1>Monthly-short / quarter-out-long NIFTY calendar: do profit locks help?</h1>")
    H.append(f"<div class='sub'>Re-run of pre-registered test PR-2026-12-18-qcal-lock on {today}. NIFTY option chains "
             f"from <code>s3://{C.S3_BUCKET}/{C.S3_CHAIN_PREFIX}</code> (upstox 1-min bars, last bar at or before "
             f"{C.SNAP_TIME}), {n_cyc} monthly cycles from {first} to {last}. All rupee figures are per lot. The test "
             f"ran {C.LOTS_PER_SET} lots per set; capital is ₹{C.CAPITAL_PER_LOT / 1e5:.1f} L per lot. Decision "
             f"support only. Nothing here places orders.</div>")
    H.append(f"<div class='box {cls}'>{bottom}</div>")

    # 1 strategy
    H.append("<h2>1. The strategy in plain steps</h2><ol>")
    H.append(f"<li><b>When to enter:</b> at {C.SNAP_TIME} on the first trading day on or after the first Monday of the "
             f"month. If any of the four options has no fresh price that day, try the next day (up to "
             f"{C.ENTRY_RETRY_DAYS} days).</li>")
    H.append("<li><b>Long legs (quarterly):</b> BUY 1 call and 1 put at the at-the-money strike of the monthly expiry "
             "three months out (current month, next month, then this one). ATM = strike nearest that expiry's own "
             "put-call-parity forward.</li>")
    H.append(f"<li><b>Short legs (monthly):</b> SELL 1 call and 1 put on the current-month expiry, each about "
             f"{C.SHORT_DELTA:.2f} delta, so both start in the money.</li>")
    H.append(f"<li><b>Re-sell rules</b> (once a day at {C.SNAP_TIME}, each short leg on its own): if |delta| &lt; "
             f"{C.RESELL_LOW:.2f} or &gt; {C.RESELL_HIGH:.2f}, buy it back and sell a fresh {C.RESELL_DELTA:.2f}-delta "
             "option of the same type and expiry. No limit on re-sells. Long legs are never adjusted.</li>")
    H.append("<li><b>Exit:</b> close everything at 15:20 one trading day before the current-month expiry (T−1), "
             "or earlier if the profit rule fires.</li>")
    H.append("<li><b>Profit rules tested</b> (profit = per lot, net of costs, if closed at that day's 15:20 marks):"
             "<ul>" + "".join(f"<li>{esc(C.CELLS[n]['label'])}</li>" for n in C.CELLS) + "</ul></li>")
    H.append(f"<li><b>Costs:</b> slippage {C.SLIPPAGE_PCT:.2%} of premium per leg per side (min ₹{C.SLIPPAGE_MIN:.2f}) "
             "on every fill and re-sell. Ladder: " + " / ".join(f"{x:.2%}" for x in C.COST_LADDER) +
             " (0.50% = 2× stress). The last column also subtracts statutory charges: brokerage ₹20/order, STT "
             "0.1% on sell premium, exchange fees, SEBI fee, stamp duty and GST.</li></ol>")

    # 2 results
    H.append(f"<h2>2. Results (per lot, {C.SLIPPAGE_PCT:.2%} slippage unless stated)</h2>")
    rp = out["repro"]
    gaps = "; ".join(f"{mon(c)} ({esc(r)})" for c, r in out["gaps"]) or "none in this window"
    H.append(f"<p><b>Reproduction check:</b> L0 at {C.LOTS_PER_SET} lots per set gives {rs(rp['two_lot'])} per lot; "
             f"the 1-lot run gives {rs(rp['one_lot'])} (slippage scales with lot count, so the two "
             f"should match). {l0['resells']} re-sells, Sharpe {f2(l0['sharpe'])}, MDD {rs(l0['mdd'])}. Gaps: {gaps}. "
             "Outside this window, Dec-24 has no monthly file at source (2024-12-26 is partial), which removes the "
             "Oct-24 and Dec-24 cycles; Oct-26 onwards needs Dec-26+ monthly files not yet on S3.</p>")
    head = ["Cell", "Total", f"IS (entries to {pd.Timestamp(C.IS_END):%b-%y})", "OOS", "Cycles / win", "PF",
            "PF ex-top-3", f"Sharpe (₹{C.CAPITAL_PER_LOT / 1e5:.1f} L)"] + \
           [f"Cost {x:.2%}".replace(".00%", "%") for x in C.COST_LADDER] + ["Net of statutory too"]
    rows, cls = [], []
    for n in C.CELLS:
        x = s[n]
        rows.append([f"<b>{n}</b>", rs(x["total"]), rs(x["is_"]), rs(x["oos"]), f"{x['n']} / {x['win']:.0%}",
                     f2(x["pf"]), f2(x["pf_ex3"]), f2(x["sharpe"])] +
                    [rs(lad[n][f"{v:g}"]) for v in C.COST_LADDER] + [rs(lad[n]["statutory"])])
        cls.append("ref" if n == "L0" else ("diag" if n in ("RULES_OFF", "HOLD_T1") else ""))
    H.append(table(head, rows, cls))
    H.append("<p class='note'>" + "; ".join(f"{n}: {esc(C.CELLS[n]['label'])}" for n in C.CELLS) + ".</p>")
    H.append("<p class='note'>Profit-lock cells are path-dependent: different costs move the running profit, which "
             "changes the day a lock fires, so the cost ladder is not always smooth. L3 is modelled as two separate "
             "1-lot runs, so its re-sell count and brokerage are double-counted where one order would do.</p>")

    H.append("<h3 style='page-break-before:always'>Risk block (per lot)</h3>")
    head = ["Cell", "Max drawdown", "Peak → trough", "Recovery", "Return/MDD (total / annual)", "Max win streak",
            "Max loss streak", "Worst losing run", "Worst month", "Total ex-top-3", f"Deflated Sharpe (k={C.TRIALS_K})"]
    rows = [[f"<b>{n}</b>", rs(x["mdd"]), f"{x['peak']} → {x['trough']}", f"<span style='white-space:normal'>{esc(x['recovery'])}</span>",
             f"{f2(x['ret_mdd'])} / {f2(x['ret_mdd_ann'])}", x["win_streak"], x["loss_streak"], rs(x["worst_run"]),
             rs(x["worst"]), rs(x["ex3"]), f2(x["dsr_dsr"])] for n, x in s.items()]
    H.append(table(head, rows))

    H.append("<h3>Pre-set pass criteria (each lock vs L0)</h3>")
    keys = list(crit[0]["crit"])
    head = ["Lock"] + keys + ["Gain vs L0", "Gain vs L0 ex its top-3 months", "Verdict"]
    rows = [[f"<b>{r['name']}</b>"] + [yn(r["crit"][k]) for k in keys] +
            [rs(r["gain"]), rs(r["gain_ex3"]), yn(True).replace("yes", "passes") if r["passed"]
             else yn(False).replace("no", "fails")] for r in crit]
    H.append(table(head, rows))

    H.append(f"<h3>Per-cycle P&amp;L per lot: L0 and the best lock ({best})</h3>")
    head = ["Monthly", "Entry", "Exit (L0)", "Half", "L0", best, f"{best} − L0", "Hold to T−1", "Rules OFF",
            "Re-sells (L0)", "3rd-monthly mark quality"]
    rows = []
    for c in cycles:
        r = pc[c]
        rows.append([mon(c), r["L0"].entry, f"{r['L0'].exit} ({r['L0'].reason})",
                     "IS" if r["L0"].entry <= out["is_end"] else "OOS", rs(r["L0"].pnl), rs(r[best].pnl),
                     rs(r[best].pnl - r["L0"].pnl), rs(r["HOLD_T1"].pnl), rs(r["RULES_OFF"].pnl), r["L0"].resells,
                     mark_quality(r["L0"])])
    H.append(table(head, rows))

    # 3 chart
    H.append("<h2 style='page-break-before:always'>3. Equity curves (per lot, cumulative ₹, daily marks)</h2>")
    H.append(equity_svg(out))
    H.append("<p class='note'>Solid lines are the judged cells (black = L0). Dashed lines are the two diagnostics. "
             "All seven curves share one axis. Curves are marked to market daily inside each cycle, net of exit "
             "costs.</p>")

    # 4 observations
    H.append("<h2>4. What the locks did, and didn't do</h2><ul>")
    H += [f"<li>{o}</li>" for o in observations(out, crit, pc)]
    H.append("</ul>")

    # 5 verdict
    H.append("<h2>5. Honest verdict</h2>")
    gains = ", ".join(f"{r['name']} {rs(r['gain'])}" for r in crit)
    if passed:
        H.append(f"<div class='box pos'><b>{', '.join(r['name'] for r in passed)} passed every pre-set test.</b> "
                 f"Gains vs L0: {gains}.</div>")
    else:
        fails = {r["name"]: [k for k, v in r["crit"].items() if not v] for r in crit}
        H.append("<div class='box neg'><b>Profit locks add nothing to this calendar (honest negative).</b> All four "
                 "locks fail the pre-set bar: " + "; ".join(f"{n} fails {', '.join(v)}" for n, v in fails.items()) +
                 f". Gains vs L0: {gains}.</div>")
    lad0 = lad["L0"]
    H.append(f"<p><b>What to keep:</b> L0, the base with its ₹22k/lot target. Per lot: {rs(l0['total'])} over "
             f"{l0['n']} cycles (IS {rs(l0['is_'])}, OOS {rs(l0['oos'])}), win {l0['win']:.0%}, PF {f2(l0['pf'])} "
             f"(ex-top-3 {f2(l0['pf_ex3'])}), Sharpe {f2(l0['sharpe'])}, {rs(lad0['0.005'])} at 2× cost and "
             f"{rs(lad0['statutory'])} after statutory charges. <b>Status: paper-trade only.</b></p>")
    H.append("<p><b>Why not more than paper:</b></p><ul>")
    H.append(f"<li>This is variant #{C.TRIALS_K} on the same ~{n_cyc} months. Deflated Sharpe (per-cycle returns, "
             f"k={C.TRIALS_K}) is {f2(l0['dsr_dsr'])}; a pass needs ≈0.95. The cycle Sharpe needed to beat "
             f"{C.TRIALS_K} tries by luck is ≈{f2(l0['dsr_sr0'])} (annualised), against an observed "
             f"{f2(l0['dsr_sr'])}.</li>")
    H.append(f"<li>In-sample (Feb-25 to Sep-25) L0 made {rs(l0['is_'])}; almost all of the result is out-of-sample "
             f"({rs(l0['oos'])}). The sample is small.</li>")
    H.append(f"<li>Ex-top-3 months, L0 makes {rs(l0['ex3'])}.</li>")
    H.append(f"<li>Stale marks: the 3rd-monthly long legs are thinly traded. {len(stale)} of {n_cyc} cycles "
             f"({', '.join(mon(c) for c in stale) or 'none'}) had a stale exit mark or went more than 2 days without "
             f"a traded bar on a long leg; their P&amp;L uses the last known price. Dropping them leaves L0 at "
             f"{rs(sum(clean))} over {len(clean)} cycles (PF {f2(B.pf(np.array(clean)))}). Real fills on the far leg "
             "are the biggest execution risk.</li>")
    H.append("<li>Tail: a sharp gap through both short strikes in the last week before expiry is the loss this "
             "structure is built to take. End-of-day checks cannot react intraday.</li></ul>")

    # comparison with the reference PDF
    H.append("<h2>6. Comparison with the reference PDF</h2>")
    H.append("<p>The reference PDF used a different local data store with end-of-day 15:20 prices; this run uses the "
             "upstox 1-min chain from S3. Same rules, same cycles; differences come from the price data (fills, "
             "which strike is nearest 0.70 / 0.50 delta, and stale far-month quotes).</p>")
    head = ["Cell", "Total (this run)", "Total (PDF)", "IS (this / PDF)", "OOS (this / PDF)", "Win (this / PDF)",
            "PF (this / PDF)", "Sharpe (this / PDF)", "MDD (this / PDF)"]
    rows = []
    for n in C.CELLS:
        x, r = s[n], REF[n]
        rows.append([f"<b>{n}</b>", rs(x["total"]), rs(r["total"]), f"{rs(x['is_'])} / {rs(r['is_'])}",
                     f"{rs(x['oos'])} / {rs(r['oos'])}", f"{x['win']:.0%} / {r['win']:.0%}",
                     f"{f2(x['pf'])} / {f2(r['pf'])}", f"{f2(x['sharpe'])} / {f2(r['sharpe'])}",
                     f"{rs(x['mdd'])} / {rs(r['mdd'])}"])
    H.append(table(head, rows))
    rows = [[mon(c), rs(pc[c]["L0"].pnl), rs(REF_L0_CYCLES.get(c)) if c in REF_L0_CYCLES else "–",
             rs(pc[c]["L0"].pnl - REF_L0_CYCLES[c]) if c in REF_L0_CYCLES else "–", pc[c]["L0"].entry,
             f"<span style='white-space:normal'>" + "; ".join(f"{a[0]} {b} {k:g} @{p:.1f}" for a, b, k, e, p in
                                                             pc[c]["L0"].legs) + "</span>"] for c in cycles]
    H.append("<h3>L0 per cycle: this run vs PDF, with entry legs (L = long 3rd-monthly, S = short current-month)</h3>")
    H.append(table(["Monthly", "L0 (this run)", "L0 (PDF)", "Difference", "Entry", "Entry legs"], rows))
    agree = sum(np.sign(pc[c]["L0"].pnl) == np.sign(REF_L0_CYCLES[c]) for c in cycles if c in REF_L0_CYCLES)
    H.append(f"<p class='note'>Sign of L0 cycle P&amp;L agrees with the PDF in {agree} of "
             f"{sum(c in REF_L0_CYCLES for c in cycles)} cycles.</p>")

    H.append(f"<div class='foot'>Code: quarly_calender/backtest.py (engine), data.py (S3 sync + 15:20 snapshots), "
             f"report.py (this report). Data: results/qcal_lock_cycles.csv, qcal_lock_equity.csv, qcal_lock.json. "
             f"End-of-day engine: rules and targets are checked only at {C.SNAP_TIME}, not intraday. Delta = Black-76 "
             f"at each option's own implied vol (r = {C.RISK_FREE:.1%}), forward from put-call parity of that expiry. "
             f"Lot size is a constant {C.LOT_SIZE}. Generated {today}.</div>")
    H.append("</body></html>")
    return "\n".join(H)


def write(out):
    C.RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    h = C.RESULTS_DIR / "qcal_lock_report.html"
    p = C.RESULTS_DIR / "qcal_lock_report.pdf"
    h.write_text(build_html(out), encoding="utf-8")
    chrome = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
    if not chrome:
        print(f"no Chrome found; HTML written to {h}")
        return
    subprocess.run([chrome, "--headless", "--no-sandbox", "--disable-gpu", "--no-pdf-header-footer",
                    f"--print-to-pdf={p}", h.as_uri()], check=True, capture_output=True)
    print(f"report -> {p}")
