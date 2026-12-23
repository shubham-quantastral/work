"""Momentum Option Buying System — NIFTY & SENSEX backtest.

Rules: "Momentum Option Buying System.pdf"; every parameter is in config.py.

  python backtest.py --sync              # download option chains from S3
  python backtest.py                     # run (builds the forward/lot caches on first run)
  python backtest.py --index NIFTY --start 2025-01-01 --no-hedge
  python backtest.py --rebuild-cache     # after new data / UNDERLYING / PARITY_STRIKES change

How a day is simulated (1-minute clock, option fills at the minute's OPEN):
  * 3-min candles of the option-implied forward, indicators continuous across days.
  * A candle [s, s+3) closes at minute s+3; a signal on it enters at minute s+3.
  * Stops are checked on 1-min option closes (minute m) and filled at m+1.
  * Supertrend exit: candle closing at t against the position -> fill at t.
  * Priority at a minute: stop, then Supertrend, then 15:28 time exit.
  * A new entry on a side needs a signal candle that closes after that side's last exit.
"""
from __future__ import annotations

import argparse
import itertools
from bisect import bisect_left
from dataclasses import asdict, dataclass
from datetime import date

import numpy as np
import pandas as pd
from scipy.special import ndtr

import config as C
import data as D
import indicators as I
from data import hhmm, log, mm_str

LAST_ENTRY, TIME_EXIT = hhmm(C.LAST_ENTRY), hhmm(C.TIME_EXIT)
MIN_PER_YEAR = 365 * 1440
SIDES = ("CALL", "PUT")
OPT_TYPE = {"CALL": "CE", "PUT": "PE"}


# ======================================================================= signals
def build_bars(index: str) -> pd.DataFrame:
    """3-min candles of the underlying with indicators, pivots and raw signals."""
    f = D.load_forward(index)
    f["b"] = (f["mins"] - D.S_OPEN) // C.BAR_MINUTES
    bars = (f.groupby(["date", "b"], sort=True)["price"]
            .agg(open="first", high="max", low="min", close="last").reset_index())
    bars["start"] = D.S_OPEN + C.BAR_MINUTES * bars["b"]
    bars["end"] = bars["start"] + C.BAR_MINUTES
    h, l, c = (bars[x].to_numpy(float) for x in ("high", "low", "close"))

    bars["st_call"], bars["st_call_dir"] = I.supertrend(h, l, c, *C.ST_CALL)
    bars["st_put"], bars["st_put_dir"] = I.supertrend(h, l, c, *C.ST_PUT)
    bars["rsi"] = I.rsi(c, C.RSI_LEN)
    bars["bb_up"], bars["bb_mid"], bars["bb_lo"] = I.bollinger(c, C.BB_LEN, C.BB_STD)
    bars["willr"] = I.williams_r(h, l, c, C.WILLR_LEN)
    bars["adx"] = I.adx(h, l, c, C.ADX_DI_LEN, C.ADX_SMOOTH)

    # traditional daily pivots from the previous full session
    daily = f.groupby("date")["price"].agg(H="max", L="min", Cl="last", n="size")
    full = daily[daily["n"] >= C.MIN_SESSION_MINUTES]
    prev = full[["H", "L", "Cl"]].shift(1)
    P = (prev["H"] + prev["L"] + prev["Cl"]) / 3
    piv = pd.DataFrame({"P": P, "R1": 2 * P - prev["L"], "S1": 2 * P - prev["H"]})
    bars = bars.join(piv, on="date")
    bars["full_session"] = bars["date"].isin(set(full.index))

    warm = np.arange(len(bars)) >= C.WARMUP_BARS
    cl = bars["close"]
    bars["call_sig"] = (warm & bars["full_session"]
                        & (bars["st_call_dir"] == 1) & (cl > bars["st_call"])
                        & (bars["rsi"] > C.CALL_RSI_MIN)
                        & (cl > bars["R1"])
                        & (cl > bars["bb_up"])
                        & (bars["willr"] > C.CALL_WILLR_MIN)
                        & (bars["start"] >= hhmm(C.CALL_FIRST_BAR))
                        & (bars["end"] < LAST_ENTRY))
    bars["put_sig"] = (warm & bars["full_session"]
                       & (cl < bars["bb_lo"])
                       & (bars["rsi"] < C.PUT_RSI_MAX)
                       & (cl < bars["S1"])
                       & (bars["adx"] < C.PUT_ADX_MAX)
                       & (bars["st_put_dir"] == -1) & (cl < bars["st_put"])
                       & (bars["start"] >= hhmm(C.PUT_FIRST_BAR))
                       & (bars["end"] < LAST_ENTRY))
    return bars


