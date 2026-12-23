"""Pure strategy maths (no I/O): volume profiles, scores, RSI, Black-76 delta,
strike picking. Mirrors Option_buy/backtest.py with the PDF fixes applied
(raw-volume pooling, futures-based 15:25 price and signal-day low)."""
from __future__ import annotations

import math
from datetime import date, datetime, time

import numpy as np
import pandas as pd
from scipy.optimize import brentq
from scipy.stats import norm

import config as C


# ------------------------------------------------------------------ profiles
def profile_stats(hist: pd.Series):
    """hist: volume indexed by bin lower edge -> (POC, VAL, VAH)."""
    hist = hist[hist > 0].sort_index()
    if hist.empty:
        return np.nan, np.nan, np.nan
    full = hist.reindex(np.arange(hist.index.min(), hist.index.max() + C.BIN_SIZE / 2, C.BIN_SIZE), fill_value=0.0)
    v = full.to_numpy()
    p = int(v.argmax())
    lo = hi = p
    acc, target = v[p], v.sum() * C.VALUE_AREA
    while acc < target:
        up = v[hi + 1] if hi + 1 < len(v) else -1
        dn = v[lo - 1] if lo - 1 >= 0 else -1
        if up >= dn:
            hi += 1
            acc += up
        else:
            lo -= 1
            acc += dn
    b = full.index.to_numpy()
    return b[p] + C.BIN_SIZE / 2, b[lo], b[hi] + C.BIN_SIZE


def zscore(s: pd.Series) -> pd.Series:
    r = s.rolling(C.Z_WINDOW, min_periods=C.Z_MIN_PERIODS)
    return (s - r.mean()) / r.std()


def compute_scores(minutes: pd.DataFrame) -> pd.DataFrame:
    """minutes: [date, price (futures typical (H+L+C)/3), volume], bars up to
    PROFILE_END already filtered. -> one row per date with POCs, VAs and the
    POC / ROC / compression scores and stack."""
    m = minutes.copy()
    m["bin"] = np.floor(m["price"] / C.BIN_SIZE) * C.BIN_SIZE
    daily = {d: g.groupby("bin")["volume"].sum() for d, g in m.groupby("date")}
    days = sorted(daily)
    rows = []
    for i, d in enumerate(days):
        rec = {"date": d}
        for n in (1, 3, 5):
            if i + 1 < n:
                rec.update({f"poc{n}": np.nan, f"val{n}": np.nan, f"vah{n}": np.nan})
                continue
            h = pd.concat([daily[x] for x in days[i - n + 1: i + 1]]).groupby(level=0).sum()
            rec[f"poc{n}"], rec[f"val{n}"], rec[f"vah{n}"] = profile_stats(h)
        rows.append(rec)
    s = pd.DataFrame(rows).set_index("date")
    for n in (1, 3, 5):
        s[f"vaw{n}"] = s[f"vah{n}"] - s[f"val{n}"]
    s["poc"] = s["poc1"]
    s["chg1"] = s["poc"].diff(1)
    s["chg3"] = s["poc"].diff(3)
    s["poc_score"] = (zscore(s["chg1"]) + zscore(s["chg3"])) / 2
    s["roc1"] = s["poc1"].diff(1)
    s["roc3"] = s["poc3"].diff(3)
    s["roc5"] = s["poc5"].diff(5)
    s["roc_score"] = (zscore(s["roc1"]) + zscore(s["roc3"]) + zscore(s["roc5"])) / 3
    pocs = s[["poc1", "poc3", "poc5"]]
    s["spread"] = (pocs.max(axis=1) - pocs.min(axis=1)) / s["vaw5"]
    ov = (np.minimum(s["vah1"], s["vah5"]) - np.maximum(s["val1"], s["val5"])).clip(lower=0)
    s["overlap"] = ov / s["vaw1"]
    s["contraction"] = s["vaw1"] / s["vaw5"]
    s["compression"] = (-zscore(s["spread"]) + zscore(s["overlap"]) - zscore(s["contraction"])) / 3
    s["stack"] = np.where(
        (s.poc1 > s.poc3) & (s.poc3 > s.poc5), "UP",
        np.where((s.poc1 < s.poc3) & (s.poc3 < s.poc5), "DOWN", "MIXED"),
    )
    return s


