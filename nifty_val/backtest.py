"""NIFTY VAL-Reclaim 15-min breakout, 2 intraday + 2 overnight lots.

Implements 'NIFTY VAL-Reclaim 2+2 — Developer Spec.pdf' sections 1-6 and compares
the result with the 46 reference trades (reference_trades.csv, section 8).

  python backtest.py                 # run + compare with reference
  python backtest.py --cost-mult 2   # 2x-cost run
"""
from __future__ import annotations

import argparse
import math
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd

import config as C


def hm(s: str) -> int:
    h, m = s.split(":")
    return int(h) * 60 + int(m)


SESS_LO, SESS_HI = hm(C.SESSION[0]), hm(C.SESSION[1])


# ======================================================================= 1. data
def load_futures() -> pd.DataFrame:
    files = sorted(C.FUT_DIR.glob("continuous_futures_*.parquet.gz"))
    f = pd.concat([pd.read_parquet(p, columns=["datetime", "open", "high", "low", "close", "volume", "expiry_date"])
                   for p in files], ignore_index=True)
    f["ts"] = pd.to_datetime(f["datetime"])
    if f["ts"].dt.tz is not None:
        f["ts"] = f["ts"].dt.tz_convert("Asia/Kolkata").dt.tz_localize(None)
    f["mins"] = f["ts"].dt.hour * 60 + f["ts"].dt.minute
    f = f[(f["mins"] >= SESS_LO) & (f["mins"] <= SESS_HI)]
    f = f.sort_values("ts", kind="stable").drop_duplicates("ts", keep="first")
    f["date"] = f["ts"].dt.normalize()
    n = f.groupby("date")["ts"].transform("size")
    f = f[n >= C.MIN_BARS_PER_DAY].reset_index(drop=True)
    # carry adjustment: dte = calendar days from bar's date to contract expiry (>= 0)
    dte = (pd.to_datetime(f["expiry_date"]).dt.normalize() - f["date"]).dt.days.clip(lower=0)
    k = 1 + C.CARRY_RATE * dte / 365
    for c in ("open", "high", "low", "close"):
        f[c] = f[c] / k
    f["tp"] = (f["high"] + f["low"] + f["close"]) / 3
    f["volume"] = f["volume"].astype(float)
    return f[["ts", "date", "mins", "open", "high", "low", "close", "volume", "tp"]]


# ===================================================================== 2. levels
def volume_profile(price: np.ndarray, vol: np.ndarray):
    ok = np.isfinite(price) & np.isfinite(vol)
    price, vol = price[ok], vol[ok]
    if len(price) < C.MIN_PERIOD_BARS:
        return None
    b = C.BIN_FRAC * float(np.median(price))
    lo = math.floor(price.min() / b) * b
    idx = np.floor((price - lo) / b).astype(int)
    hist = np.bincount(idx, weights=vol)
    n = len(hist)
    poc = int(np.argmax(hist))                       # first max on ties
    centre = lambda x: lo + (x + 0.5) * b
    i = j = poc
    inc, tot = hist[poc], hist.sum()
    while inc < C.VALUE_AREA * tot:
        up = hist[j + 1] if j + 1 < n else -1.0
        dn = hist[i - 1] if i - 1 >= 0 else -1.0
        if up < 0 and dn < 0:
            break
        if up >= dn:
            j += 1
            inc += up
        else:
            i -= 1
            inc += dn
    return {"poc": centre(poc), "vah": centre(j) + b / 2, "val": centre(i) - b / 2}


def prev_period_levels(f: pd.DataFrame, key: pd.Series) -> pd.DataFrame:
    """For each bar: levels of the latest period with a profile whose start < this bar's period start."""
    prof = {}
    for k, g in f.groupby(key, sort=True):
        p = volume_profile(g["tp"].to_numpy(), g["volume"].to_numpy())
        if p:
            prof[k] = p
    keys = sorted(prof)
    table = pd.DataFrame([prof[k] for k in keys], index=pd.DatetimeIndex(keys))
    uniq = pd.DatetimeIndex(sorted(key.unique()))
    pos = np.searchsorted(table.index.values, uniq.values, side="left") - 1   # strictly before
    prev = pd.DataFrame(np.where(pos[:, None] >= 0, table.to_numpy()[np.clip(pos, 0, None)], np.nan),
                        index=uniq, columns=table.columns)
    return prev.reindex(key.values).reset_index(drop=True), table