def trade_calendar(index: str, days) -> tuple[dict, list]:
    """date -> (trading expiry, DTE) for the days this index may trade; plus skip notes."""
    exps = D.expiries(index)
    cal, notes = {}, []
    for d in days:
        i = bisect_left(exps, d)
        if i == len(exps):
            notes.append({"index": index, "date": d, "note": "no expiry file on/after day"})
            continue
        e = exps[i]
        dte = (e - d).days
        if C.INDICES[index]["trade_days"] == "expiry_only" and dte != 0:
            continue
        if dte > C.MAX_TRADE_DTE:
            notes.append({"index": index, "date": d, "note": f"nearest expiry on file {e} is {dte} days away"})
            continue
        cal[d] = (e, dte)
    return cal, notes


# ======================================================================= options
def b76_price(F, K, T, s, is_call):
    sq = s * np.sqrt(T)
    d1 = (np.log(F / K) + 0.5 * s * s * T) / sq
    d2 = d1 - sq
    return F * ndtr(d1) - K * ndtr(d2) if is_call else K * ndtr(-d2) - F * ndtr(-d1)


def b76_delta(F, K, T, s, is_call):
    d1 = (np.log(F / K) + 0.5 * s * s * T) / (s * np.sqrt(T))
    return ndtr(d1) if is_call else ndtr(d1) - 1


def implied_vol(price, F, K, T, is_call):
    lo, hi = np.full(len(price), 1e-3), np.full(len(price), 10.0)
    for _ in range(60):
        mid = (lo + hi) / 2
        above = b76_price(F, K, T, mid, is_call) > price
        hi, lo = np.where(above, mid, hi), np.where(above, lo, mid)
    iv = (lo + hi) / 2
    intrinsic = np.maximum(F - K, 0) if is_call else np.maximum(K - F, 0)
    iv[(price <= intrinsic) | (iv >= 9.9)] = np.nan
    return iv


def _quoted(book: D.Book, k: int, min_price: float) -> np.ndarray:
    px = book.open[:, k]
    ok = np.isfinite(px) & (px >= min_price)
    if C.REQUIRE_TRADED_BAR:
        ok &= book.volume[:, k] > 0
    return ok


def pick_main(book: D.Book, k: int):
    ok = _quoted(book, k, 0.05)
    if not ok.any():
        return None
    rows = np.flatnonzero(ok)
    j = rows[np.argmin(np.abs(book.open[rows, k] - C.TARGET_PREMIUM))]
    if abs(book.open[j, k] / C.TARGET_PREMIUM - 1) > C.MAX_PREMIUM_DEVIATION:
        return None
    return j


