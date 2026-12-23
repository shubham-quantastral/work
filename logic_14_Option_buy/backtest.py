"""Backtest of the NIFTY Option Book (Option-Book-Strategy-Guide.pdf).

Four sleeves, all decided at 15:25 IST:
  ITM   : ITM call buying on POC-score breakout (2 lots, 2R / 14-session exits,
          rolled into the next weekly 1 session before expiry)
  BPS   : bull put credit spread on ROC score > +1 (3 lots)
  BCS   : bear call credit spread on ROC score < -1 (3 lots)
  STR   : short 0.30-delta strangle on compression > +1 & MIXED stack (3 lots)
Global filter: RSI(14) with today's 15:25 price > 63 -> open nothing.

Usage:
  python backtest.py --sync      # download chain from S3 into local cache
  python backtest.py             # build derived cache (first run) + backtest
  python backtest.py --rebuild   # rebuild derived cache
"""
from __future__ import annotations

import argparse
import math
from dataclasses import dataclass, field
from datetime import date, datetime, time

import numpy as np
import pandas as pd
from scipy.optimize import brentq
from scipy.stats import norm

import config as C
import data as D

SLEEVES = {"ITM": "ITM call buying", "ITMP": "ITM put buying", "BPS": "Bull put credit spread",
           "BCS": "Bear call credit spread", "STR": "Short strangle"}
# Direction-dependent parts of the two ITM sleeves (ITMP mirrors ITM: dir -1
# flips every comparison; 'level' is the signal-day stop level).
ITM_SPEC = {
    "ITM": {"dir": 1, "level": "low", "typ": "CE"},
    "ITMP": {"dir": -1, "level": "high", "typ": "PE"},
}


# =============================================================== costs
def leg_cost(price: float, lot: int, lots: int = 1, d=None) -> float:
    """Cost of one leg, one side, per PDF: statutory half round trip + slippage.
    STT / exchange rates follow the date schedules in config."""
    d = d or date.today()
    t = price * lot
    exch, sebi = D.exch_rate(d) * t, C.SEBI_FEE * t
    stat = C.BROKERAGE_PER_ORDER + D.stt_rate(d) * t / 2 + exch + sebi + C.GST * (C.BROKERAGE_PER_ORDER + exch + sebi) + C.STAMP_BUY * t / 2
    slip = max(C.SLIPPAGE_MIN, C.SLIPPAGE_PCT * price) * lot
    return (stat + slip) * lots


# =============================================================== profiles / scores
def bin_index(price):
    """Integer bin number of a price: BIN_SIZE-point bins, or BIN_PCT log bins."""
    if C.BIN_PCT:
        return np.floor(np.log(price) / np.log1p(C.BIN_PCT)).astype(np.int64)
    return np.floor(price / C.BIN_SIZE).astype(np.int64)


def bin_edge(k):
    """Lower edge price of bin k (bin k spans bin_edge(k) .. bin_edge(k + 1))."""
    if C.BIN_PCT:
        return float(np.exp(k * np.log1p(C.BIN_PCT)))
    return float(k * C.BIN_SIZE)


def _profile_stats(hist: pd.Series):
    """hist: volume indexed by integer bin number. -> POC (bin middle), VAL, VAH."""
    hist = hist[hist > 0].sort_index()
    if hist.empty:
        return np.nan, np.nan, np.nan
    full = hist.reindex(np.arange(hist.index.min(), hist.index.max() + 1), fill_value=0.0)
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
    return (bin_edge(b[p]) + bin_edge(b[p] + 1)) / 2, bin_edge(b[lo]), bin_edge(b[hi] + 1)


def zscore(s: pd.Series) -> pd.Series:
    r = s.rolling(C.Z_WINDOW, min_periods=C.Z_MIN_PERIODS)
    return (s - r.mean()) / r.std()


