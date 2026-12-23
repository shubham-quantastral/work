"""Indicators from ETF Rotation Study.pdf Section 3.2 / 4.5: ratio candles, Supertrend(10,3), monthly POC/VAH/VAL."""
import numpy as np
import pandas as pd

import config


def ratio_candles(r: pd.Series, day: pd.Series) -> pd.DataFrame:
    """Daily OHLC of a 5-min ratio line: open/close = first/last 5-min ratio, high/low = max/min 5-min ratio."""
    g = r.groupby(day)
    return pd.DataFrame({"open": g.first(), "high": g.max(), "low": g.min(), "close": g.last()})


def supertrend(c: pd.DataFrame, n: int = config.ST_PERIOD, f: float = config.ST_FACTOR) -> pd.DataFrame:
    """Supertrend on daily candles (columns high/low/close; NaN rows = not trading yet).

    TR = max(H-L, |H-C_prev|, |L-C_prev|); ATR = Wilder (seeded with the SMA of the first n TRs);
    bands = (H+L)/2 +- f*ATR; upper band only moves down, lower band only moves up (each resets when the
    close crosses it); trend flips when the close crosses the active band.
    Returns DataFrame with 'st' (active band) and 'dir' (+1 up / -1 down), NaN until the ATR is ready,
    plus the intermediates 'tr', 'atr', 'upper_band' / 'lower_band' (final bands).
    """
    out = pd.DataFrame(index=c.index, columns=["st", "dir", "tr", "atr", "upper_band", "lower_band"], dtype=float)
    v = c.dropna(subset=["close"])
    if len(v) <= n:
        return out
    h, l, cl = v["high"].to_numpy(float), v["low"].to_numpy(float), v["close"].to_numpy(float)
    pc = np.r_[np.nan, cl[:-1]]
    tr = np.where(np.isnan(pc), h - l, np.maximum(h - l, np.maximum(np.abs(h - pc), np.abs(l - pc))))
    atr = np.full(len(v), np.nan)
    atr[n - 1] = tr[:n].mean()
    for i in range(n, len(v)):
        atr[i] = (atr[i - 1] * (n - 1) + tr[i]) / n
    hl2 = (h + l) / 2
    bu, bl = hl2 + f * atr, hl2 - f * atr
    st, d = np.full(len(v), np.nan), np.full(len(v), np.nan)
    ub, lb = np.full(len(v), np.nan), np.full(len(v), np.nan)
    fu, fl, dirn = bu[n - 1], bl[n - 1], 1
    st[n - 1], d[n - 1], ub[n - 1], lb[n - 1] = fl, dirn, fu, fl
    for i in range(n, len(v)):
        fu = bu[i] if (bu[i] < fu or cl[i - 1] > fu) else fu
        fl = bl[i] if (bl[i] > fl or cl[i - 1] < fl) else fl
        if dirn == -1 and cl[i] > fu:
            dirn = 1
        elif dirn == 1 and cl[i] < fl:
            dirn = -1
        st[i], d[i] = (fl if dirn == 1 else fu), dirn
        ub[i], lb[i] = fu, fl
    out.loc[v.index, "st"] = st
    out.loc[v.index, "dir"] = d
    out.loc[v.index, "tr"] = tr
    out.loc[v.index, "atr"] = atr
    out.loc[v.index, "upper_band"] = ub
    out.loc[v.index, "lower_band"] = lb
    return out


def value_area(price: np.ndarray, vol: np.ndarray, bins: int = config.VA_BINS, pct: float = config.VA_PCT) -> dict:
    """Volume profile of one month's 5-min ratio closes (60 bins, 70% value area).

    Returns dict(poc, vah, val, poc_bin_low, poc_bin_high, va_volume_pct, bars, volume):
      poc = midpoint of the highest-volume bin, vah = upper edge / val = lower edge of the 70% value area.
    """
    nan = dict(poc=np.nan, vah=np.nan, val=np.nan, poc_bin_low=np.nan, poc_bin_high=np.nan,
               va_volume_pct=np.nan, bars=0, volume=0.0)
    m = ~np.isnan(price) & ~np.isnan(vol)
    price, vol = price[m], vol[m]
    if len(price) == 0 or vol.sum() <= 0:
        return {**nan, "bars": int(len(price)), "volume": float(vol.sum())}
    lo, hi = price.min(), price.max()
    if hi <= lo:
        return dict(poc=hi, vah=hi, val=hi, poc_bin_low=hi, poc_bin_high=hi, va_volume_pct=1.0,
                    bars=int(len(price)), volume=float(vol.sum()))
    edges = np.linspace(lo, hi, bins + 1)
    idx = np.clip(np.searchsorted(edges, price, side="right") - 1, 0, bins - 1)
    prof = np.bincount(idx, weights=vol, minlength=bins)
    p = int(prof.argmax())
    a = b = p
    tot, target = prof[p], pct * prof.sum()
    while tot < target and (a > 0 or b < bins - 1):
        left = prof[a - 1] if a > 0 else -1.0
        right = prof[b + 1] if b < bins - 1 else -1.0
        if right >= left:
            b += 1
            tot += right
        else:
            a -= 1
            tot += left
    return dict(poc=(edges[p] + edges[p + 1]) / 2, vah=edges[b + 1], val=edges[a], poc_bin_low=edges[p],
                poc_bin_high=edges[p + 1], va_volume_pct=tot / prof.sum(), bars=int(len(price)),
                volume=float(vol.sum()))