def pick_hedge(books: dict, typ: str, k: int, d: date, exp: date, minute: int):
    """Row of the |delta| ~ HEDGE_DELTA option of type `typ`, and its delta."""
    ce, pe = books["CE"], books["PE"]
    ks, ic, ip = np.intersect1d(ce.strikes, pe.strikes, return_indices=True)
    if len(ks) == 0:
        return None
    F = D.parity_forward(ce.open[ic, k][None, :], pe.open[ip, k][None, :], ks, C.PARITY_STRIKES)[0]
    if not np.isfinite(F):
        return None
    T = max(D.minutes_to_expiry(d, exp, np.array([minute]))[0], 1) / MIN_PER_YEAR
    b = books[typ]
    is_call = typ == "CE"
    otm = b.strikes > F if is_call else b.strikes < F
    rows = np.flatnonzero(_quoted(b, k, C.HEDGE_MIN_PRICE) & otm)
    if not len(rows):
        return None
    K, px = b.strikes[rows], b.open[rows, k]
    with np.errstate(all="ignore"):
        dl = np.abs(b76_delta(F, K, T, implied_vol(px, F, K, T, is_call), is_call))
    good = np.isfinite(dl)
    if not good.any():
        return None
    j = np.argmin(np.abs(dl[good] - C.HEDGE_DELTA))
    return rows[good][j], float(dl[good][j])


def px_at(book: D.Book, row: int, k: int) -> float:
    p = book.open[row, k]
    if np.isfinite(p):
        return float(p)
    c = book.close[row, :k + 1]
    c = c[np.isfinite(c)]
    return float(c[-1]) if len(c) else np.nan


def stop_level(side: str, entry: float, hw: float) -> float:
    if side == "CALL":
        k = max(0, int(np.floor((hw / entry - 1) / C.CALL_TRAIL_STEP + 1e-9))) if C.CALL_TRAIL_STEP else 0
        return entry * (1 - C.CALL_STOP_PCT) + (C.CALL_TRAIL_RAISE or 0) * entry * k
    k = max(0, int(np.floor((hw / entry - 1) / C.PUT_TRAIL_STEP + 1e-9))) if C.PUT_TRAIL_STEP else 0
    return entry * (1 - C.PUT_STOP_PCT) + (C.PUT_TRAIL_RAISE or 0) * entry * k


# ======================================================================= simulation
@dataclass
class Leg:
    index: str
    date: date
    expiry: date
    dte: int
    entry_id: int
    side: str           # CALL / PUT (the signal)
    leg: str            # MAIN / HEDGE
    opt_type: str
    strike: float
    lot_size: int
    qty: int
    signal_bar: str
    entry_min: int
    entry_px: float
    hedge_delta: float = np.nan
    row: int = -1
    hw: float = np.nan
    exit_min: int = -1
    exit_px: float = np.nan
    exit_reason: str = ""


