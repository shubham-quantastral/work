"""Quarterly calendar (monthly ITM shorts / quarter-out ATM longs) with profit locks.

Implements quarly_calender.pdf (pre-registered test PR-2026-12-18-qcal-lock) on the
upstox NIFTY chain from S3. End-of-day engine: everything is checked at 15:20.

  python backtest.py --sync        # download monthly-expiry chains from S3 + build cache
  python backtest.py               # run all cells, cost ladder, write results/ + PDF
"""
from __future__ import annotations

import argparse
import json
import math
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

import numpy as np
import pandas as pd
from scipy.optimize import brentq
from scipy.stats import norm

import config as C
import data as D


# =============================================================== chain access
class Chain:
    def __init__(self, snaps: pd.DataFrame):
        self.tab = {}
        for (exp, d), g in snaps.groupby(["expiry", "date"]):
            self.tab[(exp, d)] = g.set_index(["type", "strike"])[["close", "fresh"]]
        self.exps = sorted(snaps["expiry"].unique())
        self.days = {e: sorted(snaps.loc[snaps["expiry"] == e, "date"].unique()) for e in self.exps}

    def q(self, exp, d):
        return self.tab.get((exp, d))

    def quote(self, exp, d, typ, k):
        """(price, fresh) at 15:20 on d, or None when the strike has no bar that day."""
        t = self.q(exp, d)
        if t is None:
            return None
        try:
            r = t.loc[(typ, float(k))]
        except KeyError:
            return None
        px = float(r["close"])
        return (px, bool(r["fresh"])) if np.isfinite(px) else None

    def forward(self, exp, d, fresh_only=True):
        t = self.q(exp, d)
        if t is None:
            return None
        if fresh_only:
            t = t[t["fresh"]]
        if not {"CE", "PE"} <= set(t.index.get_level_values(0)):
            return None
        ce, pe = t.xs("CE")["close"], t.xs("PE")["close"]
        ks = ce.index.intersection(pe.index)
        if len(ks) == 0:
            if fresh_only:
                return self.forward(exp, d, False)
            return None
        diff = ce[ks] - pe[ks]
        k = diff.abs().idxmin()
        return float(k + diff[k] * math.exp(C.RISK_FREE * yte(d, exp)))


def yte(d, exp) -> float:
    h, m = map(int, C.SNAP_TIME.split(":"))
    sec = (datetime.combine(exp, time(15, 30)) - datetime.combine(d, time(h, m))).total_seconds()
    return max(sec, 600) / (365 * 86400)


def b76(F, K, T, sig, call):
    v = sig * math.sqrt(T)
    d1 = (math.log(F / K) + v * v / 2) / v
    df = math.exp(-C.RISK_FREE * T)
    return df * (F * norm.cdf(d1) - K * norm.cdf(d1 - v)) if call else df * (K * norm.cdf(v - d1) - F * norm.cdf(-d1))


def delta(F, K, T, px, call):
    """Black-76 delta at the option's own implied vol (None if no IV solves)."""
    try:
        f = lambda s: b76(F, K, T, s, call) - px
        if f(1e-3) > 0 or f(4.0) < 0:
            return None
        sig = brentq(f, 1e-3, 4.0, xtol=1e-6)
    except (ValueError, ZeroDivisionError, OverflowError):
        return None
    d1 = (math.log(F / K) + sig * sig * T / 2) / (sig * math.sqrt(T))
    return float(norm.cdf(d1) if call else norm.cdf(d1) - 1)


_PICK = {}


def pick_by_delta(ch: Chain, exp, d, typ, target, F):
    key = (exp, d, typ, target, round(F, 4))
    if key not in _PICK:
        _PICK[key] = _pick_by_delta(ch, exp, d, typ, target, F)
    return _PICK[key]


def _pick_by_delta(ch: Chain, exp, d, typ, target, F):
    t = ch.q(exp, d)
    if t is None or typ not in t.index.get_level_values(0):
        return None
    T = yte(d, exp)
    best = None
    for k, r in t.xs(typ).iterrows():
        px = r["close"]
        if not r["fresh"] or not np.isfinite(px) or px <= 0.5:
            continue
        if abs(k / F - 1) > 0.12:
            continue
        dl = delta(F, k, T, px, typ == "CE")
        if dl is None:
            continue
        err = abs(abs(dl) - target)
        if best is None or err < best[0]:
            best = (err, float(k), float(px), dl)
    return None if best is None else best[1:]


