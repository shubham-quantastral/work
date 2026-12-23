"""Volume-profile value area -- POC / VAH / VAL (spec section 3).

Adapted to daily bars: each bar contributes its whole daily volume at its
daily typical price (H+L+C)/3.
"""
import numpy as np

import config


def compute_value_area(high, low, close, volume,
                       bins=None, value_area_pct=None):
    """
    Parameters
    ----------
    high, low, close, volume : 1-D array-likes for one trailing window
        (already sliced to PROFILE_WINDOW_DAYS bars).

    Returns
    -------
    dict with poc, vah, val, bin_edges, bin_volume, total_volume -- or None
    if the window is degenerate (no volume / flat price).
    """
    bins = bins or config.HIST_BINS
    value_area_pct = value_area_pct or config.VALUE_AREA_PCT

    high = np.asarray(high, dtype=float)
    low = np.asarray(low, dtype=float)
    close = np.asarray(close, dtype=float)
    volume = np.asarray(volume, dtype=float)

    ok = np.isfinite(high) & np.isfinite(low) & np.isfinite(close) & np.isfinite(volume)
    high, low, close, volume = high[ok], low[ok], close[ok], volume[ok]
    if len(high) == 0 or volume.sum() <= 0:
        return None

    lo, hi = float(low.min()), float(high.max())
    if not np.isfinite(lo) or not np.isfinite(hi) or hi <= lo:
        return None

    edges = np.linspace(lo, hi, bins + 1)
    centers = 0.5 * (edges[:-1] + edges[1:])

    typical = (high + low + close) / 3.0
    # rightmost edge inclusive
    idx = np.clip(np.digitize(typical, edges) - 1, 0, bins - 1)

    bin_vol = np.zeros(bins)
    np.add.at(bin_vol, idx, volume)
    total = bin_vol.sum()
    if total <= 0:
        return None

    # POC = centre price of the heaviest bin
    poc_bin = int(np.argmax(bin_vol))
    poc = float(centers[poc_bin])

    # Grow the value area outward from the POC bin, always absorbing the heavier
    # of the two neighbouring bins, until >= value_area_pct of total volume.
    lower = upper = poc_bin
    enclosed = bin_vol[poc_bin]
    target = value_area_pct * total
    while enclosed < target and (lower > 0 or upper < bins - 1):
        vol_below = bin_vol[lower - 1] if lower > 0 else -1.0
        vol_above = bin_vol[upper + 1] if upper < bins - 1 else -1.0
        if vol_above >= vol_below:
            upper += 1
            enclosed += bin_vol[upper]
        else:
            lower -= 1
            enclosed += bin_vol[lower]

    val = float(edges[lower])       # lower price edge of the enclosed region
    vah = float(edges[upper + 1])   # upper price edge of the enclosed region

    return {
        "poc": poc,
        "vah": vah,
        "val": val,
        "enclosed_pct": float(enclosed / total),
        "total_volume": float(total),
        "bin_edges": edges,
        "bin_volume": bin_vol,
    }