def simulate_day(index, d, exp, dte, day_bars, hedge_on, ids):
    books = D.day_books(index, exp, d)
    if books is None:
        return [], [{"index": index, "date": d, "note": f"no chain rows for expiry {exp}"}]
    lot = D.lot_size(index, d, exp)
    qty = lot * C.LOTS
    sig = {s: dict(zip(day_bars.loc[day_bars[f"{s.lower()}_sig"], "end"],
                       day_bars.loc[day_bars[f"{s.lower()}_sig"], "start"])) for s in SIDES}
    against = {"CALL": dict(zip(day_bars["end"], day_bars["st_call_dir"] == -1)),
               "PUT": dict(zip(day_bars["end"], day_bars["st_put_dir"] == 1))}
    first = min(min(v) for v in sig.values() if v)

    open_ = {s: None for s in SIDES}
    last_exit = {s: -1 for s in SIDES}
    hedges, legs, skips, n_entries = [], [], [], 0

    def close(leg, m, reason):
        k = m - D.S_OPEN
        leg.exit_min, leg.exit_px, leg.exit_reason = m, px_at(books[leg.opt_type], leg.row, k), reason

    for m in range(first, TIME_EXIT + 1):
        k = m - D.S_OPEN
        # ---- exits
        for side in SIDES:
            pos = open_[side]
            if pos is None:
                continue
            reason = None
            if m > pos.entry_min:
                c = books[pos.opt_type].close[pos.row, k - 1]
                if np.isfinite(c):
                    pos.hw = max(pos.hw, c)
                    if c <= stop_level(side, pos.entry_px, pos.hw):
                        reason = "STOP"
                if reason is None and against[side].get(m, False):
                    reason = "TREND"
            if reason is None and m >= TIME_EXIT:
                reason = "TIME"
            if reason:
                close(pos, m, reason)
                last_exit[side], open_[side] = m, None
        if m >= TIME_EXIT:
            for h in hedges:
                close(h, m, "TIME")
            break
        if m >= LAST_ENTRY:
            continue
        # ---- entries
        for side in SIDES:
            if n_entries >= C.MAX_ENTRIES_PER_DAY:
                break
            if open_[side] is not None or m not in sig[side] or m <= last_exit[side]:
                continue
            typ = OPT_TYPE[side]
            row = pick_main(books[typ], k)
            note = dict(index=index, date=d, side=side, minute=mm_str(m))
            if row is None:
                skips.append({**note, "note": "no traded strike near target premium at entry minute"})
                continue
            hedge = None
            if hedge_on:
                htyp = "PE" if typ == "CE" else "CE"
                hedge = pick_hedge(books, htyp, k, d, exp, m)
                if hedge is None:
                    skips.append({**note, "note": "hedge not quotable -> entry skipped"})
                    continue
            eid = next(ids)
            px = float(books[typ].open[row, k])
            main = Leg(index, d, exp, dte, eid, side, "MAIN", typ, float(books[typ].strikes[row]), lot, qty,
                       mm_str(sig[side][m]), m, px, row=row, hw=px)
            legs.append(main)
            open_[side] = main
            n_entries += 1
            if hedge is not None:
                hrow, hdl = hedge
                hpx = float(books[htyp].open[hrow, k])
                h = Leg(index, d, exp, dte, eid, side, "HEDGE", htyp, float(books[htyp].strikes[hrow]), lot, qty,
                        mm_str(sig[side][m]), m, hpx, hedge_delta=hdl, row=hrow, hw=hpx)
                legs.append(h)
                hedges.append(h)
    return legs, skips


# ======================================================================= costs & stats
def apply_costs(legs: pd.DataFrame, slip: float) -> pd.Series:
    """Net P&L per leg after slippage and all statutory charges."""
    buy = legs["entry_px"] * (1 + slip) * legs["qty"]
    sell = legs["exit_px"] * (1 - slip) * legs["qty"]
    brok = 2 * C.BROKERAGE_PER_ORDER
    stt = legs["date"].map(D.stt_rate) * sell
    exch = np.array([D.exch_rate(i, d) for i, d in zip(legs["index"], legs["date"])]) * (buy + sell)
    sebi = C.SEBI_FEE * (buy + sell)
    stamp = C.STAMP_BUY * buy
    gst = C.GST * (brok + exch + sebi)
    return sell - buy - (brok + stt + exch + sebi + stamp + gst)


def entries_table(legs: pd.DataFrame, slip: float) -> pd.DataFrame:
    legs = legs.copy()
    legs["net"] = apply_costs(legs, slip)
    main = legs[legs["leg"] == "MAIN"].set_index("entry_id")
    hedge = legs[legs["leg"] == "HEDGE"].groupby("entry_id")["net"].sum()
    e = main[["index", "side", "date", "expiry", "dte", "signal_bar", "entry_min", "exit_min",
              "exit_reason", "strike", "entry_px", "exit_px", "qty"]].copy()
    e["main_net"] = main["net"]
    e["hedge_net"] = hedge.reindex(e.index).fillna(0.0)
    e["hedged"] = e.index.isin(hedge.index)
    e["net"] = e["main_net"] + e["hedge_net"]
    e["first_bar"] = e["signal_bar"] == C.SESSION_OPEN
    return e.reset_index().sort_values(["date", "exit_min", "entry_id"]).reset_index(drop=True)


def drawdown(daily: pd.Series):
    eq = daily.sort_index().cumsum()
    peak = eq.cummax().clip(lower=0)
    dd = eq - peak
    return eq, dd