def atm_strike(ch: Chain, exp, d, F):
    t = ch.q(exp, d)
    if t is None:
        return None
    ks = sorted(set(t.xs("CE").index) & set(t.xs("PE").index)) if {"CE", "PE"} <= set(t.index.get_level_values(0)) else []
    return min(ks, key=lambda k: abs(k - F)) if ks else None


# =============================================================== costs
@dataclass
class Costs:
    slip: float = C.SLIPPAGE_PCT
    statutory: bool = False

    def leg(self, px, side, lots):
        units = px * C.LOT_SIZE * lots
        c = 0.0
        if self.slip > 0:
            c += max(self.slip * px, C.SLIPPAGE_MIN) * C.LOT_SIZE * lots
        if self.statutory:
            exch, sebi = C.EXCH_TXN * units, C.SEBI_FEE * units
            c += C.BROKERAGE_PER_ORDER + exch + sebi + C.GST * (C.BROKERAGE_PER_ORDER + exch + sebi)
            c += C.STT_SELL * units if side == "SELL" else C.STAMP_BUY * units
        return c


# =============================================================== cycles
@dataclass
class Cycle:
    month: str          # e.g. "2025-02"
    short_exp: date
    long_exp: date
    days: list          # trading days from first possible entry day to T-1
    entry_candidates: list


def monthly_by_month(ch: Chain) -> dict:
    return {(e.year, e.month): e for e in ch.exps}


def build_cycles(ch: Chain, start: str, end: str):
    """Returns (cycles, gaps). gaps: [(month, reason)]."""
    mby = monthly_by_month(ch)
    cycles, gaps = [], []
    m = pd.Period(start, "M")
    while m <= pd.Period(end, "M"):
        tag = str(m)
        se = mby.get((m.year, m.month))
        lm = m + C.LONG_MONTHS_OUT
        le = mby.get((lm.year, lm.month))
        if se is None or le is None:
            miss = [x for x, e in ((f"{m.strftime('%b-%y')} short", se), (f"{lm.strftime('%b-%y')} long", le)) if e is None]
            gaps.append((tag, "no monthly chain for " + " and ".join(miss)))
            m += 1
            continue
        first = date(m.year, m.month, 1)
        first_mon = first + timedelta(days=(0 - first.weekday()) % 7)
        days = [d for d in ch.days[se] if d >= first_mon]
        exit_i = len(days) - 1 - C.EXIT_DAYS_BEFORE
        if exit_i < 1:
            gaps.append((tag, "short expiry too close"))
            m += 1
            continue
        days = days[: exit_i + 1]
        cycles.append(Cycle(tag, se, le, days, days[: C.ENTRY_RETRY_DAYS]))
        m += 1
    return cycles, gaps


@dataclass
class Leg:
    exp: date
    typ: str
    k: float
    side: str           # BUY (long) / SELL (short)
    entry_px: float
    last_px: float
    role: str           # LONG / SHORT


@dataclass
class Result:
    cycle: str
    entry: date | None
    exit: date | None = None
    reason: str = ""
    pnl: float = 0.0                # per lot, net of costs
    resells: int = 0
    curve: dict = field(default_factory=dict)  # date -> running per-lot pnl
    stale_exit: bool = False
    stale_days: int = 0
    stale_run: int = 0
    skipped: str = ""
    legs: list = field(default_factory=list)


def _close_value(legs, costs, lots):
    """Signed liquidation value of open legs net of exit costs (₹, all lots)."""
    v = 0.0
    for L in legs:
        sgn = 1 if L.side == "BUY" else -1
        v += sgn * L.last_px * C.LOT_SIZE * lots
        v -= costs.leg(L.last_px, "SELL" if L.side == "BUY" else "BUY", lots)
    return v


