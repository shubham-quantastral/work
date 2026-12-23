"""TradingView-equivalent indicators on numpy arrays (Wilder RMA seeded with an SMA)."""
from __future__ import annotations

import numpy as np


def rma(x: np.ndarray, n: int) -> np.ndarray:
    """Wilder's moving average: SMA of the first n valid values, then (prev*(n-1)+x)/n."""
    out = np.full(len(x), np.nan)
    valid = np.flatnonzero(~np.isnan(x))
    if len(valid) < n:
        return out
    start = valid[0]
    seed = start + n - 1
    out[seed] = np.mean(x[start:seed + 1])
    a = 1.0 / n
    prev = out[seed]
    for i in range(seed + 1, len(x)):
        xi = x[i]
        if not np.isnan(xi):
            prev = prev + a * (xi - prev)
        out[i] = prev
    return out


def true_range(h, l, c):
    pc = np.r_[np.nan, c[:-1]]
    tr = np.maximum(h - l, np.maximum(np.abs(h - pc), np.abs(l - pc)))
    tr[0] = h[0] - l[0]
    return tr


def atr(h, l, c, n):
    return rma(true_range(h, l, c), n)


def supertrend(h, l, c, n: int, mult: float):
    """Returns (line, direction) with direction +1 = uptrend (green), -1 = downtrend (red)."""
    a = atr(h, l, c, n)
    hl2 = (h + l) / 2
    up_raw, dn_raw = hl2 - mult * a, hl2 + mult * a
    N = len(c)
    up, dn = np.full(N, np.nan), np.full(N, np.nan)
    d = np.ones(N, dtype=int)
    line = np.full(N, np.nan)
    for i in range(N):
        if np.isnan(a[i]):
            continue
        u, w = up_raw[i], dn_raw[i]
        if i > 0 and not np.isnan(up[i - 1]):
            if c[i - 1] > up[i - 1]:
                u = max(u, up[i - 1])
            if c[i - 1] < dn[i - 1]:
                w = min(w, dn[i - 1])
            pd_ = d[i - 1]
            if pd_ == -1 and c[i] > dn[i - 1]:
                d[i] = 1
            elif pd_ == 1 and c[i] < up[i - 1]:
                d[i] = -1
            else:
                d[i] = pd_
        up[i], dn[i] = u, w
        line[i] = u if d[i] == 1 else w
    d = d.astype(float)
    d[np.isnan(line)] = np.nan
    return line, d


def rsi(c, n):
    ch = np.diff(c, prepend=np.nan)
    g = rma(np.where(ch > 0, ch, 0.0) * np.where(np.isnan(ch), np.nan, 1), n)
    ls = rma(np.where(ch < 0, -ch, 0.0) * np.where(np.isnan(ch), np.nan, 1), n)
    with np.errstate(divide="ignore", invalid="ignore"):
        r = 100 - 100 / (1 + g / ls)
    r[(ls == 0) & ~np.isnan(g)] = 100.0
    return r


def rolling(x, n, fn):
    from numpy.lib.stride_tricks import sliding_window_view

    out = np.full(len(x), np.nan)
    if len(x) >= n:
        out[n - 1:] = fn(sliding_window_view(x, n), axis=1)
    return out


def bollinger(c, n, k):
    mid = rolling(c, n, np.mean)
    sd = rolling(c, n, np.std)  # population std, as TradingView
    return mid + k * sd, mid, mid - k * sd


def williams_r(h, l, c, n):
    hh, ll = rolling(h, n, np.max), rolling(l, n, np.min)
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(hh > ll, -100 * (hh - c) / (hh - ll), -50.0) * np.where(np.isnan(hh), np.nan, 1)


def adx(h, l, c, di_len, adx_len):
    up = np.diff(h, prepend=np.nan)
    down = -np.diff(l, prepend=np.nan)
    plus_dm = np.where((up > down) & (up > 0), up, 0.0)
    minus_dm = np.where((down > up) & (down > 0), down, 0.0)
    plus_dm[0] = minus_dm[0] = np.nan
    tr = true_range(h, l, c)
    tr[0] = np.nan
    trur = rma(tr, di_len)
    with np.errstate(divide="ignore", invalid="ignore"):
        plus = 100 * rma(plus_dm, di_len) / trur
        minus = 100 * rma(minus_dm, di_len) / trur
        s = plus + minus
        dx = np.abs(plus - minus) / np.where(s == 0, 1, s)
    return 100 * rma(dx, adx_len)
