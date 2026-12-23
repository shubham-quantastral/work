"""
Signal generation for Rich & Quiet Strategy B.

For every trading day in [START_DATE, END_DATE]:
  - Computes Q1 (vega gate), Q2 (gamma gate), Q3 (CPR bias + strikes)
  - Emits one row per day whether or not a trade is taken

Output CSV columns (one row per trading day):
  signal_date, entry_date, expiry_date, spot,
  atm_iv_pct, rv20_pct, rv5_pct, vrp_pct, iv_rank,
  q1_pass, q2_pass, trade_signal,
  pw_high, pw_low, pw_close, PP, TC, BC, S1, R1, bias,
  spread_type, short_strike, hedge_strike,
  call_short_strike, call_hedge_strike, width
"""

import numpy as np
import pandas as pd

import config
import data as D
import vol_features as vf
import cpr as cpr_mod
from logger import log

S3_CHAIN_PATH = f"s3://{config.S3_BUCKET}/{config.S3_CHAINS}"


def build_atm_iv_history(expiries: list, lookback_start: pd.Timestamp) -> pd.Series:
    """
    Pre-build a daily ATM-IV series from all chain files starting from
    lookback_start. Uses load_chain_nocache so each file is loaded, processed,
    and immediately discarded — keeps memory flat regardless of chain count.
    """
    iv_map: dict = {}
    relevant = [e for e in expiries if pd.Timestamp(e) >= lookback_start]
    total = len(relevant)
    skipped_files = []
    skipped_dates = []

    for i, exp in enumerate(relevant, 1):
        fname = f"Chain_{exp.strftime('%Y%m%d')}.parquet"
        print(f"    IV history [{i}/{total}] {fname}", end="\r")

        try:
            chain = D.load_chain_nocache(exp)
        except Exception as e:
            log.warning("CHAIN_LOAD_FAIL  file=%s/%s  reason=%s", S3_CHAIN_PATH, fname, e)
            skipped_files.append(fname)
            continue

        dates_in_file = chain["DATETIME"].dt.date.unique()
        for dt in dates_in_file:
            ts = pd.Timestamp(dt)
            if ts in iv_map:
                continue

            # Only use this chain if its expiry is 2-8 DTE from the signal date
            dte = (exp.date() - dt).days
            if not (config.DTE_MIN <= dte <= config.DTE_MAX + 3):
                log.debug("DTE_SKIP  file=%s  date=%s  dte=%d  (outside 2-8 DTE window)",
                          fname, dt, dte)
                continue

            snap = D.eod_snapshot(chain, ts)
            if snap.empty:
                log.debug("EOD_SNAP_EMPTY   file=%s  date=%s", fname, dt)
                skipped_dates.append((fname, str(dt), "eod_snapshot_empty"))
                continue

            spot = float(snap["UNDERLYING_PRICE"].iloc[0])
            iv = vf.atm_iv(snap, spot)

            if iv is None:
                log.debug("ATM_IV_NONE      file=%s  date=%s  spot=%.2f  "
                          "rows=%d  strike_nulls=%d  call_iv_zeros=%d  put_iv_zeros=%d",
                          fname, dt, spot, len(snap),
                          snap["STRIKE_PRICE"].isna().sum(),
                          (snap["CALL_IV"] <= 0).sum(),
                          (snap["PUT_IV"] <= 0).sum())
                skipped_dates.append((fname, str(dt), "atm_iv_none"))
                continue

            iv_map[ts] = iv

        del chain

    print()  # newline after \r progress

    if skipped_files:
        log.warning("IV_HISTORY: %d chain file(s) failed to load: %s",
                    len(skipped_files), skipped_files)
    if skipped_dates:
        log.info("IV_HISTORY: %d date(s) skipped (no valid ATM IV) — see run.log for details",
                 len(skipped_dates))

    log.info("IV_HISTORY: built %d daily ATM-IV points from %d files", len(iv_map), total)

    series = pd.Series(iv_map).sort_index()
    series.index = pd.to_datetime(series.index)
    return series