def build_features(f: pd.DataFrame):
    f = f.copy()
    f["week"] = f["date"] - pd.to_timedelta(f["date"].dt.day_of_week, unit="D")
    f["quarter"] = f["date"].dt.to_period("Q").dt.start_time
    pw, wk_tab = prev_period_levels(f, f["week"])
    pq, q_tab = prev_period_levels(f, f["quarter"])
    for c in ("poc", "vah", "val"):
        f[f"pw_{c}"] = pw[c].to_numpy()
        f[f"pq_{c}"] = pq[c].to_numpy()

    daily = f.groupby("date")["close"].last()
    sma = daily.rolling(C.SMA_DAYS, min_periods=C.SMA_DAYS).mean()
    f["pd_close"] = f["date"].map(daily.shift(1))
    f["pd_sma"] = f["date"].map(sma.shift(1))

    f["wk_low"] = f.groupby("week")["low"].cummin()
    f["wk_high"] = f.groupby("week")["high"].cummax()

    # 15-min candles; "completed at i" = candle's last bar index < i
    f["bucket"] = (f["mins"] - SESS_LO) // C.CANDLE_MIN
    cid = f.groupby(["date", "bucket"], sort=True).ngroup().to_numpy()
    f["cid"] = cid
    cand = f.groupby("cid").agg(last=("cid", lambda s: s.index.max()), hi=("high", "max"), lo=("low", "min"))
    hi4c = cand["hi"].rolling(C.N_CANDLES, min_periods=C.N_CANDLES).max().to_numpy()
    lo4c = cand["lo"].rolling(C.N_CANDLES, min_periods=C.N_CANDLES).min().to_numpy()
    ncomp = np.searchsorted(cand["last"].to_numpy(), np.arange(len(f)), side="left")  # #candles with last < i
    valid = ncomp >= C.N_CANDLES
    last_c = np.clip(ncomp - 1, 0, None)
    f["hi4"] = np.where(valid, hi4c[last_c], np.nan)
    f["lo4"] = np.where(valid, lo4c[last_c], np.nan)
    return f.reset_index(drop=True), wk_tab, q_tab


# ==================================================================== options
FILE_PREFIX = "nifty_data_"


def expiries() -> list[date]:
    return sorted(date.fromisoformat(p.stem[len(FILE_PREFIX):]) for p in C.CHAIN_DIR.glob(f"{FILE_PREFIX}*.parquet"))


_CHAIN: dict = {}
_GRID: dict = {}


def chain(exp: date) -> pd.DataFrame:
    if exp not in _CHAIN:
        df = pd.read_parquet(C.CHAIN_DIR / f"{FILE_PREFIX}{exp.isoformat()}.parquet",
                             columns=["timestamp", "close", "strike", "type"])
        ts = df["timestamp"]
        if ts.dt.tz is not None:
            ts = ts.dt.tz_convert("Asia/Kolkata").dt.tz_localize(None)
        df["timestamp"] = ts
        df["date"] = ts.dt.normalize()
        _CHAIN[exp] = df
    return _CHAIN[exp]


def day_grid(exp: date, d: pd.Timestamp):
    """(ce, pe, fwd) on the 09:15-15:29 minute grid of day d, closes forward-filled within the day."""
    key = (exp, d)
    if key not in _GRID:
        df = chain(exp)
        day = df[df["date"] == d]
        grid = pd.date_range(d + pd.Timedelta(minutes=SESS_LO), d + pd.Timedelta(minutes=SESS_HI), freq="1min")
        piv = lambda t: (day[day["type"] == t].pivot_table(index="timestamp", columns="strike", values="close", aggfunc="last")
                         .reindex(grid).ffill())
        ce, pe = piv("CE"), piv("PE")
        ks = ce.columns.intersection(pe.columns)
        if len(ks):
            diff = (ce[ks] - pe[ks]).to_numpy()
            absd = np.where(np.isnan(diff), np.inf, np.abs(diff))
            jj = absd.argmin(axis=1)
            r = np.arange(len(grid))
            fwd = np.where(np.isfinite(absd[r, jj]), ks.to_numpy()[jj] + diff[r, jj], np.nan)
        else:
            fwd = np.full(len(grid), np.nan)
        _GRID[key] = (ce, pe, pd.Series(fwd, index=grid))
    return _GRID[key]