def stats(e: pd.DataFrame, col: str, years: float) -> dict:
    x = e[col]
    if len(x) == 0:
        return {"Trades": 0, "/yr": 0.0, "Net": 0.0}
    w, ls_ = x[x > 0], x[x <= 0]
    pf = w.sum() / -ls_.sum() if ls_.sum() < 0 else np.inf
    top3 = x.sort_values(ascending=False).iloc[3:]
    pf3 = top3[top3 > 0].sum() / -top3[top3 <= 0].sum() if top3[top3 <= 0].sum() < 0 else np.nan
    _, dd = drawdown(e.groupby("date")[col].sum())
    return {"Trades": len(x), "/yr": len(x) / years, "Net": x.sum(),
            "Win%": 100 * len(w) / len(x), "AvgWin": w.mean() if len(w) else 0.0,
            "AvgLoss": ls_.mean() if len(ls_) else 0.0, "PF": pf, "PFex3": pf3, "MaxDD": dd.min()}


def cells(e: pd.DataFrame):
    out = []
    for ix in C.TRADE_INDICES:
        for side in SIDES:
            out.append((f"{ix} {side.lower()}", e[(e["index"] == ix) & (e["side"] == side)]))
        out.append((f"{ix} call+put", e[e["index"] == ix]))
    out.append(("ALL", e))
    return out


def rupee(v) -> str:
    if v is None or (isinstance(v, float) and not np.isfinite(v)):
        return "—"
    return f"{'-' if v < 0 else ''}₹{abs(v):,.0f}"


def fmt_table(rows: list[dict]) -> str:
    df = pd.DataFrame(rows)
    for c in df.columns:
        if c in ("Trades",):
            continue
        if df[c].dtype.kind == "f":
            if c in ("/yr", "Win%", "PF", "PFex3"):
                df[c] = df[c].map(lambda v: "—" if not np.isfinite(v) else f"{v:,.2f}" if c.startswith("PF") else f"{v:,.1f}")
            else:
                df[c] = df[c].map(rupee)
    return df.to_string(index=False)