def value_area_high(price: np.ndarray, vol: np.ndarray, bins: int = config.VA_BINS, pct: float = config.VA_PCT):
    """Value-area high of one month's 5-min ratio closes weighted by volume (60 bins, 70%)."""
    return value_area(price, vol, bins, pct)["vah"]


def monthly_value_area(r: pd.Series, vol: pd.Series) -> pd.DataFrame:
    """One row per calendar month of 5-min data: POC / VAH / VAL etc. ('month' = profile month,
    'applies_to' = the following month, in which these levels are used;
    'va_start_date' / 'va_end_date' = actual date range of bars used)."""
    month = r.index.to_period("M")
    rows = []
    r_arr, v_arr = r.to_numpy(), vol.to_numpy()
    for m, idx in pd.Series(np.arange(len(r)), index=r.index).groupby(month):
        pos = idx.to_numpy()
        rp, vp = r_arr[pos], v_arr[pos]
        va = value_area(rp, vp)
        valid = ~np.isnan(rp) & ~np.isnan(vp)
        if valid.any() and not np.isnan(va["poc"]):
            ts = r.index[pos][valid]
            va_start_date = ts.min().strftime("%Y-%m-%d")
            va_end_date = ts.max().strftime("%Y-%m-%d")
        else:
            va_start_date, va_end_date = None, None
        rows.append(dict(month=m, applies_to=m + 1, va_start_date=va_start_date, va_end_date=va_end_date, **va))
    return pd.DataFrame(rows)


def monthly_levels(va: pd.DataFrame, cal: pd.DatetimeIndex) -> pd.DataFrame:
    """For each session in `cal`: POC / VAH / VAL and data window of the previous calendar month."""
    s = va.set_index("applies_to")[["poc", "vah", "val", "va_start_date", "va_end_date"]]
    per = cal.to_period("M")
    out = pd.DataFrame(
        {c: per.map(lambda p, c=c: s[c].get(p, np.nan)) for c in ["poc", "vah", "val"]},
        index=cal,
        dtype=float,
    )
    for c in ["va_start_date", "va_end_date"]:
        out[c] = per.map(lambda p, c=c: s[c].get(p, None))
    return out


def weekly_value_area(r: pd.Series, vol: pd.Series) -> pd.DataFrame:
    """One row per Mon-Sun week of 5-min data: POC / VAH / VAL of that week's bars (60 bins, 70%).
    'week' = profile week (its Monday), 'applies_to' = the following week, in which these levels are used."""
    wk = r.index.to_period("W-SUN")
    rows = []
    r_arr, v_arr = r.to_numpy(), vol.to_numpy()
    for w, idx in pd.Series(np.arange(len(r)), index=r.index).groupby(wk):
        pos = idx.to_numpy()
        rp, vp = r_arr[pos], v_arr[pos]
        va = value_area(rp, vp)
        valid = ~np.isnan(rp) & ~np.isnan(vp)
        if valid.any() and not np.isnan(va["poc"]):
            ts = r.index[pos][valid]
            start, end = ts.min().strftime("%Y-%m-%d"), ts.max().strftime("%Y-%m-%d")
        else:
            start, end = None, None
        rows.append(dict(week=w, applies_to=w + 1, va_start_date=start, va_end_date=end, **va))
    return pd.DataFrame(rows)


def weekly_levels(va: pd.DataFrame, cal: pd.DatetimeIndex) -> pd.DataFrame:
    """For each session in `cal`: POC / VAH / VAL and data window of the previous Mon-Sun week."""
    s = va.set_index("applies_to")[["poc", "vah", "val", "va_start_date", "va_end_date"]]
    per = cal.to_period("W-SUN")
    out = pd.DataFrame({c: per.map(lambda p, c=c: s[c].get(p, np.nan)) for c in ["poc", "vah", "val"]},
                       index=cal, dtype=float)
    for c in ["va_start_date", "va_end_date"]:
        out[c] = per.map(lambda p, c=c: s[c].get(p, None))
    return out


def monthly_vah(r: pd.Series, vol: pd.Series, cal: pd.DatetimeIndex) -> pd.Series:
    """For each session in `cal`: VAH of the previous calendar month's 5-min ratio closes."""
    return monthly_levels(monthly_value_area(r, vol), cal)["vah"]


def recent_cross(close: pd.Series, level: pd.Series, lookback: int = config.CROSS_LOOKBACK) -> pd.Series:
    """True on day t if, on one of the last `lookback` sessions (t included), the ratio closed above that day's
    monthly VAH after closing at/below the previous session's VAH, and t's close is still above the VAH.
    (Previous day vs its own VAH: a new month's lower VAH can therefore create the cross - e.g. SILVERBEES
    2025-12-01 in the study's worked example 4.1.)"""
    x = (close > level) & (close.shift(1) <= level.shift(1))
    any_x = x.astype(float).rolling(lookback, min_periods=1).max().astype(bool)
    return any_x & (close > level)