def forward_at(exp: date, t: pd.Timestamp) -> float:
    _, _, fwd = day_grid(exp, t.normalize())
    s = fwd[fwd.index >= t].dropna()
    return float(s.iloc[0]) if len(s) else np.nan


def option_price(exp: date, strike: float, typ: str, t: pd.Timestamp):
    """Close at the first minute >= t with a positive price, at most FILL_LOOKAHEAD minutes ahead."""
    ce, pe, _ = day_grid(exp, t.normalize())
    tab = ce if typ == "CE" else pe
    if strike not in tab.columns:
        return np.nan, None
    s = tab[strike]
    s = s[(s.index >= t) & (s.index <= t + pd.Timedelta(minutes=C.FILL_LOOKAHEAD))]
    s = s[s > 0]
    return (float(s.iloc[0]), s.index[0]) if len(s) else (np.nan, None)


def fee(p: float) -> float:
    base = max(0.05, 0.0025 * p) if p >= 50 else max(0.05, 0.01 * p)
    return base * C.COST_MULT


# ================================================================== 3-5. engine
def run(f: pd.DataFrame) -> pd.DataFrame:
    ts = f["ts"].to_numpy()
    days = f["date"].to_numpy()
    mins = f["mins"].to_numpy()
    close = f["close"].to_numpy()
    hi4, lo4 = f["hi4"].to_numpy(), f["lo4"].to_numpy()
    n = len(f)
    exps = expiries()
    trading_days = pd.DatetimeIndex(np.unique(days))
    day_first = pd.Series(np.arange(n), index=days).groupby(level=0).first()

    def bar_at(day, minute):
        """index of the last bar on `day` with mins <= minute."""
        lo = day_first[day]
        hi = lo
        while hi + 1 < n and days[hi + 1] == day:
            hi += 1
        seg = mins[lo:hi + 1]
        k = np.searchsorted(seg, minute, side="right") - 1
        return lo + max(k, 0)

    c_prev = np.r_[np.nan, close[:-1]]
    long_sig = ((f["pd_close"] > f["pd_sma"]) & (f["close"] > f["pq_vah"]) & (f["wk_low"] < f["pw_val"])
                & (f["pw_val"] < f["close"]) & (f["close"] < f["pw_poc"])
                & (f["close"] > f["hi4"]) & (c_prev <= hi4)).to_numpy()
    short_sig = ((f["pd_close"] < f["pd_sma"]) & (f["close"] < f["pq_val"]) & (f["wk_high"] > f["pw_vah"])
                 & (f["pw_poc"] < f["close"]) & (f["close"] < f["pw_vah"])
                 & (f["close"] < f["lo4"]) & (c_prev >= lo4)).to_numpy()
    in_win = (mins >= hm(C.ENTRY_FROM)) & (mins <= hm(C.ENTRY_TO))
    in_test = (days >= np.datetime64(C.START)) & (days <= np.datetime64(C.END))
    cand = np.flatnonzero((long_sig | short_sig) & in_win & in_test)

    trades = []
    nxt = 0
    for i in cand:
        if i < nxt or i + 1 >= n:
            continue
        side = 1 if long_sig[i] else -1
        j = i + 1
        e = close[j]
        stop = lo4[i] if side == 1 else hi4[i]
        R = (e - stop) * side
        if R <= 0:
            continue
        entry_day = pd.Timestamp(days[j])
        exp = next((x for x in exps if (x - entry_day.date()).days >= C.MIN_EXPIRY_DAYS), None)
        eod = bar_at(days[j], hm(C.EOD_TIME))
        if exp is None:
            break
        before = trading_days[trading_days < pd.Timestamp(exp)]
        tstop = bar_at(before[-1].to_datetime64(), hm(C.EOD_TIME))

        open_a = open_b = True
        ex_a = ex_b = None
        k = j
        while (open_a or open_b) and k <= tstop and k < n:
            x = close[k]
            if (x - stop) * side <= 0:
                if open_a:
                    ex_a, open_a = (k + 1, "stop"), False
                if open_b:
                    ex_b, open_b = (k + 1, "stop"), False
                break
            if open_a:
                if (x - e) * side >= C.TARGET_R * R:
                    ex_a, open_a = (k + 1, "2R-id"), False
                elif k >= eod:
                    ex_a, open_a = (k, "eod"), False
            if open_b and (x - e) * side >= C.TARGET_R * R:
                ex_b, open_b = (k + 1, "2R"), False
            if (open_a or open_b) and k == tstop:
                if open_a:
                    ex_a, open_a = (k, "time"), False
                if open_b:
                    ex_b, open_b = (k, "time"), False
            k += 1
        ex_a = (min(ex_a[0], n - 1), ex_a[1]) if ex_a else (min(k, n - 1), "open")
        ex_b = (min(ex_b[0], n - 1), ex_b[1]) if ex_b else (min(k, n - 1), "open")
        nxt = max(ex_a[0], ex_b[0]) + 1

        # ---- options
        t_entry = pd.Timestamp(ts[j])
        F = forward_at(exp, t_entry)
        typ = "CE" if side == 1 else "PE"
        K = round(F / C.STRIKE_STEP) * C.STRIKE_STEP if np.isfinite(F) else np.nan
        p_in, _ = option_price(exp, K, typ, t_entry) if np.isfinite(K) else (np.nan, None)
        rec = dict(signal=pd.Timestamp(ts[i]), side="LONG" if side == 1 else "SHORT", entry_time=t_entry,
                   expiry=exp, entry_idx=e, stop=stop, R=R, target=e + side * C.TARGET_R * R,
                   pd_close=f.at[i, "pd_close"], pd_sma=f.at[i, "pd_sma"], pq_vah=f.at[i, "pq_vah"],
                   pq_val=f.at[i, "pq_val"], pw_val=f.at[i, "pw_val"], pw_poc=f.at[i, "pw_poc"],
                   pw_vah=f.at[i, "pw_vah"], wk_low=f.at[i, "wk_low"], wk_high=f.at[i, "wk_high"],
                   trigger=hi4[i] if side == 1 else lo4[i], fwd=F, strike=K, opt=typ, entry_px=p_in)
        pnl, ok = 0.0, np.isfinite(p_in)
        for g, (kx, reason), lots in (("a", ex_a, C.LOTS_A), ("b", ex_b, C.LOTS_B)):
            t_x = pd.Timestamp(ts[kx])
            p_x, _ = option_price(exp, K, typ, t_x) if np.isfinite(K) else (np.nan, None)
            gp = lots * ((p_x - p_in) - fee(p_in) - fee(p_x)) * C.LOT_SIZE
            ok &= bool(np.isfinite(p_x))
            rec.update({f"{g}_exit": t_x, f"{g}_reason": reason, f"{g}_index": close[kx], f"{g}_px": p_x, f"{g}_pnl": gp,
                        f"{g}_cost": lots * (fee(p_in) + fee(p_x)) * C.LOT_SIZE})
            pnl += gp if np.isfinite(gp) else 0.0
        rec["priced"] = ok
        rec["pnl"] = pnl if ok else np.nan
        trades.append(rec)
    return pd.DataFrame(trades)