def compute_scores(minutes: pd.DataFrame) -> pd.DataFrame:
    end = D.hhmm_to_min(C.PROFILE_END_TIME)
    ts = pd.to_datetime(minutes["timestamp"])
    m = minutes[(ts.dt.hour * 60 + ts.dt.minute) <= end].copy()
    m["bin"] = bin_index(m["price"].to_numpy())
    daily = {d: g.groupby("bin")["volume"].sum() for d, g in m.groupby("date")}
    days = sorted(daily)
    rows = []
    for i, d in enumerate(days):
        rec = {"date": d}
        for n in (1, 3, 5):
            if i + 1 < n:
                rec.update({f"poc{n}": np.nan, f"val{n}": np.nan, f"vah{n}": np.nan})
                continue
            h = pd.concat([daily[x] for x in days[i - n + 1 : i + 1]]).groupby(level=0).sum()
            rec[f"poc{n}"], rec[f"val{n}"], rec[f"vah{n}"] = _profile_stats(h)
        rows.append(rec)
    s = pd.DataFrame(rows).set_index("date")
    for n in (1, 3, 5):
        s[f"vaw{n}"] = s[f"vah{n}"] - s[f"val{n}"]
    s["poc"] = s["poc1"]
    # POC score (ITM)
    s["chg1"] = s["poc"].diff(1)
    s["chg3"] = s["poc"].diff(3)
    s["poc_score"] = (zscore(s["chg1"]) + zscore(s["chg3"])) / 2
    # ROC score (spreads)
    s["roc1"] = s["poc1"].diff(1)
    s["roc3"] = s["poc3"].diff(3)
    s["roc5"] = s["poc5"].diff(5)
    s["roc_score"] = (zscore(s["roc1"]) + zscore(s["roc3"]) + zscore(s["roc5"])) / 3
    # Compression (strangle)
    pocs = s[["poc1", "poc3", "poc5"]]
    s["spread"] = (pocs.max(axis=1) - pocs.min(axis=1)) / s["vaw5"]
    ov = (np.minimum(s["vah1"], s["vah5"]) - np.maximum(s["val1"], s["val5"])).clip(lower=0)
    s["overlap"] = ov / s["vaw1"]
    s["contraction"] = s["vaw1"] / s["vaw5"]
    s["compression"] = (-zscore(s["spread"]) + zscore(s["overlap"]) - zscore(s["contraction"])) / 3
    s["stack"] = np.where(
        (s.poc1 > s.poc3) & (s.poc3 > s.poc5), "UP", np.where((s.poc1 < s.poc3) & (s.poc3 < s.poc5), "DOWN", "MIXED")
    )
    return s


def compute_rsi(index_daily: pd.DataFrame, spot1525: pd.Series) -> pd.Series:
    """Daily Wilder RSI where today's close = today's 15:25 price."""
    c = index_daily["close"]
    ch = c.diff()
    g, l = ch.clip(lower=0), (-ch).clip(lower=0)
    n = C.RSI_PERIOD
    ag, al = g.copy() * np.nan, l.copy() * np.nan
    ag.iloc[n], al.iloc[n] = g.iloc[1 : n + 1].mean(), l.iloc[1 : n + 1].mean()
    for i in range(n + 1, len(c)):
        ag.iloc[i] = ag.iloc[i - 1] * (n - 1) / n + g.iloc[i] / n
        al.iloc[i] = al.iloc[i - 1] * (n - 1) / n + l.iloc[i] / n
    pos = {d: i for i, d in enumerate(c.index)}
    out = {}
    for d, px in spot1525.items():
        i = pos.get(d)
        if i is None or i < n + 1:
            continue
        chg = px - c.iloc[i - 1]
        a_g = ag.iloc[i - 1] * (n - 1) / n + max(chg, 0) / n
        a_l = al.iloc[i - 1] * (n - 1) / n + max(-chg, 0) / n
        out[d] = 100.0 if a_l == 0 else 100 - 100 / (1 + a_g / a_l)
    return pd.Series(out)


