"""Sleeve 1 - 09:20 ATM short straddle on 0/1 DTE (spec §3), NIFTY."""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date

import numpy as np

import config as C
import data as D


# ================================================================= costs
def s1_costs(sells: list[float], buys: list[float], qty: int, slip: float = C.S1_SLIPPAGE) -> float:
    """Slippage + NSE statutory charges for one straddle day (prices per unit)."""
    S, B = sum(sells) * qty, sum(buys) * qty
    T = S + B
    orders = len(sells) + len(buys)
    brok = C.S1_BROKERAGE_PER_ORDER * orders
    exch, sebi = C.S1_EXCH_TXN * T, C.S1_SEBI_FEE * T
    return brok + exch + sebi + C.S1_GST * (brok + exch + sebi) + C.S1_STT_SELL * S + C.S1_STAMP_BUY * B + slip * T


def lock_level(peak: float, start: float, step: float):
    """Profit-lock ratchet: None below start; 0 until start+step; then step + step*floor((peak-start-step)/step)."""
    if peak < start:
        return None
    if peak < start + step:
        return 0.0
    return step + step * math.floor((peak - start - step) / step)


# ================================================================= pure day engine
@dataclass
class DayResult:
    exit_reason: str
    ce_exit: float | None = None
    pe_exit: float | None = None
    ce_exit_min: int | None = None
    pe_exit_min: int | None = None
    legs_stopped: list = field(default_factory=list)
    peak: float = 0.0
    final_lock: float | None = None
    gross: float = 0.0
    events: list = field(default_factory=list)


def run_straddle(minutes: list[int], ce: np.ndarray, pe: np.ndarray, qty: int, lots: int = 1, p: dict = C.SLEEVE1) -> DayResult:
    """minutes[0] = entry minute (fills = ce[0], pe[0]); minutes[-1] = time exit.
    ce/pe = 1-min closes for each minute (forward-filled). Spec §3 step 4 verbatim."""
    entry = {"CE": float(ce[0]), "PE": float(pe[0])}
    px = {"CE": ce, "PE": pe}
    open_ = {"CE": True, "PE": True}
    exitp: dict = {}
    exitm: dict = {}
    realised, peak, lock = 0.0, -math.inf, None
    sl, maxloss = p["leg_sl_pct"], p["max_loss"] * lots
    start, step = p["lock_start"] * lots, p["lock_step"] * lots
    res = DayResult("TIME")
    last = len(minutes) - 1

    def close(leg, i):
        nonlocal realised
        exitp[leg], exitm[leg] = float(px[leg][i]), minutes[i]
        realised += (entry[leg] - exitp[leg]) * qty
        open_[leg] = False

    for i in range(1, last):
        t = minutes[i]
        mtm = realised + sum((entry[l] - px[l][i]) * qty for l in open_ if open_[l])
        for leg in ("CE", "PE"):
            if open_[leg] and px[leg][i] >= entry[leg] * (1 + sl):
                close(leg, i + 1)
                res.legs_stopped.append(leg)
                res.events.append(f"{D.mstr(t)} {leg} close {px[leg][i]:.2f} >= SL {entry[leg] * (1 + sl):.2f} -> "
                                  f"bought back {D.mstr(minutes[i + 1])} @{exitp[leg]:.2f}")
        if not any(open_.values()):
            res.exit_reason = "BOTH_SL"
            break
        peak = max(peak, mtm)
        lock = lock_level(peak, start, step)
        if (lock is not None and mtm <= lock) or mtm <= maxloss:
            res.exit_reason = "TRAIL" if (lock is not None and mtm <= lock) else "MAXLOSS"
            for leg in ("CE", "PE"):
                if open_[leg]:
                    close(leg, i + 1)
            res.events.append(f"{D.mstr(t)} MTM {mtm:,.0f} {'<= lock ' + f'{lock:,.0f}' if res.exit_reason == 'TRAIL' else f'<= max loss {maxloss:,.0f}'}"
                              f" -> exit all {D.mstr(minutes[i + 1])}")
            break
    else:
        for leg in ("CE", "PE"):
            if open_[leg]:
                close(leg, last)
                res.events.append(f"{D.mstr(minutes[last])} time exit {leg} @{exitp[leg]:.2f}")
    res.ce_exit, res.pe_exit = exitp.get("CE"), exitp.get("PE")
    res.ce_exit_min, res.pe_exit_min = exitm.get("CE"), exitm.get("PE")
    res.peak = 0.0 if peak == -math.inf else peak
    res.final_lock = lock
    res.gross = realised
    return res


# ================================================================= driver
def dte(d: date, exp: date, cal: list[date]) -> int:
    """Trading sessions after d up to and including exp."""
    return sum(1 for x in cal if d < x <= exp)


def nearest_expiry(d: date, exps: list[date]) -> date | None:
    for e in exps:
        if e >= d:
            return e
    return None