# ================================================================= reporting
def stats(t: pd.DataFrame) -> str:
    p = t.dropna(subset=["pnl"])
    pnl = p["pnl"]
    eq = pnl.cumsum()
    dd = eq - eq.cummax().clip(lower=0)
    wins, losses = pnl[pnl > 0], pnl[pnl <= 0]
    streak = lambda m: max((len(list(g)) for v, g in __import__("itertools").groupby(m) if v), default=0)
    lines = [
        f"trades {len(p)} (signals {len(t)}, unpriced {len(t) - len(p)})",
        f"total  ₹{pnl.sum():,.0f}",
        f"win%   {100 * len(wins) / max(len(p), 1):.1f}",
        f"avg win ₹{wins.mean():,.0f} / avg loss ₹{losses.mean():,.0f}",
        f"MDD    ₹{dd.min():,.0f}",
        f"max win/loss streak {streak(pnl > 0)}/{streak(pnl <= 0)}",
    ]
    return "\n".join(lines)


def monthly(t: pd.DataFrame) -> pd.DataFrame:
    p = t.dropna(subset=["pnl"]).copy()
    p["month"] = p["signal"].dt.to_period("M")
    g = p.groupby("month")
    m = pd.DataFrame({
        "trades": g.size(), "wins": g["pnl"].apply(lambda s: (s > 0).sum()),
        "long_n": g["side"].apply(lambda s: (s == "LONG").sum()),
        "long_pnl": g.apply(lambda d: d.loc[d.side == "LONG", "pnl"].sum()),
        "short_n": g["side"].apply(lambda s: (s == "SHORT").sum()),
        "short_pnl": g.apply(lambda d: d.loc[d.side == "SHORT", "pnl"].sum()),
        "total": g["pnl"].sum()})
    m = m.reindex(pd.period_range(C.START, C.END, freq="M"), fill_value=0)
    m["running"] = m["total"].cumsum()
    return m


