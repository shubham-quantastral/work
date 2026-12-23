"""Static quarterly volume profile: POC / VAH / VAL from 5-min bars."""
import numpy as np
import pandas as pd

import config

N_BINS = config.PROFILE_N_BINS
VALUE_AREA_PCT = config.PROFILE_VALUE_AREA_PCT


def _quarter_period(ts: pd.Timestamp) -> pd.Period:
    return pd.Period(ts, freq="Q")


def compute_profile(df_5min_quarter: pd.DataFrame) -> dict | None:
    """Compute POC/VAH/VAL/width for one quarter's worth of 5-min bars.

    Returns None if there isn't enough data to build a meaningful profile.
    """
    if df_5min_quarter.empty or len(df_5min_quarter) < N_BINS:
        return None

    lo = df_5min_quarter["low"].min()
    hi = df_5min_quarter["high"].max()
    if not np.isfinite(lo) or not np.isfinite(hi) or hi <= lo:
        return None

    tp = (df_5min_quarter["high"] + df_5min_quarter["low"] + df_5min_quarter["close"]) / 3.0
    volume = df_5min_quarter["volume"].fillna(0.0)

    edges = np.linspace(lo, hi, N_BINS + 1)
    bin_idx = np.clip(np.digitize(tp.values, edges[1:-1], right=False), 0, N_BINS - 1)

    bin_volume = np.zeros(N_BINS)
    np.add.at(bin_volume, bin_idx, volume.values)

    total_volume = bin_volume.sum()
    if total_volume <= 0:
        return None

    poc_idx = int(np.argmax(bin_volume))
    poc_price = (edges[poc_idx] + edges[poc_idx + 1]) / 2.0

    lower_idx, upper_idx = poc_idx, poc_idx
    included_volume = bin_volume[poc_idx]
    target = VALUE_AREA_PCT * total_volume

    while included_volume < target and (lower_idx > 0 or upper_idx < N_BINS - 1):
        vol_below = bin_volume[lower_idx - 1] if lower_idx > 0 else -1
        vol_above = bin_volume[upper_idx + 1] if upper_idx < N_BINS - 1 else -1
        if vol_above >= vol_below:
            upper_idx += 1
            included_volume += bin_volume[upper_idx]
        else:
            lower_idx -= 1
            included_volume += bin_volume[lower_idx]

    vah = edges[upper_idx + 1]
    val = edges[lower_idx]
    width = (vah - val) / poc_price if poc_price else np.nan

    return {
        "poc": poc_price,
        "vah": vah,
        "val": val,
        "width": width,
        "total_volume": total_volume,
    }


def build_quarterly_profiles(df_5min: pd.DataFrame) -> pd.DataFrame:
    """One profile per calendar quarter present in the data.

    Returns a DataFrame indexed by quarter Period, columns: poc, vah, val, width, total_volume.
    """
    if df_5min.empty:
        return pd.DataFrame(columns=["poc", "vah", "val", "width", "total_volume"])

    quarters = df_5min.index.to_period("Q")
    records = {}
    for q in sorted(quarters.unique()):
        q_df = df_5min[quarters == q]
        profile = compute_profile(q_df)
        if profile is not None:
            records[q] = profile

    if not records:
        return pd.DataFrame(columns=["poc", "vah", "val", "width", "total_volume"])

    return pd.DataFrame.from_dict(records, orient="index").sort_index()


def build_live_profile_series(profiles: pd.DataFrame) -> pd.DataFrame:
    """Shift profiles forward by one quarter: quarter Q trades on the profile computed
    from quarter Q-1 (static for the whole live quarter, no look-ahead)."""
    if profiles.empty:
        return profiles
    live = profiles.copy()
    live.index = live.index + 1
    live = live.rename(columns={c: c for c in live.columns})
    return live
