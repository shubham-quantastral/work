"""Sleeve 2 - multi-timeframe Supertrend ATM option buy (spec §4), NIFTY."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta

import numpy as np
import pandas as pd

import config as C
import data as D

OPEN_M, CLOSE_M = D.hhmm(C.SESSION[0]), D.hhmm(C.SESSION[1])


# ================================================================= bars (spec §4.1)
def make_bars(m1: pd.DataFrame, dur: int) -> pd.DataFrame:
    """Session-anchored bars: label L = 09:15 + k*dur, completion E = min(L + dur, 15:30)."""
    ts = m1["ts"]
    mins = ts.dt.hour * 60 + ts.dt.minute
    lab = OPEN_M + ((mins - OPEN_M) // dur) * dur
    day = ts.dt.normalize()
    L = day + pd.to_timedelta(lab, unit="m")
    g = m1.assign(L=L).groupby("L", sort=True)
    b = g.agg(open=("open", "first"), high=("high", "max"), low=("low", "min"), close=("close", "last"))
    b = b.reset_index()
    lab_m = b["L"].dt.hour * 60 + b["L"].dt.minute
    b["E"] = b["L"].dt.normalize() + pd.to_timedelta(np.minimum(lab_m + dur, CLOSE_M), unit="m")
    return b


# ================================================================= Supertrend (spec §4.2 / §4.3)
def atr_step(prev_atr: float, tr: float, n: int = C.ATR_PERIOD) -> float:
    return (prev_atr * (n - 1) + tr) / n


def efficiency_ratio(c: np.ndarray, n: int = C.ER_PERIOD) -> np.ndarray:
    er = np.full(len(c), np.nan)
    ad = np.abs(np.diff(c, prepend=np.nan))
    for i in range(n, len(c)):
        den = np.nansum(ad[i - n + 1 : i + 1])
        er[i] = 0.0 if den == 0 else min(max(abs(c[i] - c[i - n]) / den, 0.0), 1.0)
    return er


def factors(c: np.ndarray, tf: str, mode: str = C.FACTOR_MODE) -> np.ndarray:
    if mode == "STD":
        return np.full(len(c), C.FACTOR_STD)
    lo, hi = C.FACTOR_ADJ[tf]
    er = efficiency_ratio(c)
    return lo + (hi - lo) * (1 - np.nan_to_num(er, nan=0.0))


def band_step(bu, bl, fu_prev, fl_prev, c_prev, dir_prev, c):
    """One Supertrend step after the first valid bar -> (final upper, final lower, dir, line)."""
    fu = bu if (bu < fu_prev or c_prev > fu_prev) else fu_prev
    fl = bl if (bl > fl_prev or c_prev < fl_prev) else fl_prev
    if dir_prev == 1:
        d = -1 if c < fl else 1
    else:
        d = 1 if c > fu else -1
    return fu, fl, d, (fl if d == 1 else fu)


def entry_side(dir_prev: int, dir5: int, dir1h: int, dir4h: int) -> int:
    """+1 buy call, -1 buy put, 0 nothing (spec §4.4)."""
    if dir_prev == -1 and dir5 == 1 and dir1h == 1 and dir4h == 1:
        return 1
    if dir_prev == 1 and dir5 == -1 and dir1h == -1 and dir4h == -1:
        return -1
    return 0


def exit_signal(side: int, dir5: int, dir15: int) -> bool:
    return dir15 == -side and dir5 == -side


def can_enter(E: pd.Timestamp) -> bool:
    return E.hour * 60 + E.minute <= D.hhmm(C.S2_LAST_ENTRY)


def supertrend(h: np.ndarray, l: np.ndarray, c: np.ndarray, f: np.ndarray, n: int = C.ATR_PERIOD) -> dict:
    N = len(c)
    tr = np.empty(N)
    tr[0] = h[0] - l[0]
    pc = c[:-1]
    tr[1:] = np.maximum.reduce([h[1:] - l[1:], np.abs(h[1:] - pc), np.abs(l[1:] - pc)])
    atr = np.full(N, np.nan)
    mid = (h + l) / 2
    bu, bl = np.full(N, np.nan), np.full(N, np.nan)
    fu, fl = np.full(N, np.nan), np.full(N, np.nan)
    dr = np.zeros(N, dtype=np.int8)
    line = np.full(N, np.nan)
    if N < n:
        return dict(tr=tr, atr=atr, mid=mid, bu=bu, bl=bl, fu=fu, fl=fl, dir=dr, line=line)
    atr[n - 1] = tr[:n].mean()
    for i in range(n, N):
        atr[i] = atr_step(atr[i - 1], tr[i], n)
    bu[n - 1:] = mid[n - 1:] + f[n - 1:] * atr[n - 1:]
    bl[n - 1:] = mid[n - 1:] - f[n - 1:] * atr[n - 1:]
    i0 = n - 1
    dr[i0] = 1 if c[i0] >= mid[i0] else -1
    fu[i0], fl[i0] = bu[i0], bl[i0]
    line[i0] = fl[i0] if dr[i0] == 1 else fu[i0]
    for i in range(i0 + 1, N):
        fu[i], fl[i], dr[i], line[i] = band_step(bu[i], bl[i], fu[i - 1], fl[i - 1], c[i - 1], dr[i - 1], c[i])
    return dict(tr=tr, atr=atr, mid=mid, bu=bu, bl=bl, fu=fu, fl=fl, dir=dr, line=line)


def tf_states(m1: pd.DataFrame, mode: str = C.FACTOR_MODE) -> dict[str, pd.DataFrame]:
    out = {}
    for tf, dur in C.TIMEFRAMES.items():
        b = make_bars(m1, dur)
        f = factors(b["close"].to_numpy(), tf, mode)
        st = supertrend(b["high"].to_numpy(), b["low"].to_numpy(), b["close"].to_numpy(), f)
        for k, v in st.items():
            b[k] = v
        b["factor"] = f
        out[tf] = b
    return out


def align(states: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """5m bars with the last COMPLETED 15m / 1h / 4h state (HTF E <= 5m E)."""
    b5 = states["5m"].copy()
    b5["dir_prev"] = b5["dir"].shift(1).fillna(0).astype(int)
    for tf in ("15m", "1h", "4h"):
        h = states[tf][["E", "dir", "line", "L", "factor"]].rename(
            columns={"dir": f"dir{tf}", "line": f"line{tf}", "L": f"L{tf}", "factor": f"factor{tf}"})
        h = h.sort_values("E")
        b5 = pd.merge_asof(b5.sort_values("E"), h, on="E", direction="backward", allow_exact_matches=True)
    for tf in ("15m", "1h", "4h"):
        b5[f"dir{tf}"] = b5[f"dir{tf}"].fillna(0).astype(int)
    return b5.reset_index(drop=True)


# ================================================================= costs (spec §4.6)
def s2_costs(entry: float, exit_: float, qty: int, slip: float = C.S2_SLIPPAGE) -> float:
    sl = (max(slip * entry, C.S2_SLIP_FLOOR if slip > 0 else 0) + max(slip * exit_, C.S2_SLIP_FLOOR if slip > 0 else 0)) * qty
    fees = 2 * C.S2_BROKERAGE_PER_ORDER + C.S2_EXCH_OTHER * (entry + exit_) * qty
    return sl + fees + C.S2_STT_SELL * exit_ * qty


# ================================================================= fills (spec §4.5)
def fill_minute(E: pd.Timestamp) -> pd.Timestamp:
    """Minute starting at E; a bar ending 15:30 uses the 15:29 close."""
    if E.hour * 60 + E.minute >= CLOSE_M:
        return E - pd.Timedelta(minutes=1)
    return E


def price_at(s: pd.Series, t: pd.Timestamp, fwd: int, back: int = 0):
    """Close of minute t, else the first of t+1..t+fwd, else the last of t-1..t-back (same session)."""
    day_end = t.normalize() + pd.Timedelta(minutes=CLOSE_M - 1)
    day_start = t.normalize() + pd.Timedelta(minutes=OPEN_M)
    w = s.loc[t : min(t + pd.Timedelta(minutes=fwd), day_end)]
    if len(w):
        return float(w.iloc[0]), w.index[0]
    if back:
        w = s.loc[max(t - pd.Timedelta(minutes=back), day_start) : t]
        if len(w):
            return float(w.iloc[-1]), w.index[-1]
    return None, None


def expiry_after(d: date, exps: list[date]) -> date | None:
    for e in exps:
        if e > d:
            return e
    return None


def pick_atm(exp: date, t: pd.Timestamp):
    ce_q, pe_q = D.day_quotes(exp, t.date())
    m = t.hour * 60 + t.minute
    if ce_q is None or m not in ce_q.index:
        return None, None
    F, _ = D.parity_forward(ce_q.loc[m], pe_q.loc[m])
    if F is None:
        return None, None
    listed = ce_q.loc[m].dropna().index.intersection(pe_q.loc[m].dropna().index)
    return D.atm_strike(F, listed, C.S2_STRIKE_STEP), F


# ================================================================= engine (spec §4.4)
def run(b5: pd.DataFrame, start: date, end: date, notes: list, mode: str = C.FACTOR_MODE) -> list[dict]:
    exps = D.expiries()
    forced = D.hhmm(C.S2_FORCED_EXIT)
    b = b5[(b5["E"].dt.date >= start) & (b5["E"].dt.date <= end)].reset_index(drop=True)
    trades, pos, pending = [], None, None
    D.log(f"sleeve 2: evaluating {len(b):,} 5m bars {start} -> {end} (factor {mode}) ...")

    def close_pos(t_fill, px, ref_t, reason, bar):
        nonlocal pos
        p = pos
        g = (px - p["entry_fill"]) * p["qty"]
        ch = s2_costs(p["entry_fill"], px, p["qty"])
        p.update(exit_time=ref_t, exit_fill_time=t_fill, exit_reason=reason, exit_ref_close=px, exit_fill=px,
                 exit_dir5=int(bar["dir"]), exit_dir15=int(bar["dir15m"]), gross=round(g, 2), charges=round(ch, 2),
                 net=round(g - ch, 2))
        trades.append(p)
        pos = None

    for i in range(len(b)):
        bar = b.iloc[i]
        E = bar["E"]
        Em = E.hour * 60 + E.minute
        d = E.date()
        # ------------------------------------------------ exits
        if pos is not None:
            s = D.option_series(pos["expiry"], pos["strike"], pos["typ"])
            side = pos["s"]
            reason, t_ref = None, None
            if d > pos["expiry"]:
                reason, t_ref = "FORCED", pd.Timestamp(datetime.combine(pos["expiry"], time(15, 20)))
                notes.append(f"{d} S2 position {pos['option']} past expiry - forced at last price")
            elif d == pos["expiry"] and Em >= forced:
                reason, t_ref = "FORCED", E.normalize() + pd.Timedelta(minutes=forced)
            elif pending is not None:
                reason, t_ref = pending, fill_minute(E)
            elif exit_signal(side, bar["dir"], bar["dir15m"]):
                reason, t_ref = "SIGNAL", fill_minute(E)
            if reason:
                px, tf = price_at(s, t_ref, C.S2_EXIT_LOOKFWD, C.S2_EXIT_LOOKBACK)
                if px is None and d > pos["expiry"]:
                    w = s.loc[: t_ref]
                    px, tf = (float(w.iloc[-1]), w.index[-1]) if len(w) else (0.0, t_ref)
                if px is None:
                    if pending is None:
                        notes.append(f"{E} S2 exit {pos['option']}: no price near {t_ref:%H:%M}, retry next bar")
                    pending = reason
                else:
                    pending = None
                    close_pos(tf, px, t_ref, reason, bar)
        # ------------------------------------------------ entries
        if pos is None and can_enter(E):
            side = entry_side(bar["dir_prev"], bar["dir"], bar["dir1h"], bar["dir4h"])
            if side:
                exp = expiry_after(d, exps)
                t_fill = fill_minute(E)
                K, F = pick_atm(exp, t_fill) if exp else (None, None)
                if K is None:
                    notes.append(f"{E} S2 {'LONG' if side > 0 else 'SHORT'} signal skipped: no chain for {exp}")
                    continue
                typ = "CE" if side > 0 else "PE"
                s = D.option_series(exp, K, typ)
                px, tf = price_at(s, t_fill, C.S2_ENTRY_LOOKFWD)
                if px is None:
                    notes.append(f"{E} S2 signal skipped: no price for {K:.0f}{typ} {exp} within {C.S2_ENTRY_LOOKFWD} min")
                    continue
                lot = D.lot_size(d, exp)
                qty = lot if C.S2_USE_MASTER_LOT else C.S2_QTY
                pos = dict(signal_time=E, side="LONG" if side > 0 else "SHORT", s=side, close5=round(bar["close"], 2),
                           line5=round(bar["line"], 2), dir5_prev=int(bar["dir_prev"]), dir5=int(bar["dir"]),
                           dir15=int(bar["dir15m"]), line15=round(bar["line15m"], 2), dir1h=int(bar["dir1h"]),
                           line1h=round(bar["line1h"], 2), dir4h=int(bar["dir4h"]), line4h=round(bar["line4h"], 2),
                           factor_mode=mode,
                           factors="" if mode == "STD" else f"{bar['factor']:.2f}/{bar['factor15m']:.2f}/{bar['factor1h']:.2f}/{bar['factor4h']:.2f}",
                           expiry=exp, strike=K, typ=typ, option=f"{K:.0f}{typ[0]}", fwd=round(F, 2), lot_size=lot, qty=qty,
                           entry_ref_close=px, entry_fill=px, entry_fill_time=tf)
    if pos is not None:
        last = b.iloc[-1]
        s = D.option_series(pos["expiry"], pos["strike"], pos["typ"])
        w = s.loc[: last["E"]]
        px = float(w.iloc[-1]) if len(w) else pos["entry_fill"]
        close_pos(w.index[-1] if len(w) else last["E"], px, last["E"], "OPEN_AT_END", last)
        notes.append(f"S2 position {trades[-1]['option']} still open at end of data, marked at {px:.2f}")
    D.log(f"sleeve 2: {len(trades)} trades")
    return trades


def eod_marks(trades: list[dict], cal: list[date]) -> dict[date, float]:
    """Open MTM (vs entry fill) of sleeve-2 positions at each session's last price."""
    out: dict = {}
    for t in trades:
        s = D.option_series(t["expiry"], t["strike"], t["typ"])
        d0, d1 = t["entry_fill_time"].date(), t["exit_fill_time"].date()
        for d in cal:
            if d0 <= d < d1:
                w = s.loc[: pd.Timestamp(d) + pd.Timedelta(minutes=CLOSE_M - 1)]
                if len(w):
                    out[d] = out.get(d, 0.0) + (float(w.iloc[-1]) - t["entry_fill"]) * t["qty"]
    return out