def compare(t: pd.DataFrame) -> pd.DataFrame:
    ref = pd.read_csv(C.REFERENCE_CSV, parse_dates=["signal", "a_exit", "b_exit"])
    mine = t.copy()
    m = ref.merge(mine, on="signal", how="outer", suffixes=("_ref", ""), indicator=True)
    m["status"] = m["_merge"].map({"both": "match", "left_only": "MISSING", "right_only": "EXTRA"})
    m["exit_match"] = ((m["a_exit_ref"] == m["a_exit"]) & (m["b_exit_ref"] == m["b_exit"])
                       & (m["a_reason_ref"] == m["a_reason"]) & (m["b_reason_ref"] == m["b_reason"]))
    m["pnl_diff"] = m["pnl"] - m["pnl_ref"]
    cols = ["signal", "status", "side", "side_ref", "strike", "strike_ref", "entry_px", "entry_px_ref",
            "a_exit", "a_exit_ref", "a_reason", "a_reason_ref", "b_exit", "b_exit_ref", "b_reason", "b_reason_ref",
            "exit_match", "pnl", "pnl_ref", "pnl_diff"]
    return m[cols].sort_values("signal")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cost-mult", type=float, default=C.COST_MULT)
    a = ap.parse_args()
    C.COST_MULT = a.cost_mult
    print("loading futures ...", flush=True)
    f = load_futures()
    print(f"  {len(f):,} bars, {f['date'].nunique()} days {f['date'].min():%Y-%m-%d} -> {f['date'].max():%Y-%m-%d}")
    f, wk, q = build_features(f)
    print("running ...", flush=True)
    t = run(f)
    C.RESULTS_DIR.mkdir(exist_ok=True)
    sfx = "" if C.COST_MULT == 1 else f"_cost{C.COST_MULT:g}x"
    t.to_csv(C.RESULTS_DIR / f"trades{sfx}.csv", index=False)
    wk.to_csv(C.RESULTS_DIR / "weekly_levels.csv", index_label="week")
    q.to_csv(C.RESULTS_DIR / "quarterly_levels.csv", index_label="quarter")
    mo = monthly(t)
    mo.to_csv(C.RESULTS_DIR / f"monthly{sfx}.csv", index_label="month")
    s = stats(t)
    print("\n" + s)
    print("\n" + mo.round(0).to_string())
    if C.COST_MULT == 1 and C.REFERENCE_CSV.exists():
        cmp = compare(t)
        cmp.to_csv(C.RESULTS_DIR / "compare_reference.csv", index=False)
        both = cmp[cmp.status == "match"]
        print("\n=== vs reference (spec section 8) ===")
        print(f"signals matched {len(both)}/46 · missing {(cmp.status == 'MISSING').sum()} · extra {(cmp.status == 'EXTRA').sum()}")
        print(f"exit times+reasons match {both.exit_match.sum()}/{len(both)} · "
              f"P&L within ₹50: {(both.pnl_diff.abs() <= 50).sum()}/{len(both)}")
        print(f"total mine ₹{cmp.pnl.sum():,.0f} vs ref ₹{cmp.pnl_ref.sum():,.0f}")
        bad = cmp[(cmp.status != "match") | ~cmp.exit_match | (cmp.pnl_diff.abs() > 50)]
        if len(bad):
            print("\nmismatches:")
            print(bad[["signal", "status", "side", "side_ref", "a_reason", "a_reason_ref", "b_exit", "b_exit_ref",
                       "pnl", "pnl_ref"]].to_string(index=False))
    (C.RESULTS_DIR / f"summary{sfx}.txt").write_text(s + "\n\n" + mo.round(0).to_string() + "\n")
    from report_pdf import write_pdf
    write_pdf(t, f, C.RESULTS_DIR / f"backtest{sfx}.pdf")


if __name__ == "__main__":
    main()