# =============================================================== option chain access
class Chain:
    def __init__(self, snaps: pd.DataFrame, expiries: list[date]):
        self.exps = expiries
        self.tab = {k: g.set_index(["type", "strike"])["close"] for k, g in snaps.groupby(["date", "expiry", "slot"])}

    def quotes(self, d, exp, slot="entry") -> pd.Series | None:
        return self.tab.get((d, exp, slot))

    def price(self, d, exp, typ, k, slot="entry") -> float | None:
        q = self.quotes(d, exp, slot)
        if q is None:
            return None
        v = q.get((typ, float(k)))
        return None if v is None or not np.isfinite(v) else float(v)

    def forward(self, d, exp) -> float | None:
        q = self.quotes(d, exp)
        if q is None or "CE" not in q.index.get_level_values(0) or "PE" not in q.index.get_level_values(0):
            return None
        ce, pe = q.xs("CE"), q.xs("PE")
        ks = ce.index.intersection(pe.index)
        if len(ks) == 0:
            return None
        diff = ce[ks] - pe[ks]
        k = diff.abs().idxmin()
        return float(k + diff[k])

    def next_expiry(self, d, min_days=1) -> date | None:
        for e in self.exps:
            if (e - d).days >= min_days:
                return e
        return None

    def expiry_after(self, exp) -> date | None:
        for e in self.exps:
            if e > exp:
                return e
        return None


def years_to_expiry(d, exp) -> float:
    t0 = datetime.combine(d, time(*map(int, C.ENTRY_TIME.split(":"))))
    return max((datetime.combine(exp, time(15, 30)) - t0).total_seconds(), 60) / (365 * 86400)


def b76_price(F, K, T, sig, r, call):
    d1 = (math.log(F / K) + sig * sig * T / 2) / (sig * math.sqrt(T))
    d2 = d1 - sig * math.sqrt(T)
    df = math.exp(-r * T)
    return df * (F * norm.cdf(d1) - K * norm.cdf(d2)) if call else df * (K * norm.cdf(-d2) - F * norm.cdf(-d1))


def b76_delta(F, K, T, px, call, r=C.RISK_FREE) -> float | None:
    try:
        f = lambda s: b76_price(F, K, T, s, r, call) - px
        if f(1e-4) > 0 or f(5.0) < 0:
            return None
        sig = brentq(f, 1e-4, 5.0, xtol=1e-6)
    except (ValueError, ZeroDivisionError):
        return None
    d1 = (math.log(F / K) + sig * sig * T / 2) / (sig * math.sqrt(T))
    return norm.cdf(d1) if call else norm.cdf(d1) - 1


def pick_by_delta(chain: Chain, d, exp, typ, target, F, beyond=None) -> tuple[float, float, float] | None:
    """Strike whose |delta| is closest to target. beyond: strike the wing must be OTM of."""
    q = chain.quotes(d, exp)
    if q is None or typ not in q.index.get_level_values(0):
        return None
    T = years_to_expiry(d, exp)
    best = None
    for k, px in q.xs(typ).items():
        if not np.isfinite(px) or px <= 0.05:
            continue
        if beyond is not None and ((typ == "PE" and k >= beyond) or (typ == "CE" and k <= beyond)):
            continue
        if (typ == "CE" and k < F * 0.97) or (typ == "PE" and k > F * 1.03):
            continue  # ITM side: skip (target deltas are OTM)
        dl = b76_delta(F, k, T, px, typ == "CE")
        if dl is None:
            continue
        err = abs(abs(dl) - target)
        if best is None or err < best[0]:
            best = (err, float(k), float(px), dl)
    return None if best is None else best[1:]


# =============================================================== bookkeeping
@dataclass
class Fill:
    date: date
    expiry: date
    typ: str
    strike: float
    side: str  # BUY / SELL
    price: float
    lots: int
    lot: int
    note: str = ""

    @property
    def cost(self):
        return leg_cost(self.price, self.lot, self.lots, self.date)

    @property
    def cash(self):  # premium cash flow (+ received)
        s = 1 if self.side == "SELL" else -1
        return s * self.price * self.lot * self.lots


@dataclass
class Trade:
    sleeve: str
    entry: date
    rsi: float
    detail: str = ""
    fills: list = field(default_factory=list)
    exit: date | None = None
    exit_reason: str = ""

    @property
    def gross(self):
        return sum(f.cash for f in self.fills)

    @property
    def costs(self):
        return sum(f.cost for f in self.fills)

    @property
    def net(self):
        return self.gross - self.costs