def build_signals(
    daily_df: pd.DataFrame,
    expiries: list,
    atm_iv_history: pd.Series,
) -> pd.DataFrame:
    """
    Main signal loop. Returns a DataFrame with one row per trading date
    in [START_DATE, END_DATE].
    """
    # Pre-compute rolling indicators on the full daily series
    rv20      = vf.compute_rv(daily_df["close"], config.RV_LONG)
    rv5       = vf.compute_rv(daily_df["close"], config.RV_SHORT)
    ma50      = daily_df["close"].rolling(config.TREND_MA).mean()
    ma50_diff = ma50.diff(5)                    # 5-day slope of 50-DMA

    weekly_df = cpr_mod.weekly_ohlc(daily_df)   # weekly OHLCV for CPR

    trading_dates = daily_df.loc[config.START_DATE:config.END_DATE].index
    records = []

    for sig_date in trading_dates:
        # ── next trading day = entry date ────────────────────────────────────
        future = daily_df.index[daily_df.index > sig_date]
        if len(future) == 0:
            continue
        entry_date = future[0]

        # ── find 3-DTE chain ─────────────────────────────────────────────────
        exp = D.find_chain_expiry(entry_date, expiries)

        # ── EOD chain snapshot for ATM IV ────────────────────────────────────
        chain_iv = atm_iv_history.get(sig_date, np.nan)
        spot = float(daily_df.loc[sig_date, "close"])

        # ── Q1 values ────────────────────────────────────────────────────────
        rv20_val = float(rv20.get(sig_date, np.nan))
        rv5_val  = float(rv5.get(sig_date, np.nan))
        vrp      = (chain_iv - rv20_val) if (not np.isnan(chain_iv) and not np.isnan(rv20_val)) else np.nan

        iv_hist_to_date = atm_iv_history.loc[:sig_date].dropna()
        rank = vf.iv_rank(chain_iv, iv_hist_to_date) if not np.isnan(chain_iv) else np.nan

        q1 = vf.vega_gate(vrp, rank)
        q2 = vf.gamma_gate(rv5_val, rv20_val)

        # ── Q3 — prior-week CPR ───────────────────────────────────────────────
        prior_weeks = weekly_df[weekly_df.index < sig_date]
        if prior_weeks.empty:
            records.append(_empty_row(sig_date, entry_date, exp, spot,
                                      chain_iv, rv20_val, rv5_val, vrp, rank, q1, q2))
            continue
        pw = prior_weeks.iloc[-1]
        cpr = cpr_mod.compute_cpr(pw["high"], pw["low"], pw["close"])

        ma50_val   = float(ma50.get(sig_date, np.nan))
        slope_val  = float(ma50_diff.get(sig_date, np.nan))
        bias = cpr_mod.directional_bias(
            spot, cpr["TC"], cpr["BC"],
            daily_df.loc[sig_date, "close"], ma50_val, slope_val,
        )
        strikes = cpr_mod.select_strikes(bias, cpr["S1"], cpr["R1"], spot)

        records.append({
            "signal_date":        sig_date.date(),
            "entry_date":         entry_date.date(),
            "expiry_date":        exp.date() if exp else None,
            "spot":               round(spot, 2),
            # Q1
            "atm_iv_pct":         _pct(chain_iv),
            "rv20_pct":           _pct(rv20_val),
            "rv5_pct":            _pct(rv5_val),
            "vrp_pct":            _pct(vrp),
            "iv_rank":            _r2(rank),
            "q1_pass":            q1,
            # Q2
            "q2_pass":            q2,
            # combined signal
            "trade_signal":       q1 and q2 and (exp is not None),
            # Q3 — CPR
            "pw_high":            round(pw["high"], 2),
            "pw_low":             round(pw["low"], 2),
            "pw_close":           round(pw["close"], 2),
            "PP":                 _r2(cpr["PP"]),
            "TC":                 _r2(cpr["TC"]),
            "BC":                 _r2(cpr["BC"]),
            "S1":                 _r2(cpr["S1"]),
            "R1":                 _r2(cpr["R1"]),
            "bias":               bias,
            # strikes
            "spread_type":        strikes["spread_type"],
            "short_strike":       strikes["short_strike"],
            "hedge_strike":       strikes["hedge_strike"],
            "call_short_strike":  strikes["call_short_strike"],
            "call_hedge_strike":  strikes["call_hedge_strike"],
            "width":              strikes["width"],
        })

    return pd.DataFrame(records)


# ── helpers ───────────────────────────────────────────────────────────────────

def _pct(v):
    """Convert decimal vol to % rounded to 4dp, or None if NaN."""
    return round(v * 100, 4) if (v is not None and not np.isnan(v)) else None


def _r2(v):
    return round(v, 2) if (v is not None and not np.isnan(v)) else None


def _empty_row(sig_date, entry_date, exp, spot,
               chain_iv, rv20_val, rv5_val, vrp, rank, q1, q2) -> dict:
    return {
        "signal_date":  sig_date.date(),
        "entry_date":   entry_date.date(),
        "expiry_date":  exp.date() if exp else None,
        "spot":         round(spot, 2),
        "atm_iv_pct":   _pct(chain_iv),
        "rv20_pct":     _pct(rv20_val),
        "rv5_pct":      _pct(rv5_val),
        "vrp_pct":      _pct(vrp),
        "iv_rank":      _r2(rank),
        "q1_pass":      q1,
        "q2_pass":      q2,
        "trade_signal": False,
        "pw_high":      None, "pw_low": None, "pw_close": None,
        "PP": None, "TC": None, "BC": None, "S1": None, "R1": None,
        "bias": None, "spread_type": None,
        "short_strike": None, "hedge_strike": None,
        "call_short_strike": None, "call_hedge_strike": None,
        "width": None,
    }