def run(days: list[date], cal: list[date], notes: list) -> list[dict]:
    p = C.SLEEVE1
    exps = D.expiries()
    ref_m, ent_m, ex_m = D.hhmm(p["ref_time"]), D.hhmm(p["entry_time"]), D.hhmm(p["time_exit"])
    minutes = list(range(ent_m, ex_m + 1))
    out = []
    D.log(f"sleeve 1: scanning {len(days)} sessions for {p['dte_allowed']} DTE ...")
    for d in days:
        exp = nearest_expiry(d, exps)
        if exp is None:
            continue
        n = dte(d, exp, cal)
        if n not in p["dte_allowed"]:
            continue
        lot = D.lot_size(d, exp)
        qty = lot * p["lots"]
        row = dict(date=d, index=p["index"], expiry=exp, dte=n, ref_forward=np.nan, strike=np.nan, lot_size=lot, qty=qty,
                   ce_entry=np.nan, pe_entry=np.nan, ce_exit_time="", ce_exit=np.nan, pe_exit_time="", pe_exit=np.nan,
                   exit_reason="SKIP", legs_stopped="", peak_mtm=0.0, final_lock="", gross=0.0, charges=0.0, net=0.0,
                   eval_mode="1m close", events="")
        ce_q, pe_q = D.day_quotes(exp, d)
        if ce_q is None or ref_m not in ce_q.index:
            notes.append(f"{d} S1 SKIP: no chain data for expiry {exp}")
            out.append(row)
            continue
        F, kstar = D.parity_forward(ce_q.loc[ref_m], pe_q.loc[ref_m])
        if F is None:
            notes.append(f"{d} S1 SKIP: no ATM CE/PE pair (|C-P| <= {C.MAX_PARITY_GAP:.0f}) at {p['ref_time']} for expiry {exp}")
            out.append(row)
            continue
        listed = ce_q.loc[ref_m].dropna().index.intersection(pe_q.loc[ref_m].dropna().index)
        K = D.atm_strike(F, listed, p["strike_step"])
        row.update(ref_forward=round(F, 2), strike=K)
        ce = ce_q[K].reindex(minutes).to_numpy() if K in ce_q.columns else np.full(len(minutes), np.nan)
        pe = pe_q[K].reindex(minutes).to_numpy() if K in pe_q.columns else np.full(len(minutes), np.nan)
        ok_ce, ok_pe = np.isfinite(ce[0]), np.isfinite(pe[0])
        if not (ok_ce and ok_pe):
            if ok_ce or ok_pe:  # one leg filled -> close it at the next minute, ENTRY_PARTIAL
                leg, arr = ("CE", ce) if ok_ce else ("PE", pe)
                xp = float(arr[1])
                g = (float(arr[0]) - xp) * qty
                ch = s1_costs([float(arr[0])], [xp], qty)
                row.update(exit_reason="ENTRY_PARTIAL", gross=g, charges=ch, net=g - ch,
                           **{f"{leg.lower()}_entry": float(arr[0]), f"{leg.lower()}_exit": xp,
                              f"{leg.lower()}_exit_time": D.mstr(minutes[1])})
            notes.append(f"{d} S1 {row['exit_reason']}: no {p['entry_time']} price for "
                         f"{'CE' if not ok_ce else ''}{'PE' if not ok_pe else ''} {K:.0f} exp {exp}")
            out.append(row)
            continue
        if np.isnan(ce).any() or np.isnan(pe).any():
            notes.append(f"{d} S1 note: price gaps after entry for {K:.0f} exp {exp}, held last close")
            ce, pe = _ffill(ce), _ffill(pe)
        r = run_straddle(minutes, ce, pe, qty, p["lots"])
        ch = s1_costs([ce[0], pe[0]], [r.ce_exit, r.pe_exit], qty)
        row.update(ce_entry=float(ce[0]), pe_entry=float(pe[0]), ce_exit=r.ce_exit, pe_exit=r.pe_exit,
                   ce_exit_time=D.mstr(r.ce_exit_min), pe_exit_time=D.mstr(r.pe_exit_min), exit_reason=r.exit_reason,
                   legs_stopped="+".join(r.legs_stopped), peak_mtm=round(r.peak, 2),
                   final_lock="" if r.final_lock is None else r.final_lock, gross=round(r.gross, 2),
                   charges=round(ch, 2), net=round(r.gross - ch, 2), events=" | ".join(r.events))
        out.append(row)
    D.log(f"sleeve 1: {sum(r['exit_reason'] not in ('SKIP',) for r in out)} trades, "
          f"{sum(r['exit_reason'] == 'SKIP' for r in out)} skipped")
    return out


def _ffill(a: np.ndarray) -> np.ndarray:
    a = a.copy()
    for i in range(1, len(a)):
        if not np.isfinite(a[i]):
            a[i] = a[i - 1]
    return a