def rsi_wilder(close: pd.Series, n: int = C.RSI_PERIOD) -> pd.Series:
    """Wilder RSI, seeded with the simple mean of the first n changes."""
    ch = close.diff()
    g, l = ch.clip(lower=0).to_numpy(), (-ch).clip(lower=0).to_numpy()
    out = np.full(len(close), np.nan)
    if len(close) <= n:
        return pd.Series(out, index=close.index)
    ag, al = g[1:n + 1].mean(), l[1:n + 1].mean()
    for i in range(n, len(close)):
        if i > n:
            ag = ag * (n - 1) / n + g[i] / n
            al = al * (n - 1) / n + l[i] / n
        out[i] = 100.0 if al == 0 else 100 - 100 / (1 + ag / al)
    return pd.Series(out, index=close.index)


# ------------------------------------------------------------------ greeks
def years_to_expiry(now: datetime, expiry: date) -> float:
    secs = (datetime.combine(expiry, time(15, 30)) - now).total_seconds()
    return max(secs, 60) / (365 * 86400)


def b76_price(F, K, T, sig, r, call):
    d1 = (math.log(F / K) + sig * sig * T / 2) / (sig * math.sqrt(T))
    d2 = d1 - sig * math.sqrt(T)
    df = math.exp(-r * T)
    return df * (F * norm.cdf(d1) - K * norm.cdf(d2)) if call else df * (K * norm.cdf(-d2) - F * norm.cdf(-d1))


def b76_delta(F, K, T, px, call, r=C.RISK_FREE):
    try:
        f = lambda s: b76_price(F, K, T, s, r, call) - px  # noqa: E731
        if f(1e-4) > 0 or f(5.0) < 0:
            return None
        sig = brentq(f, 1e-4, 5.0, xtol=1e-6)
    except (ValueError, ZeroDivisionError):
        return None
    d1 = (math.log(F / K) + sig * sig * T / 2) / (sig * math.sqrt(T))
    return norm.cdf(d1) if call else norm.cdf(d1) - 1


def parity_forward(ce: dict, pe: dict, near: float | None = None):
    """ce/pe: {strike: ltp}. F = K + (C - P) at the ATM strike: the one where
    |C - P| is smallest, or (if `near` is given, e.g. the live spot) the
    strike closest to `near`, which is the same strike whenever the chain
    around the money is complete."""
    ks = [k for k in ce if k in pe and ce[k] is not None and pe[k] is not None]
    if not ks:
        return None
    if near is not None:
        k = min(ks, key=lambda x: abs(x - near))
    else:
        k = min(ks, key=lambda x: abs(ce[x] - pe[x]))
    return float(k + ce[k] - pe[k])


def pick_by_delta(quotes: dict, typ: str, target: float, F: float, T: float, beyond=None):
    """quotes: {strike: ltp} of one type. -> (strike, ltp, delta) whose |delta|
    is closest to target; `beyond`: the wing must be further OTM than this."""
    best = None
    for k, px in quotes.items():
        if px is None or not np.isfinite(px) or px <= 0.05:
            continue
        if beyond is not None and ((typ == "PE" and k >= beyond) or (typ == "CE" and k <= beyond)):
            continue
        if (typ == "CE" and k < F * 0.97) or (typ == "PE" and k > F * 1.03):
            continue
        dl = b76_delta(F, k, T, px, typ == "CE")
        if dl is None:
            continue
        err = abs(abs(dl) - target)
        if best is None or err < best[0]:
            best = (err, float(k), float(px), float(dl))
    return None if best is None else best[1:]


def itm_put_strike(pe: dict, F: float):
    """Lowest PE strike >= ITMP_STRIKE_FACTOR x F with a positive quote."""
    ks = sorted(k for k, px in pe.items() if px and px > 0 and k >= C.ITMP_STRIKE_FACTOR * F)
    return (float(ks[0]), float(pe[ks[0]])) if ks else None


def itm_strike(ce: dict, F: float):
    """Highest CE strike <= ITM_STRIKE_FACTOR x F with a positive quote."""
    ks = sorted(k for k, px in ce.items() if px and px > 0 and k <= C.ITM_STRIKE_FACTOR * F)
    return (float(ks[-1]), float(ce[ks[-1]])) if ks else None