def open_cycle(ch: Chain, cy: Cycle):
    """Entry day + 4 legs, or (None, reason)."""
    for d in cy.entry_candidates:
        Fl, Fs = ch.forward(cy.long_exp, d), ch.forward(cy.short_exp, d)
        if Fl is None or Fs is None:
            continue
        ka = atm_strike(ch, cy.long_exp, d, Fl)
        if ka is None:
            continue
        lc, lp = ch.quote(cy.long_exp, d, "CE", ka), ch.quote(cy.long_exp, d, "PE", ka)
        sc = pick_by_delta(ch, cy.short_exp, d, "CE", C.SHORT_DELTA, Fs)
        sp = pick_by_delta(ch, cy.short_exp, d, "PE", C.SHORT_DELTA, Fs)
        if not (lc and lp and sc and sp) or lc[0] <= 0 or lp[0] <= 0:
            continue
        legs = [Leg(cy.long_exp, "CE", ka, "BUY", lc[0], lc[0], "LONG"),
                Leg(cy.long_exp, "PE", ka, "BUY", lp[0], lp[0], "LONG"),
                Leg(cy.short_exp, "CE", sc[0], "SELL", sc[1], sc[1], "SHORT"),
                Leg(cy.short_exp, "PE", sp[0], "SELL", sp[1], sp[1], "SHORT")]
        return d, legs
    return None, "no price for all four legs in the first %d days" % C.ENTRY_RETRY_DAYS


_OPEN_CACHE = {}


def simulate(ch: Chain, cy: Cycle, rule: dict, lots: int, costs: Costs) -> Result:
    key = (cy.month,)
    if key not in _OPEN_CACHE:
        _OPEN_CACHE[key] = open_cycle(ch, cy)
    d0, legs0 = _OPEN_CACHE[key]
    if d0 is None:
        return Result(cy.month, None, skipped=legs0)
    resell = rule.get("resell", True)
    legs = [Leg(**vars(L)) for L in legs0]
    cash = 0.0
    for L in legs:
        cash += (-1 if L.side == "BUY" else 1) * L.entry_px * C.LOT_SIZE * lots
        cash -= costs.leg(L.entry_px, L.side, lots)
    res = Result(cy.month, d0, legs=[(L.role, L.typ, L.k, L.exp, L.entry_px) for L in legs])
    days = [d for d in cy.days if d >= d0]
    peak, armed, touched = -1e18, False, False
    stale_run = 0
    for i, d in enumerate(days):
        long_fresh = True
        for L in legs:
            q = ch.quote(L.exp, d, L.typ, L.k)
            if q is not None:
                L.last_px = q[0]
            if L.role == "LONG" and (q is None or not q[1]):
                long_fresh = False
        if i > 0:
            if not long_fresh:
                res.stale_days += 1
                stale_run += 1
                res.stale_run = max(res.stale_run, stale_run)
            else:
                stale_run = 0
        pnl = (cash + _close_value(legs, costs, lots)) / lots
        res.curve[d] = pnl
        if i == 0:
            continue
        peak = max(peak, pnl)
        close, why = False, ""
        kind = rule["kind"]
        if kind == "target" and pnl >= rule["target"]:
            close, why = True, "target"
        elif kind == "ratchet":
            armed = armed or peak >= rule["arm"]
            if armed and pnl <= rule["floor"] * peak:
                close, why = True, "floor"
        elif kind == "bestop":
            touched = touched or pnl >= rule["touch"]
            if pnl >= rule["target"]:
                close, why = True, "target"
            elif touched and pnl <= rule["stop"]:
                close, why = True, "stop"
        if close or i == len(days) - 1:
            res.exit, res.reason, res.pnl = d, why or "T-1", pnl
            res.stale_exit = not long_fresh
            return res
        if not resell:
            continue
        Fs = ch.forward(cy.short_exp, d)
        if Fs is None:
            continue
        T = yte(d, cy.short_exp)
        for j, L in enumerate(legs):
            if L.role != "SHORT":
                continue
            dl = delta(Fs, L.k, T, L.last_px, L.typ == "CE")
            if dl is None:
                # IV not solvable: deep ITM at intrinsic -> treat as |delta| 1, far OTM at floor -> 0
                intrinsic = max(Fs - L.k, 0) if L.typ == "CE" else max(L.k - Fs, 0)
                dl = 1.0 if intrinsic > 0 and L.last_px <= intrinsic * 1.01 else 0.0
            if C.RESELL_LOW <= abs(dl) <= C.RESELL_HIGH:
                continue
            new = pick_by_delta(ch, cy.short_exp, d, L.typ, C.RESELL_DELTA, Fs)
            if new is None or new[0] == L.k:
                continue
            cash -= L.last_px * C.LOT_SIZE * lots + costs.leg(L.last_px, "BUY", lots)
            cash += new[1] * C.LOT_SIZE * lots - costs.leg(new[1], "SELL", lots)
            legs[j] = Leg(cy.short_exp, L.typ, new[0], "SELL", new[1], new[1], "SHORT")
            res.resells += 1
    raise RuntimeError("unreachable")


