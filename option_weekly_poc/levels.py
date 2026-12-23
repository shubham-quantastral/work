"""Section 2 building blocks: volume profile (POC / VAL / VAH), weekly and
quarterly static levels, Black-76 implied vol / delta and strike selection."""
from __future__ import annotations

import math
from datetime import date, datetime, time

import numpy as np
import pandas as pd
from scipy.optimize import brentq
from scipy.stats import norm

import config as C
import data as D


# =================================================================== profile
def volume_profile(bars: pd.DataFrame, min_bars: int) -> dict | None:
    """2.1: 40 equal bins from min(low) to max(high); volume-weighted histogram of
    tp = (h + l + c) / 3; POC = centre of the max bin; value area grown from the POC
    by the larger neighbour (ties -> above) until >= 70% of volume."""
    if len(bars) < min_bars:
        return None
    lo, hi = float(bars["low"].min()), float(bars["high"].max())
    if not hi > lo:
        return None
    edges = np.linspace(lo, hi, C.PROFILE_BINS + 1)
    tp = ((bars["high"] + bars["low"] + bars["close"]) / 3).to_numpy()
    hist, _ = np.histogram(tp, bins=edges, weights=bars["volume"].to_numpy(dtype=float))
    total = hist.sum()
    if total <= 0:
        return None
    i = int(hist.argmax())
    a = b = i
    acc = hist[i]
    while acc < C.VALUE_AREA * total:
        up = hist[b + 1] if b + 1 < len(hist) else -1.0
        dn = hist[a - 1] if a - 1 >= 0 else -1.0
        if up < 0 and dn < 0:
            break
        if up >= dn:
            b += 1
            acc += up
        else:
            a -= 1
            acc += dn
    return dict(poc=(edges[i] + edges[i + 1]) / 2, val=edges[a], vah=edges[b + 1],
                high=hi, low=lo, bars=len(bars))


def period_profiles(f: pd.DataFrame, freq: str, min_bars: int) -> pd.DataFrame:
    """Profile of every period (pandas period, 'W-FRI' or 'Q'). Index = Period.
    Columns: poc, val, vah, high, low, bars, proxy_days."""
    per = pd.PeriodIndex(pd.to_datetime(f["date"]), freq=freq)
    rows = {}
    for p, g in f.groupby(per):
        r = volume_profile(g, min_bars)
        if r is None:
            continue
        r["proxy_days"] = int(g.loc[g["src"] == "proxy", "date"].nunique())
        r["first"], r["last"] = g["date"].iloc[0], g["date"].iloc[-1]
        rows[p] = r
    return pd.DataFrame.from_dict(rows, orient="index").sort_index()


# =================================================================== Black-76
def year_frac(now: datetime, exp: date) -> float:
    days = (datetime.combine(exp, time(15, 30)) - now).total_seconds() / 86400
    return max(days, C.MIN_T_DAYS) / 365.0


def b76(F, K, T, sig, call):
    st = sig * math.sqrt(T)
    d1 = (math.log(F / K) + 0.5 * st * st) / st
    d2 = d1 - st
    df = math.exp(-C.RISK_FREE * T)
    if call:
        return df * (F * norm.cdf(d1) - K * norm.cdf(d2)), norm.cdf(d1)
    return df * (K * norm.cdf(-d2) - F * norm.cdf(-d1)), norm.cdf(d1) - 1


def implied_delta(F, K, T, px, call) -> tuple[float, float] | None:
    """(iv, delta) from the option's own implied vol; None if price <= intrinsic + eps."""
    intrinsic = max(F - K, 0.0) if call else max(K - F, 0.0)
    if px <= intrinsic + C.NO_IV_EPS:
        return None
    f = lambda s: b76(F, K, T, s, call)[0] - px
    try:
        if f(1e-4) > 0 or f(5.0) < 0:
            return None
        sig = brentq(f, 1e-4, 5.0, xtol=1e-7)
    except (ValueError, ZeroDivisionError):
        return None
    return sig, b76(F, K, T, sig, call)[1]


def select_strikes(snap: pd.DataFrame, F: float, typ: str, now: datetime, exp: date,
                   itm_delta: float = C.ITM_DELTA) -> dict | None:
    """2.3: ITM leg = strike (ITM side: puts above F, calls below F) whose own-IV
    delta is closest to itm_delta, rejected outside the band; ATM = strike nearest F."""
    s = snap[snap["type"] == typ]
    if s.empty:
        return None
    T = year_frac(now, exp)
    call = typ == "CE"
    best = None
    for k, px in zip(s["strike"].to_numpy(), s["close"].to_numpy()):
        if (call and k >= F) or (not call and k <= F):
            continue
        r = implied_delta(F, float(k), T, float(px), call)
        if r is None:
            continue
        err = abs(abs(r[1]) - itm_delta)
        if best is None or err < best[0]:
            best = (err, float(k), float(px), r[1], r[0])
    atm_k = float(s["strike"].iloc[(s["strike"] - F).abs().argmin()])
    if best is None:
        return dict(ok=False, why="no ITM strike with an IV", atm=atm_k)
    lo, hi = C.ITM_DELTA_BAND
    lo, hi = lo - (C.ITM_DELTA - itm_delta), hi - (C.ITM_DELTA - itm_delta)
    if not (lo <= abs(best[3]) <= hi):
        return dict(ok=False, why=f"best ITM delta {best[3]:.2f} outside band", atm=atm_k)
    atm_px = float(s.loc[s["strike"] == atm_k, "close"].iloc[0])
    return dict(ok=True, itm=best[1], itm_px=best[2], itm_delta=best[3], itm_iv=best[4], atm=atm_k, atm_px=atm_px)