# =============================================================== engine
class Backtest:
    def __init__(self):
        exps = D.expiries()
        if not exps:
            raise SystemExit("No chain files in local cache. Run: python backtest.py --sync")
        D.log("loading cache (snapshots, index, 15:25 spot) ...")
        self.chain = Chain(D.load_snapshots(), exps)
        self.idx = D.load_index_daily()
        self.spot = D.load_spot_1525()
        self.ref = D.load_ref_1525()  # ITM 15:25 price / day low (futures or spot, see FUT_CARRY_ADJUST)
        D.log("computing volume profiles / scores ...")
        self.scores = compute_scores(D.load_minute_series())
        self.rsi = compute_rsi(self.idx, self.spot)
        D.log(f"scores ready for {len(self.scores)} sessions")
        s, e = pd.Timestamp(C.BACKTEST_START).date(), pd.Timestamp(C.BACKTEST_END).date()
        full = D.full_sessions()
        self.days = [d for d in self.scores.index if s <= d <= e and d in self.spot.index and d in self.idx.index
                     and d in full and d in self.ref.index]
        self.trades: list[Trade] = []
        self.log: list[str] = []
        src = pd.Series([D.source_of(e) for e in exps]).value_counts().to_dict()
        ps = pd.Series([D.PROFILE_SOURCE.get(d, "?") for d in self.days])
        fut = ps[ps == "futures"]
        self.data_desc = (
            "chain: " + ", ".join(f"{k} {v} expiries" for k, v in src.items())
            + f" | profile: futures {len(fut)} sessions, chain-proxy {(ps == 'proxy').sum()} sessions"
            + (f" (proxy from {self.days[ps[ps == 'proxy'].index[0]]})" if (ps == "proxy").any() else "")
        )
        if pd.Timestamp(C.BACKTEST_START).date() < self.days[0]:
            print(f"note: BACKTEST_START {C.BACKTEST_START} but option data starts {self.days[0]}; "
                  f"earlier futures only warm up the scores")

    # ---------------------------------------------------------- helpers
    def note(self, d, msg):
        self.log.append(f"{d} {msg}")

    def gap(self, d):
        i = self.idx.index.get_loc(d)
        return self.idx["open"].iloc[i] / self.idx["close"].iloc[i - 1] - 1

    def next_session_is_or_after(self, i, exp):
        return i + 1 >= len(self.days) or self.days[i + 1] >= exp

    def itm_strike(self, d, exp, typ="CE"):
        """ITM call: highest CE <= ITM_STRIKE_FACTOR x F. ITM put: lowest PE >=
        ITMP_STRIKE_FACTOR x F. -> (strike, price, F) or None."""
        F = self.chain.forward(d, exp)
        q = self.chain.quotes(d, exp)
        if F is None or q is None:
            return None
        s = q.xs(typ) if typ in q.index.get_level_values(0) else pd.Series(dtype=float)
        if typ == "CE":
            s = s[(s.index <= C.ITM_STRIKE_FACTOR * F) & (s.index >= C.ITM_CE_MIN_FACTOR * F) & (s > 0)].sort_index()
            j = -1
        else:
            s = s[(s.index >= C.ITMP_STRIKE_FACTOR * F) & (s.index <= C.ITMP_PE_MAX_FACTOR * F) & (s > 0)].sort_index()
            j = 0
        if s.empty:
            return None
        return float(s.index[j]), float(s.iloc[j]), F

    def itm_entry_ok(self, sl, ref, poc, d, rsi) -> bool:
        """Entry filters on a live signal (the live code's _itm_blockers)."""
        if sl == "ITM":
            return ref > poc and self.gap(d) <= C.MAX_GAP_UP and np.isfinite(rsi) and rsi <= C.RSI_MAX
        return ref < poc and self.gap(d) >= -C.ITMP_MAX_GAP_DOWN and np.isfinite(rsi) and rsi >= C.ITMP_RSI_MIN

    def exit_price(self, d, exp, typ, k, spot):
        for slot in ("exit", "entry"):
            px = self.chain.price(d, exp, typ, k, slot)
            if px is not None:
                if slot != "exit":
                    self.note(d, f"no 09:30 quote {typ}{k:.0f} {exp}, used 15:25")
                return px
        self.note(d, f"no quote {typ}{k:.0f} {exp}, used intrinsic")
        return max(spot - k, 0.0) if typ == "CE" else max(k - spot, 0.0)

    def hold_price(self, d, exp, k, spot, typ="CE"):
        px = self.chain.price(d, exp, typ, k)
        if px is None:
            self.note(d, f"no 15:25 quote {typ}{k:.0f} {exp}, used intrinsic")
            px = max(spot - k, 0.0) if typ == "CE" else max(k - spot, 0.0)
        return px

    # ---------------------------------------------------------- run
    def run(self):
        active_itm = ["ITM"] + (["ITMP"] if C.ITMP_ENABLED else [])
        itm = {sl: None for sl in active_itm}   # open ITM call / put trade state
        sigs = {sl: None for sl in active_itm}  # live signal {i, d, poc, low|high}
        weekly = {"BPS": None, "BCS": None, "STR": None}  # open Trade + legs + expiry

        D.log(f"running backtest over {len(self.days)} sessions {self.days[0]} -> {self.days[-1]} ...")
        last_month = None
        for i, d in enumerate(self.days):
            if (d.year, d.month) != last_month:
                last_month = (d.year, d.month)
                D.log(f"  {d:%Y-%m}  session {i + 1}/{len(self.days)}  trades so far {len(self.trades)}")
            spot = float(self.spot[d])
            ref = float(self.ref.loc[d, "price"])  # ITM decisions (stop / 2R / entry vs POC)
            rsi = float(self.rsi.get(d, np.nan))
            sc = self.scores.loc[d]
            rsi_ok = np.isfinite(rsi) and rsi <= C.RSI_MAX

            # ---------- 09:30: close weekly structures expiring today
            for sl, st in weekly.items():
                if st and st["expiry"] <= d:
                    t = st["trade"]
                    for typ, k, side, lots in st["legs"]:
                        px = self.exit_price(d, st["expiry"], typ, k, spot)
                        t.fills.append(Fill(d, st["expiry"], typ, k, "BUY" if side == "SELL" else "SELL", px, lots, st["lot"], "exit 09:30"))
                    t.exit, t.exit_reason = d, "expiry 09:30"
                    weekly[sl] = None

            # ---------- 15:25: ITM call / ITM put (manage open trade, then entry / signal tracking)
            for sl in active_itm:
                sp = ITM_SPEC[sl]
                dr, lvl, typ = sp["dir"], sp["level"], sp["typ"]
                pos, sig = itm[sl], sigs[sl]
                exited_today = False
                if pos:
                    t, k, exp = pos["trade"], pos["strike"], pos["expiry"]
                    sess = i - pos["entry_i"]
                    px = self.hold_price(d, exp, k, spot, typ)

                    def sell(n, why, t=t, k=k, exp=exp, px=px, pos=pos, typ=typ):
                        t.fills.append(Fill(d, exp, typ, k, "SELL", px, n, pos["lot"], why))

                    if dr * (ref - pos[lvl]) <= 0:  # call: close <= signal low; put: close >= signal high
                        n = pos["lot1"] + pos["lot2"]
                        sell(n, "stop")
                        pos["lot1_exit"] = pos["lot1_exit"] or (d, "stop") if pos["lot1"] else pos["lot1_exit"]
                        pos["lot2_exit"] = (d, "stop")
                        pos["lot1"] = pos["lot2"] = 0
                    else:
                        if pos["lot1"] and dr * (ref - pos["target"]) >= 0:  # 2R reached
                            sell(pos["lot1"], "2R")
                            pos["lot1"], pos["lot1_exit"] = 0, (d, "2R")
                        if pos["lot2"] and sess >= C.ITM_TIME_EXIT:
                            sell(pos["lot2"], "time")
                            pos["lot2"], pos["lot2_exit"] = 0, (d, "time")
                        n = pos["lot1"] + pos["lot2"]
                        if n and self.next_session_is_or_after(i, exp):  # roll
                            nexp = self.chain.expiry_after(exp)
                            pick = self.itm_strike(d, nexp, typ) if nexp else None
                            if pick is None:
                                why = "end-of-data" if nexp is None else "roll-fail"
                                sell(n, f"{why} -> exit")
                                pos["lot1"] = pos["lot2"] = 0
                                pos["lot1_exit"] = pos["lot1_exit"] or (d, why)
                                pos["lot2_exit"] = pos["lot2_exit"] or (d, why)
                            else:
                                sell(n, "roll out")
                                nk, npx, _ = pick
                                pos["lot"] = D.lot_size(d, nexp)
                                t.fills.append(Fill(d, nexp, typ, nk, "BUY", npx, n, pos["lot"], "roll in"))
                                pos["strike"], pos["expiry"] = nk, nexp
                    if pos["lot1"] + pos["lot2"] == 0:
                        t.exit = d
                        t.exit_reason = f"lot1 {pos['lot1_exit'][1]} {pos['lot1_exit'][0]} | lot2 {pos['lot2_exit'][1]} {pos['lot2_exit'][0]}"
                        pos, exited_today = None, True

                if pos is None and not exited_today:
                    if sig and i - sig["i"] > C.ITM_SIGNAL_LIFE:
                        sig = None
                    if sig and self.itm_entry_ok(sl, ref, sig["poc"], d, rsi):
                        R = dr * (ref - sig[lvl])  # call: entry - signal low; put: signal high - entry
                        exp = self.chain.next_expiry(d, C.ITM_MIN_DTE)
                        pick = self.itm_strike(d, exp, typ) if exp else None
                        if R <= 0:
                            self.note(d, f"{sl} entry skipped: 15:25 price {ref:.1f} beyond signal {lvl} {sig[lvl]:.1f}")
                            sig = None
                        elif pick:
                            k, px, F = pick
                            lot = D.lot_size(d, exp)
                            lots = C.ITM_LOTS if sl == "ITM" else C.ITMP_LOTS
                            t = Trade(sl, d, rsi, f"signal {sig['d']} POC {sig['poc']:.1f} {lvl} {sig[lvl]:.1f} R {R:.1f} | {k:.0f}{typ} {exp} @ {px:.2f} F {F:.1f}")
                            t.fills.append(Fill(d, exp, typ, k, "BUY", px, lots, lot, "entry"))
                            pos = dict(trade=t, strike=k, expiry=exp, entry_i=i, target=ref + dr * C.ITM_TARGET_R * R,
                                       lot=lot, lot1=lots // 2, lot2=lots - lots // 2, lot1_exit=None, lot2_exit=None)
                            pos[lvl] = sig[lvl]
                            if pos["lot1"] == 0:  # 1 lot: exits at 2R or the time exit, whichever first
                                pos["lot1_exit"] = (d, "n/a")
                            self.trades.append(t)
                            sig = None
                        else:
                            self.note(d, f"{sl} entry: no strike/expiry available")
                    if pos is None and dr * sc["poc_score"] > C.SCORE_THRESHOLD:  # call > +1, put < -1
                        sig = dict(i=i, d=d, poc=float(sc["poc"]), **{lvl: float(self.ref.loc[d, lvl])})
                # signals printed while in a trade are discarded
                itm[sl], sigs[sl] = pos, sig

            # ---------- 15:25: weekly structures
            if not rsi_ok:
                continue
            exp = self.chain.next_expiry(d, 1)
            if exp is None or (exp - d).days > 7:
                continue
            F = self.chain.forward(d, exp)
            if F is None:
                continue
            want = []
            if weekly["BPS"] is None and sc["roc_score"] > C.SCORE_THRESHOLD:
                want.append("BPS")
            if weekly["BCS"] is None and sc["roc_score"] < -C.SCORE_THRESHOLD:
                want.append("BCS")
            if weekly["STR"] is None and sc["compression"] > C.SCORE_THRESHOLD and sc["stack"] == "MIXED":
                want.append("STR")
            lot = D.lot_size(d, exp)
            for sl in want:
                legs = self.build_structure(sl, d, exp, F)
                if legs is None:
                    self.note(d, f"{sl}: could not pick strikes")
                    continue
                n = C.WEEKLY_LOTS
                credit = sum(px if side == "SELL" else -px for typ, k, px, side in legs)
                desc = "/".join(f"{'-' if s == 'SELL' else '+'}{'C' if t_ == 'CE' else 'P'}{k:.0f}@{p:.2f}" for t_, k, p, s in legs)
                t = Trade(sl, d, rsi, f"{desc} exp {exp} credit {credit:.2f} F {F:.1f}")
                for typ, k, px, side in legs:
                    t.fills.append(Fill(d, exp, typ, k, side, px, n, lot, "entry"))
                self.trades.append(t)
                weekly[sl] = dict(trade=t, expiry=exp, lot=lot, legs=[(typ, k, side, n) for typ, k, px, side in legs])

        # mark open trades at last day
        last = self.days[-1]
        for t in self.trades:
            if t.exit is None:
                t.exit_reason = "OPEN (marked at last 15:25)"
                spot = float(self.spot[last])
                pos = {}
                for f in t.fills:
                    key = (f.expiry, f.typ, f.strike)
                    pos[key] = pos.get(key, 0) + (1 if f.side == "BUY" else -1) * f.lots * f.lot
                for (exp, typ, k), q in pos.items():
                    if q:
                        px = self.chain.price(last, exp, typ, k) or (max(spot - k, 0) if typ == "CE" else max(k - spot, 0))
                        t.fills.append(Fill(last, exp, typ, k, "SELL" if q > 0 else "BUY", px, 1, abs(q), "mark"))
                t.exit = last
        return self

    def build_structure(self, sl, d, exp, F):
        if sl == "BPS":
            s = pick_by_delta(self.chain, d, exp, "PE", C.SHORT_DELTA, F)
            w = s and pick_by_delta(self.chain, d, exp, "PE", C.WING_DELTA, F, beyond=s[0])
            return [("PE", s[0], s[1], "SELL"), ("PE", w[0], w[1], "BUY")] if s and w else None
        if sl == "BCS":
            s = pick_by_delta(self.chain, d, exp, "CE", C.SHORT_DELTA, F)
            w = s and pick_by_delta(self.chain, d, exp, "CE", C.WING_DELTA, F, beyond=s[0])
            return [("CE", s[0], s[1], "SELL"), ("CE", w[0], w[1], "BUY")] if s and w else None
        c = pick_by_delta(self.chain, d, exp, "CE", C.SHORT_DELTA, F)
        p = pick_by_delta(self.chain, d, exp, "PE", C.SHORT_DELTA, F)
        return [("CE", c[0], c[1], "SELL"), ("PE", p[0], p[1], "SELL")] if c and p else None


# =============================================================== report
def report(bt: Backtest):
    out = C.RESULTS_DIR
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    for t in bt.trades:
        rows.append(dict(entry=t.entry, exit=t.exit, sleeve=SLEEVES[t.sleeve], rsi=round(t.rsi, 1), detail=t.detail,
                         exit_reason=t.exit_reason, gross=round(t.gross), costs=round(t.costs), net=round(t.net),
                         fills=" ; ".join(f"{f.date} {f.side} {f.lots}x{f.lot} {f.strike:.0f}{f.typ} {f.expiry} @{f.price:.2f} ({f.note})" for f in t.fills)))
    tr = pd.DataFrame(rows)
    if tr.empty:
        print("No trades.")
        return
    tr.to_csv(out / "trades.csv", index=False)
    pd.DataFrame({"msg": bt.log}).to_csv(out / "data_notes.csv", index=False)
    (bt.scores.join(bt.rsi.rename("rsi")).join(bt.spot.rename("spot_1525"))
     .join(bt.ref.rename(columns={"price": "ref_1525", "low": "ref_low"})).to_csv(out / "daily_scores.csv"))

    tr["exit"] = pd.to_datetime(tr["exit"])
    by = tr.groupby("sleeve").agg(trades=("net", "size"), wins=("net", lambda x: (x > 0).sum()), net=("net", "sum"),
                                  avg=("net", "mean"), worst=("net", "min"), best=("net", "max"))
    by["win%"] = (100 * by["wins"] / by["trades"]).round(0)
    eq = tr.sort_values("exit").set_index("exit")["net"].cumsum()
    dd = eq - eq.cummax().clip(lower=0)
    monthly = tr.groupby(tr["exit"].dt.to_period("M"))["net"].sum()

    lines = [
        f"NIFTY Option Book backtest  {bt.days[0]} -> {bt.days[-1]}  ({len(bt.days)} sessions)",
        f"Data: {bt.data_desc}",
        "",
        by[["trades", "wins", "win%", "net", "avg", "best", "worst"]].round(0).to_string(),
        "",
        f"Book net P&L       : Rs {tr['net'].sum():,.0f}  ({100 * tr['net'].sum() / C.CAPITAL:.1f}% of {C.CAPITAL:,.0f})",
        f"Total trades       : {len(tr)}",
        f"Total costs        : Rs {tr['costs'].sum():,.0f}",
        f"Max closed-trade DD: Rs {dd.min():,.0f}  ({100 * dd.min() / C.CAPITAL:.1f}%)",
        f"Positive months    : {(monthly > 0).sum()}/{len(monthly)}",
        "",
        "Monthly P&L:",
        monthly.round(0).to_string(),
    ]
    txt = "\n".join(lines)
    (out / "summary.txt").write_text(txt)
    print(txt)
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt

        fig, ax = plt.subplots(figsize=(11, 5))
        for sl, g in tr.sort_values("exit").groupby("sleeve"):
            ax.plot(g["exit"], g["net"].cumsum(), label=sl, lw=1)
        ax.plot(eq.index, eq.values, label="Book", lw=2.2, color="black")
        ax.axhline(0, color="grey", lw=0.6)
        ax.set_title("NIFTY Option Book - cumulative net P&L (Rs)")
        ax.legend()
        ax.grid(alpha=0.3)
        fig.tight_layout()
        fig.savefig(out / "equity.png", dpi=120)
    except ImportError:
        pass
    print(f"\nwrote {out}/trades.csv, summary.txt, daily_scores.csv, data_notes.csv, equity.png")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--sync", action="store_true", help="download chain files from S3")
    ap.add_argument("--rebuild", action="store_true", help="rebuild derived cache")
    a = ap.parse_args()
    if a.sync:
        D.log("step 1/4: syncing data from S3")
        D.sync_from_s3()
    D.log("step 2/4: derived cache" + (" (rebuild)" if a.rebuild else ""))
    D.build_cache(rebuild=a.rebuild)
    D.log("step 3/4: backtest")
    bt = Backtest().run()
    D.log(f"backtest done: {len(bt.trades)} trades")
    D.log("step 4/4: writing report")
    from report_pdf import write_pdf

    if not C.RESULTS_TO_S3:
        report(bt)
        write_pdf(bt)
    else:
        import shutil
        import tempfile
        from pathlib import Path

        import boto3

        tmp = Path(tempfile.mkdtemp(prefix="option_book_results_"))
        C.RESULTS_DIR = tmp  # report() / write_pdf() read this at call time
        try:
            report(bt)
            write_pdf(bt)
            s3 = boto3.client("s3")
            files = sorted(p for p in tmp.iterdir() if p.is_file())
            for p in files:
                s3.upload_file(str(p), C.RESULTS_S3_BUCKET, C.RESULTS_S3_PREFIX + p.name)
            D.log(f"uploaded {len(files)} files -> s3://{C.RESULTS_S3_BUCKET}/{C.RESULTS_S3_PREFIX}")
        except Exception:
            print(f"S3 upload failed; results kept locally in {tmp}")
            raise
        else:
            shutil.rmtree(tmp)