def run_cell(ch, cycles, name, slip=C.SLIPPAGE_PCT, statutory=False, lots=C.LOTS_PER_SET):
    rule = C.CELLS[name]
    costs = Costs(slip, statutory)
    if rule["kind"] == "halfbook":
        a = dict(kind="target", target=rule["bank"])
        b = dict(kind="bestop", target=rule["target"], touch=rule["bank"], stop=rule["stop"])
        out = []
        for cy in cycles:
            ra, rb = simulate(ch, cy, a, 1, costs), simulate(ch, cy, b, 1, costs)
            if ra.entry is None:
                out.append(ra)
                continue
            r = Result(cy.month, ra.entry, max(ra.exit, rb.exit), f"{ra.reason}/{rb.reason}", (ra.pnl + rb.pnl) / 2,
                       ra.resells + rb.resells, stale_exit=ra.stale_exit or rb.stale_exit,
                       stale_days=max(ra.stale_days, rb.stale_days), stale_run=max(ra.stale_run, rb.stale_run),
                       legs=ra.legs)
            allds = sorted(set(ra.curve) | set(rb.curve))
            la = lb = 0.0
            for d in allds:
                la, lb = ra.curve.get(d, la), rb.curve.get(d, lb)
                r.curve[d] = (la + lb) / 2
            out.append(r)
        return out
    rule = dict(rule)
    if rule["kind"] == "hold":
        rule["kind"] = "none"
    return [simulate(ch, cy, rule, lots, costs) for cy in cycles]


# =============================================================== metrics
def equity_curve(results, all_days) -> pd.Series:
    """Daily cumulative per-lot P&L (realised cycles + open cycle MTM)."""
    real, eq = 0.0, {}
    done = [r for r in results if r.entry is not None]
    j = 0
    open_r = None
    for d in all_days:
        while j < len(done) and done[j].entry <= d and open_r is None:
            open_r = done[j]
            j += 1
        cur = 0.0
        if open_r is not None:
            cur = open_r.curve.get(d, 0.0)
            if d >= open_r.exit:
                real += open_r.pnl
                cur = 0.0
                open_r = None
        eq[d] = real + cur
    return pd.Series(eq)


def drawdown_info(eq: pd.Series) -> dict:
    peak = eq.cummax()
    dd = eq - peak
    t = dd.idxmin()
    p = eq.loc[:t].idxmax()
    after = eq.loc[t:]
    rec = after[after >= eq[p]]
    if len(rec):
        rd = rec.index[0]
        td = len(eq.loc[t:rd]) - 1
        rec_s = f"{td} td ({(rd - t).days} cal) to {rd}"
    else:
        rec_s = f"not recovered ({len(after) - 1} td underwater)"
    return dict(mdd=float(dd.min()), peak=p, trough=t, recovery=rec_s)


def streaks(x):
    best_w = best_l = cw = cl = 0
    worst_run = run = 0.0
    for v in x:
        if v > 0:
            cw, cl, run = cw + 1, 0, 0.0
        else:
            cl, cw = cl + 1, 0
            run += v
            worst_run = min(worst_run, run)
        best_w, best_l = max(best_w, cw), max(best_l, cl)
    return best_w, best_l, worst_run