# ======================================================================= report
def report(legs: pd.DataFrame, notes: pd.DataFrame, skips: pd.DataFrame, sessions: list, start, end) -> str:
    years = max((pd.Timestamp(end) - pd.Timestamp(start)).days / 365.25, 1e-9)
    base = entries_table(legs, C.SLIPPAGE)
    hi = entries_table(legs, 0.01)
    base["net_1pct"] = hi.set_index("entry_id").loc[base["entry_id"], "net"].to_numpy()
    base["main_1pct"] = hi.set_index("entry_id").loc[base["entry_id"], "main_net"].to_numpy()
    split = pd.Timestamp(C.SPLIT_DATE).date()
    L = []
    P = L.append
    P("MOMENTUM OPTION BUYING SYSTEM — NIFTY & SENSEX — BACKTEST")
    P(f"window {start} -> {end}  ·  {C.LOTS} lots  ·  premium ≈ ₹{C.TARGET_PREMIUM:.0f}  ·  slippage "
      f"{C.SLIPPAGE:.2%}/side  ·  hedge {C.HEDGE_ENABLED} (0-DTE only={C.HEDGE_0DTE_ONLY}, Δ {C.HEDGE_DELTA})")
    P(f"underlying: option-implied {C.UNDERLYING} (median of {C.PARITY_STRIKES} ATM parity strikes), "
      f"{C.BAR_MINUTES}-min candles")
    P("")

    # ---- 1. cell table
    rows = []
    for name, g in cells(base):
        s = stats(g, "net", years)
        rows.append({"Cell": name, **{k: s.get(k, np.nan) for k in ("Trades", "/yr", "Net")},
                     "Net@1%": g["net_1pct"].sum(),
                     f"To {split:%b-%y}": g.loc[g["date"] < split, "net"].sum(),
                     "After": g.loc[g["date"] >= split, "net"].sum(),
                     **{k: s.get(k, np.nan) for k in ("Win%", "AvgWin", "AvgLoss", "PF", "PFex3", "MaxDD")}})
    P(f"1. RESULTS (net of charges + {C.SLIPPAGE:.2%} slippage/side; one trade = main leg + its hedge)")
    P(fmt_table(rows))
    P("")

    # ---- 2. hedge effect
    rows = []
    for name, g in cells(base):
        _, dd_h = drawdown(g.groupby("date")["net"].sum()) if len(g) else (None, pd.Series([0.0]))
        _, dd_n = drawdown(g.groupby("date")["main_net"].sum()) if len(g) else (None, pd.Series([0.0]))
        rows.append({"Cell": name, "Trades": len(g), "Hedged": int(g["hedged"].sum()) if len(g) else 0,
                     "Net no hedge": g["main_net"].sum(), "Net 0-DTE hedge": g["net"].sum(),
                     "@1% no hedge": g["main_1pct"].sum(), "@1% hedge": g["net_1pct"].sum(),
                     "MDD no hedge": dd_n.min(), "MDD hedge": dd_h.min()})
    P(f"2. EFFECT OF THE 0-DTE HEDGE (hedge legs net {rupee(base['hedge_net'].sum())} on "
      f"{int(base['hedged'].sum())} hedged entries)")
    P(fmt_table(rows))
    nh = len(skips[skips["note"].str.startswith("hedge")]) if len(skips) else 0
    P(f"   'no hedge' = same trades without the hedge legs; {nh} entries were skipped because no hedge was quotable.")
    P("")

    # ---- 3. risk block
    daily = base.groupby("date")["net"].sum()
    eq, dd = drawdown(daily)
    if len(dd):
        trough = dd.idxmin()
        peak_day = eq[:trough][eq[:trough] == eq[:trough].cummax().clip(lower=0)].index
        peak_day = peak_day[-1] if len(peak_day) else trough
        pk = max(eq[:trough].max(), 0)
        rec = eq[trough:][eq[trough:] >= pk].index
        sess = pd.Index(sorted(sessions))
        rec_s = (f"{sess.get_loc(rec[0]) - sess.get_loc(trough)} sessions" if len(rec) else "not recovered")
        x = base["net"]
        sign = np.sign(x.to_numpy())
        streaks = [(k, list(g)) for k, g in itertools.groupby(zip(sign, x), key=lambda t: t[0] > 0)]
        win_st = max((len(g) for k, g in streaks if k), default=0)
        lose = [g for k, g in streaks if not k]
        worst = max(lose, key=len) if lose else []
        P("3. RISK (whole system)")
        P(f"   max drawdown {rupee(dd.min())} ({peak_day} -> {trough}), recovery {rec_s} · "
          f"return/MDD {x.sum() / -dd.min() if dd.min() < 0 else np.inf:.2f} "
          f"(annual {x.sum() / years / -dd.min() if dd.min() < 0 else np.inf:.2f})")
        P(f"   max winning streak {win_st} · max losing streak {len(worst)} ({rupee(sum(v for _, v in worst))}) · "
          f"worst trade {rupee(x.min())} · best trade {rupee(x.max())}")
        P("")

    # ---- 4. monthly
    base["ym"] = pd.to_datetime(base["date"]).dt.to_period("M")
    for title, g in (("Whole system", base),) + tuple((ix, base[base["index"] == ix]) for ix in C.TRADE_INDICES):
        if g.empty:
            continue
        m = g.groupby("ym").agg(net=("net", "sum"), n=("net", "size"))
        cell = pd.Series([f"{v / 1000:+.1f}k({int(c)})" for v, c in zip(m["net"], m["n"])], index=m.index)
        tab = pd.DataFrame({"y": [p.year for p in m.index], "mon": [p.strftime("%b") for p in m.index], "v": cell})
        tab = tab.pivot(index="y", columns="mon", values="v")
        tab = tab.reindex(columns=[c for c in ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep",
                                               "Oct", "Nov", "Dec"] if c in tab.columns]).fillna("")
        pos = (m["net"] > 0).sum()
        P(f"4. MONTHLY P&L — {title}  (₹ thousands (trades)) · positive months {pos}/{len(m)} · "
          f"best {rupee(m['net'].max())} · worst {rupee(m['net'].min())} · avg {rupee(m['net'].mean())}")
        P(tab.to_string())
        P("")

    # ---- 5. slippage ladder
    lad = {}
    for s in C.SLIPPAGE_LADDER:
        es = entries_table(legs, s)
        lad[f"{s:.2%}"] = {name: es.loc[es["entry_id"].isin(g["entry_id"]), "net"].sum() for name, g in cells(base)}
    P("5. SLIPPAGE LADDER (per side)")
    P(pd.DataFrame(lad).map(rupee).to_string())
    P("")

    # ---- 6. by year, first bar
    base["year"] = pd.to_datetime(base["date"]).dt.year
    yr = {}
    fb = {}
    for name, g in cells(base)[:-1]:
        if "+" in name:
            continue
        yr[name] = {y: f"{rupee(v.sum())} ({len(v)})" for y, v in g.groupby("year")["net"]}
        fb[name] = {f"{C.SESSION_OPEN} candle": f"{int(g['first_bar'].sum())} · {rupee(g.loc[g['first_bar'], 'net'].sum())}",
                    "later": f"{int((~g['first_bar']).sum())} · {rupee(g.loc[~g['first_bar'], 'net'].sum())}"}
    P("6. BY YEAR")
    P(pd.DataFrame(yr).T.fillna("—").to_string())
    P("")
    P("7. ENTRY CANDLE: first candle vs later (trades · net)")
    P(pd.DataFrame(fb).T.to_string())
    P("")

    # ---- 8. exits & data notes
    P("8. EXIT REASONS (main legs)")
    P(base.groupby(["index", "side", "exit_reason"]).agg(n=("net", "size"), net=("net", "sum"))
      .assign(net=lambda t: t["net"].map(rupee)).to_string())
    P("")
    big = base.loc[base["net"].idxmax()] if len(base) else None
    if big is not None:
        P(f"Largest winner: {big['date']} · {big['index']} {big['side'].lower()} · strike {big['strike']:.0f} · "
          f"bought {mm_str(big['entry_min'])} at ₹{big['entry_px']:.2f} · sold {mm_str(big['exit_min'])} at "
          f"₹{big['exit_px']:.2f} ({big['exit_reason']}) · qty {big['qty']} · net {rupee(big['net'])}")
    P("")
    P("DATA NOTES")
    if len(notes):
        P(notes.groupby(["index", "note"]).size().to_string() if len(notes) < 5 else
          notes.assign(note=notes["note"].str.replace(r"\d{4}-\d{2}-\d{2}", "<date>", regex=True)
                       .str.replace(r"\d+ days", "N days", regex=True))
          .groupby(["index", "note"]).size().to_string())
    if len(skips):
        P(skips.groupby(["index", "note"]).size().to_string())
    return "\n".join(L), base


