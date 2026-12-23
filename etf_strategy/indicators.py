"""Indicators from ETF-Strategy-Spec.pdf Section 2: score, Wilder RSI, weekly POC / value area, breadth."""
import numpy as np
import pandas as pd

N_BINS = 60
VA_PCT = 0.70


def wilder_rsi(close: pd.Series, n: int) -> pd.Series:
    d = close.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    rsi = 100 - 100 / (1 + up / dn)
    return rsi.where(dn > 0, 100.0)  # no down moves -> RSI 100


def score(close: pd.Series) -> pd.Series:
    return (close / close.shift(21) - 1 + close / close.shift(63) - 1) / 2


def volume_profile(lo: np.ndarray, hi: np.ndarray, vol: np.ndarray):
    """Static profile of one week's bars -> (POC, VAL, VAH).

    Week range split into 60 equal bins; each bar's volume spread evenly over its own low-high range.
    """
    L, H = lo.min(), hi.max()
    V = vol.sum()
    if V <= 0:
        return np.nan, np.nan, np.nan
    if H <= L:
        return L, L, L
    edges = np.linspace(L, H, N_BINS + 1)
    rng = hi - lo
    flat = rng <= 0
    # overlap of [lo, hi] with every bin, as a fraction of the bar's range
    ov = np.clip(np.minimum(hi[:, None], edges[None, 1:]) - np.maximum(lo[:, None], edges[None, :-1]), 0, None)
    frac = np.divide(ov, rng[:, None], out=np.zeros_like(ov), where=~flat[:, None])
    prof = (frac * vol[:, None]).sum(axis=0)
    if flat.any():  # zero-range bars: all volume into the bin holding that price
        idx = np.clip(np.searchsorted(edges, lo[flat], side="right") - 1, 0, N_BINS - 1)
        np.add.at(prof, idx, vol[flat])
    p = int(prof.argmax())
    poc = (edges[p] + edges[p + 1]) / 2
    a = b = p
    tot = prof[p]
    while tot < VA_PCT * prof.sum() and (a > 0 or b < N_BINS - 1):
        left = prof[a - 1] if a > 0 else -1.0
        right = prof[b + 1] if b < N_BINS - 1 else -1.0
        if right >= left:
            b += 1
            tot += right
        else:
            a -= 1
            tot += left
    return poc, edges[a], edges[b + 1]


def weekly_profiles(bars: pd.DataFrame, week_end: pd.Series) -> pd.DataFrame:
    """bars: DataFrame with columns date(tz-naive), low, high, volume.
    week_end: maps week Period -> completion date (last trading day of that week in the market calendar).
    Returns DataFrame indexed by completion date with poc, val, vah, va_width."""
    bars = bars[bars["date"].dt.dayofweek < 5]  # Monday-Friday week only
    wk = bars["date"].dt.to_period("W-SUN")
    rows = []
    for w, g in bars.groupby(wk, sort=True):
        if w not in week_end.index:
            continue
        poc, val, vah = volume_profile(g["low"].to_numpy(float), g["high"].to_numpy(float),
                                       g["volume"].to_numpy(float))
        rows.append((week_end[w], poc, val, vah))
    out = pd.DataFrame(rows, columns=["date", "poc", "val", "vah"]).set_index("date")
    out["va_width"] = (out["vah"] - out["val"]) / out["poc"]
    return out


def breadth(stock_close: pd.DataFrame, n: int, min_count: int = 150) -> pd.Series:
    r = stock_close / stock_close.shift(n) - 1
    med = r.median(axis=1)
    return med.where(r.notna().sum(axis=1) >= min_count)