def pf(x):
    w, l = x[x > 0].sum(), -x[x < 0].sum()
    return float("inf") if l == 0 else w / l


def deflated_sharpe(x: np.ndarray, k: int):
    """Bailey & Lopez de Prado DSR on per-cycle returns; SR0 from k trials."""
    n = len(x)
    if n < 3 or x.std(ddof=1) == 0:
        return dict(dsr=float("nan"), sr=float("nan"), sr0=float("nan"))
    sr = x.mean() / x.std(ddof=1)
    g = 0.5772156649
    sr0 = math.sqrt(1 / (n - 1)) * ((1 - g) * norm.ppf(1 - 1 / k) + g * norm.ppf(1 - 1 / (k * math.e)))
    s = pd.Series(x)
    sk, ku = s.skew(), s.kurt() + 3
    den = math.sqrt(max(1 - sk * sr + (ku - 1) / 4 * sr * sr, 1e-9))
    return dict(dsr=float(norm.cdf((sr - sr0) * math.sqrt(n - 1) / den)),
                sr=sr * math.sqrt(12), sr0=sr0 * math.sqrt(12))


def summarize(name, res, all_days, is_end):
    ok = [r for r in res if r.entry is not None]
    x = np.array([r.pnl for r in ok])
    is_mask = np.array([r.entry <= is_end for r in ok])
    eq = equity_curve(res, all_days)
    dr = eq.diff().fillna(eq.iloc[0]) / C.CAPITAL_PER_LOT
    sharpe = float(dr.mean() / dr.std() * math.sqrt(252)) if dr.std() > 0 else float("nan")
    top3 = np.sort(x)[::-1][:3]
    ex3 = np.sort(x)[:-3] if len(x) > 3 else np.array([])
    years = max((all_days[-1] - all_days[0]).days / 365.25, 1e-9)
    ddi = drawdown_info(eq)
    w, l, run = streaks(x)
    return dict(
        name=name, label=C.CELLS[name]["label"], n=len(x), win=float((x > 0).mean()) if len(x) else 0,
        total=float(x.sum()), is_=float(x[is_mask].sum()), oos=float(x[~is_mask].sum()),
        pf=pf(x), pf_ex3=pf(ex3), sharpe=sharpe, ex3=float(ex3.sum()), top3=float(top3.sum()),
        resells=int(sum(r.resells for r in ok)), worst=float(x.min()) if len(x) else 0,
        ret_mdd=float(x.sum() / -ddi["mdd"]) if ddi["mdd"] < 0 else float("inf"),
        ret_mdd_ann=float(x.sum() / years / -ddi["mdd"]) if ddi["mdd"] < 0 else float("inf"),
        win_streak=w, loss_streak=l, worst_run=run, **ddi,
        **{f"dsr_{k}": v for k, v in deflated_sharpe(x, C.TRIALS_K).items()},
        eq=eq,
    )


# =============================================================== driver
def run(start="2025-02", end="2026-09"):
    snaps = D.build_cache()
    ch = Chain(snaps)
    cycles, gaps = build_cycles(ch, start, end)
    D.log(f"{len(cycles)} cycles {start} -> {end}; gaps: {gaps}")
    is_end = date.fromisoformat(C.IS_END)

    base = {n: run_cell(ch, cycles, n) for n in C.CELLS}
    for n, rs in base.items():
        skipped = [(r.cycle, r.skipped) for r in rs if r.entry is None]
        if skipped:
            gaps += [(c, s) for c, s in skipped if (c, s) not in gaps]
    gaps = sorted(set(gaps))
    ok_cycles = {r.cycle for r in base["L0"] if r.entry is not None}
    all_days = sorted({d for r in base["L0"] if r.entry for d in r.curve})
    for rs in base.values():
        for r in rs:
            all_days = sorted(set(all_days) | set(r.curve))

    summ = {n: summarize(n, rs, all_days, is_end) for n, rs in base.items()}
    ladder = {}
    for n in C.CELLS:
        row = {}
        for s in C.COST_LADDER:
            rs = base[n] if s == C.SLIPPAGE_PCT else run_cell(ch, cycles, n, slip=s)
            row[f"{s:g}"] = float(sum(r.pnl for r in rs if r.entry))
        row["statutory"] = float(sum(r.pnl for r in run_cell(ch, cycles, n, statutory=True) if r.entry))
        ladder[n] = row
        D.log(f"{n:9s} total ₹{summ[n]['total']:>10,.0f}  IS ₹{summ[n]['is_']:>9,.0f}  OOS ₹{summ[n]['oos']:>9,.0f}  "
              f"win {summ[n]['win']:.0%}  PF {summ[n]['pf']:.2f}  Sharpe {summ[n]['sharpe']:.2f}  "
              f"MDD ₹{summ[n]['mdd']:,.0f}  resells {summ[n]['resells']}")
    one_lot = run_cell(ch, cycles, "L0", lots=1)
    repro = dict(two_lot=summ["L0"]["total"], one_lot=float(sum(r.pnl for r in one_lot if r.entry)))
    return dict(ch=ch, cycles=cycles, gaps=gaps, base=base, summ=summ, ladder=ladder, repro=repro,
                all_days=all_days, is_end=is_end, start=start, end=end, ok_cycles=ok_cycles)