def plot_equity(base: pd.DataFrame, path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, (a1, a2) = plt.subplots(2, 1, figsize=(12, 7), sharex=True, gridspec_kw={"height_ratios": [3, 1]})
    for name, g in cells(base):
        if name in ("NIFTY call", "SENSEX call", "ALL") and len(g):
            eq = g.groupby("date")["net"].sum().cumsum()
            a1.plot(pd.to_datetime(eq.index), eq.values, label=f"{name} ({rupee(eq.iloc[-1])})",
                    lw=2 if name == "ALL" else 1.2)
    a1.axhline(0, color="grey", lw=0.6, ls="--")
    a1.set_title("Cumulative net P&L")
    a1.legend()
    a1.grid(alpha=0.3)
    _, dd = drawdown(base.groupby("date")["net"].sum())
    a2.fill_between(pd.to_datetime(dd.index), dd.values, 0, color="firebrick", alpha=0.3, step="post")
    a2.set_title("Drawdown (whole system)")
    a2.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(path, dpi=120)
    plt.close(fig)


def upload_results() -> None:
    import boto3

    s3 = boto3.client("s3")
    for p in C.RESULTS_DIR.iterdir():
        if p.is_file():
            s3.upload_file(str(p), C.S3_BUCKET, C.RESULTS_S3_PREFIX + p.name)
    log(f"results uploaded to s3://{C.S3_BUCKET}/{C.RESULTS_S3_PREFIX}")


# ======================================================================= main
def run(indices, start: date, end: date, hedge: bool = True):
    ids = itertools.count(1)
    all_legs, notes, skips, sig_rows, sessions = [], [], [], [], set()
    for ix in indices:
        bars = build_bars(ix)
        days = sorted(d for d in bars.loc[bars["full_session"], "date"].unique() if start <= d <= end)
        sessions |= set(days)
        cal, n = trade_calendar(ix, days)
        notes += n
        tb = bars[bars["date"].isin(set(cal))]
        sig = tb[tb["call_sig"] | tb["put_sig"]]
        sig_rows.append(sig.assign(index=ix))
        sig_days = sorted(sig["date"].unique())
        log(f"{ix}: {len(days)} sessions, {len(cal)} tradable, {len(sig)} signal candles on {len(sig_days)} days")
        for d in sig_days:
            exp, dte = cal[d]
            hedge_on = hedge and C.HEDGE_ENABLED.get(ix, False) and (dte == 0 or not C.HEDGE_0DTE_ONLY)
            legs, sk = simulate_day(ix, d, exp, dte, bars[bars["date"] == d], hedge_on, ids)
            all_legs += legs
            skips += sk
    legs = pd.DataFrame([asdict(x) for x in all_legs])
    if legs.empty:
        raise SystemExit("no trades")
    legs["entry_time"] = legs["entry_min"].map(mm_str)
    legs["exit_time"] = legs["exit_min"].map(mm_str)
    return legs, pd.DataFrame(notes), pd.DataFrame(skips), pd.concat(sig_rows), sorted(sessions)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sync", action="store_true", help="download option chains from S3 and exit")
    ap.add_argument("--rebuild-cache", action="store_true")
    ap.add_argument("--index", nargs="+", default=C.TRADE_INDICES, choices=list(C.INDICES))
    ap.add_argument("--start", default=C.BACKTEST_START)
    ap.add_argument("--end", default=C.BACKTEST_END)
    ap.add_argument("--no-hedge", action="store_true", help="run without the 0-DTE hedge rule")
    a = ap.parse_args()

    if a.sync:
        D.sync_from_s3(a.index)
        return
    for ix in a.index:
        D.build_cache(ix, rebuild=a.rebuild_cache)
    C.TRADE_INDICES = a.index
    start, end = date.fromisoformat(a.start), date.fromisoformat(a.end)
    legs, notes, skips, sigs, sessions = run(a.index, start, end, hedge=not a.no_hedge)
    text, base = report(legs, notes, skips, sessions, start, end)

    out = C.RESULTS_DIR
    out.mkdir(parents=True, exist_ok=True)
    legs["net"] = apply_costs(legs, C.SLIPPAGE)
    legs.drop(columns=["row"]).to_csv(out / "trades_legs.csv", index=False)
    base.drop(columns=["ym"], errors="ignore").to_csv(out / "trades.csv", index=False)
    base.groupby("date")["net"].sum().cumsum().rename("equity").to_csv(out / "daily_equity.csv")
    sigs.to_csv(out / "signals.csv", index=False)
    pd.concat([notes, skips]).to_csv(out / "data_notes.csv", index=False)
    (out / "summary.txt").write_text(text, encoding="utf-8")
    plot_equity(base, out / "equity.png")
    from report_pdf import write_pdf

    write_pdf(legs, skips, sessions, start, end, out / "backtest.pdf")
    print("\n" + text)
    log(f"results -> {out}")
    if C.RESULTS_TO_S3:
        upload_results()


if __name__ == "__main__":
    main()