def criteria(out):
    s, base, lad = out["summ"], out["base"], out["ladder"]
    l0 = {r.cycle: r.pnl for r in base["L0"] if r.entry}
    rows = []
    for n in C.JUDGED:
        diff = np.array([r.pnl - l0[r.cycle] for r in base[n] if r.entry])
        ex3 = float(np.sort(diff)[:-3].sum()) if len(diff) > 3 else float("nan")
        c = {
            "beats L0 in IS": s[n]["is_"] > s["L0"]["is_"],
            "beats L0 in OOS": s[n]["oos"] > s["L0"]["oos"],
            "MDD not worse": s[n]["mdd"] >= s["L0"]["mdd"] - 1e-6,
            "positive at 2x cost": lad[n]["0.005"] > 0,
            "gain vs L0 ex-top-3 >= 0": ex3 >= 0,
            ">= 12 cycles": s[n]["n"] >= 12,
        }
        rows.append(dict(name=n, crit=c, gain=float(diff.sum()), gain_ex3=ex3, passed=all(c.values())))
    return rows


def save(out):
    C.RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    rows = []
    for n, rs in out["base"].items():
        for r in rs:
            rows.append(dict(cell=n, cycle=r.cycle, entry=r.entry, exit=r.exit, reason=r.reason or r.skipped,
                             pnl_per_lot=round(r.pnl, 2), resells=r.resells, stale_exit=r.stale_exit,
                             stale_days=r.stale_days, stale_run=r.stale_run,
                             legs="; ".join(f"{a} {b} {k:g} {e} @{p:.2f}" for a, b, k, e, p in r.legs)))
    pd.DataFrame(rows).to_csv(C.RESULTS_DIR / "qcal_lock_cycles.csv", index=False)
    pd.DataFrame({n: s["eq"] for n, s in out["summ"].items()}).to_csv(C.RESULTS_DIR / "qcal_lock_equity.csv")
    js = {n: {k: (str(v) if isinstance(v, (date, pd.Timestamp)) else v) for k, v in s.items() if k != "eq"}
          for n, s in out["summ"].items()}
    json.dump(dict(summary=js, ladder=out["ladder"], repro=out["repro"], gaps=out["gaps"],
                   criteria=criteria(out)), open(C.RESULTS_DIR / "qcal_lock.json", "w"), indent=1, default=str)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--sync", action="store_true", help="download monthly chains from S3 and rebuild cache")
    ap.add_argument("--start", default="2025-02")
    ap.add_argument("--end", default="2026-09")
    ap.add_argument("--no-pdf", action="store_true")
    a = ap.parse_args()
    if a.sync:
        D.sync_from_s3()
        D.build_cache(rebuild=True)
    out = run(a.start, a.end)
    save(out)
    if not a.no_pdf:
        import report_pdf
        report_pdf.write_pdf(out)          # results/backtest.pdf (logic_14 style)
        import report
        report.write(out)                  # results/qcal_lock_report.pdf (analysis write-up)
