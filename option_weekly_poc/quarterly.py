"""Strategy 2: quarterly value-migration ratio (spec section 4), NIFTY + BANKNIFTY.

Context  B = profile of Q-1 ("current static"), A = profile of Q-2 ("last quarter")
         short allowed if POC(A) > POC(B) (strict: VAL(A) > POC(B)); long if POC(A) < POC(B) (strict: VAH(A) < POC(B))
Entry    short: daily close (futures 15:20) < VAL(B) and previous close >= VAL(B); long mirror with VAH(B)
         fill at the day's end-of-day option prices (last 1-min close at/after 15:20)
Expiry   current-month monthly if >= 7 calendar days away, else the next monthly
Trade    +2 x 0.60-delta ITM, -1 x ATM (puts short / calls long)
Target   5 x breakout candle (short: day high - close) beyond the entry close, on a daily close
Adjust   first day the index touches the far edge (short: high >= VAH(B)) -> -1 more ATM at the close
Expiry   short: expiry-day close < VAH(B) -> roll into the next monthly with fresh strikes, else close
Time     close on the last trading day of quarter Q+1
Order    target -> time stop -> adjustment -> expiry-day roll/close
Section 7: instrument="futures" replaces the short-side option ratio with a short future
(front month rolled at each monthly expiry, or the 3rd-month contract held).
"""
from __future__ import annotations

from datetime import date, datetime, time

import numpy as np
import pandas as pd

import config as C
import data as D
import levels as L
from book import Fill, Trade

EOD_TIME = time(15, 29)


class QuarterlyBacktest:
    def __init__(self, params: dict | None = None):
        self.p = {**C.QUARTERLY, **(params or {})}
        self.trades: list[Trade] = []
        self.notes: list[str] = []
        self.levels: dict = {}
        self.daily: dict = {}

    def note(self, msg):
        self.notes.append(msg)

    # ------------------------------------------------------------------ run
    def run(self):
        for sym in self.p["indices"]:
            self.run_index(sym)
        self.trades.sort(key=lambda t: t.entry)
        return self

    def run_index(self, sym: str):
        p = self.p
        f = D.futures_1min(sym)
        daily = D.daily_from_minutes(f, p["decision_time"])
        qp = L.period_profiles(f, "Q", C.MIN_QUARTER_BARS)
        self.levels[sym], self.daily[sym] = qp, daily
        ch = D.Chains(sym)
        monthly = [m for m in D.monthly_expiries(sym)]
        cal = list(daily.index)
        qlast = pd.Series(cal, index=pd.PeriodIndex(pd.to_datetime(cal), freq="Q")).groupby(level=0).max()
        data_end_q = pd.Period(cal[-1], "Q")
        start, end = (pd.Timestamp(p[k]).date() for k in ("start", "end"))
        fut = D.futures_contract_daily(sym) if p["instrument"] == "futures" else None
        spot = D.load_index_daily(sym) if p["instrument"] == "futures" else None
        ctx = dict(sym=sym, ch=ch, monthly=monthly, fut=fut, spot=spot)
        pos = {"short": None, "long": None}
        for i, d in enumerate(cal):
            if d < start or d > end or i == 0:
                continue
            row, prev = daily.loc[d], daily.iloc[i - 1]
            c, hi, lo = float(row["close"]), float(row["high"]), float(row["low"])
            # ---------------- manage open positions
            busy = {side for side, st in pos.items() if st is not None}   # "flat" = flat at the start of the day
            for side in ("short", "long"):
                st = pos[side]
                if st is None:
                    continue
                pos[side] = self.manage(ctx, st, d, c, hi, lo)
            # ---------------- entries
            q = pd.Period(d, "Q")
            if (q - 1) not in qp.index or (q - 2) not in qp.index:
                continue
            B, A = qp.loc[q - 1], qp.loc[q - 2]
            for side in p["sides"]:
                if pos[side] is not None or side in busy:
                    continue
                if side == "short":
                    ctx_ok = A["poc"] > B["poc"] if p["context"] == "loose" else A["val"] > B["poc"]
                    sig = c < B["val"] and float(prev["close"]) >= B["val"]
                else:
                    ctx_ok = A["poc"] < B["poc"] if p["context"] == "loose" else A["vah"] < B["poc"]
                    sig = c > B["vah"] and float(prev["close"]) <= B["vah"]
                if not (ctx_ok and sig):
                    continue
                tq = q + 1
                ts_day = qlast.get(tq) if tq < data_end_q else None
                st = self.open(ctx, side, d, c, hi, lo, B, A, ts_day, row["src"])
                pos[side] = st
        # mark positions still open at the end of data
        last = cal[-1] if cal[-1] <= end else max(x for x in cal if x <= end)
        for side, st in pos.items():
            if st is not None:
                self.close_all(ctx, st, last, "end_of_data (marked at last EOD)")

    # ------------------------------------------------------------------ pieces
    def pick_expiry(self, ctx, d) -> date | None:
        m = [e for e in ctx["monthly"] if e >= d]
        if not m:
            return None
        return m[0] if (m[0] - d).days >= self.p["min_dte"] else (m[1] if len(m) > 1 else None)

    def next_monthly(self, ctx, exp) -> date | None:
        m = [e for e in ctx["monthly"] if e > exp]
        return m[0] if m else None

    def eod_select(self, ctx, exp, d, typ):
        snap = ctx["ch"].eod(exp, d)
        F = D.forward_from_snapshot(snap)
        if F is None:
            return None, None, None
        s = L.select_strikes(snap, F, typ, datetime.combine(d, EOD_TIME), exp)
        return s, F, snap

    def eod_price(self, ctx, st, exp, typ, k, d):
        snap = ctx["ch"].eod(exp, d)
        if snap is not None:
            r = snap[(snap["type"] == typ) & (snap["strike"] == float(k))]
            if len(r):
                return float(r["close"].iloc[0])
        # no quote: intrinsic against the daily close (flagged)
        c = float(self.daily[ctx["sym"]].loc[d, "close"])
        v = max(k - c, 0.0) if typ == "PE" else max(c - k, 0.0)
        st["trade"].event(datetime.combine(d, EOD_TIME), f"no EOD quote {k:.0f}{typ} {exp}: intrinsic {v:.2f}")
        st["trade"].flags.add("intrinsic_price")
        return v

    def fut_price(self, ctx, exp, d, col="c1520"):
        f = ctx["fut"]
        r = f[(f["expiry"] == exp) & (f["date"] == d)]
        return None if r.empty or not np.isfinite(r[col].iloc[0]) else float(r[col].iloc[0])

    def fut_contract(self, ctx, d, kind) -> date | None:
        fx = [e for e in D.futures_contract_expiries(ctx["sym"]) if e >= d]
        if kind == "quarterly":
            return fx[2] if len(fx) > 2 else None
        if not fx:
            return None
        return fx[0] if (fx[0] - d).days >= self.p["min_dte"] else (fx[1] if len(fx) > 1 else None)

    # ------------------------------------------------------------------ open
    def open(self, ctx, side, d, c, hi, lo, B, A, ts_day, src):
        p, sym = self.p, ctx["sym"]
        typ = "PE" if side == "short" else "CE"
        exp = self.pick_expiry(ctx, d)
        ts = datetime.combine(d, EOD_TIME)
        if p["target"] == "candle":
            R = (hi - c) if side == "short" else (c - lo)
            target = c - p["target_mult"] * R if side == "short" else c + p["target_mult"] * R
        elif p["target"] == "va_width":
            w = B["vah"] - B["val"]
            target = B["val"] - w if side == "short" else B["vah"] + w
        else:
            target = -np.inf if side == "short" else np.inf
        far = B["vah"] if side == "short" else B["val"]
        meta = dict(entry_close=c, day_high=hi, day_low=lo, target=target, far_edge=far, B_poc=B["poc"],
                    B_val=B["val"], B_vah=B["vah"], A_poc=A["poc"], A_val=A["val"], A_vah=A["vah"],
                    time_stop_day=ts_day, expiry=exp, instrument="options")
        use_fut = p["instrument"] == "futures" and side == "short"
        if use_fut:
            fexp = self.fut_contract(ctx, d, p["futures_mode"])
            fpx = self.fut_price(ctx, fexp, d) if fexp else None
            if fpx is None:
                self.note(f"{d} {sym} {side}: no futures price for contract {fexp} -> skipped (futures mode)")
                return None
            lot = D.lot_size(sym, fexp)
            t = Trade("quarterly", sym, side, ts, meta={**meta, "instrument": f"futures-{p['futures_mode']}", "fut_expiry": fexp})
            t.fill(Fill(ts, fexp, "FUT", 0.0, "SELL", fpx, p["futures_lots"], lot, "entry"))
            t.event(ts, f"OPEN idx {c:,.0f} SELL {p['futures_lots']}x FUT {fexp} @{fpx:.2f} target {target:,.0f} far edge {far:,.0f}")
            st = dict(trade=t, side=side, typ="FUT", expiry=exp, fexp=fexp, B=B, target=target, converted=False,
                      entry_day=d, ts_day=ts_day, fut=True, segs=[[d, fexp, fpx, None, None]])
            if src == "proxy":
                t.flags.add("proxy_levels")
            self.trades.append(t)
            return st
        if exp is None or not ctx["ch"].has_day(exp, d):
            self.note(f"{d} {sym} {side}: signal but no monthly chain ({exp}) -> skipped")
            return None
        s, F, _ = self.eod_select(ctx, exp, d, typ)
        if s is None or not s["ok"]:
            self.note(f"{d} {sym} {side}: signal but strike selection failed ({None if s is None else s.get('why')}) -> skipped")
            return None
        lot = D.lot_size(sym, exp)
        t = Trade("quarterly", sym, side, ts, meta={**meta, "F": F, "itm_delta": s["itm_delta"]})
        t.fill(Fill(ts, exp, typ, s["itm"], "BUY", s["itm_px"], 2, lot, "entry ITM"))
        t.fill(Fill(ts, exp, typ, s["atm"], "SELL", s["atm_px"], 1, lot, "entry ATM"))
        t.event(ts, f"OPEN idx {c:,.0f} +2x{s['itm']:.0f}{typ[0]}@{s['itm_px']:.1f}, -1x{s['atm']:.0f}{typ[0]}@{s['atm_px']:.1f} "
                    f"exp {exp} target {target:,.0f} far edge {far:,.0f}")
        if src == "proxy":
            t.flags.add("proxy_levels")
        self.trades.append(t)
        return dict(trade=t, side=side, typ=typ, expiry=exp, itm=s["itm"], atm=s["atm"], B=B, target=target,
                    converted=False, entry_day=d, ts_day=ts_day, fut=False)

    # ------------------------------------------------------------------ manage
    def manage(self, ctx, st, d, c, hi, lo):
        p, side, t = self.p, st["side"], st["trade"]
        B = st["B"]
        ts = datetime.combine(d, EOD_TIME)
        if self.daily[ctx["sym"]].loc[d, "src"] == "proxy":
            t.flags.add("proxy_levels")
        # 1. target
        if (side == "short" and c < st["target"]) or (side == "long" and c > st["target"]):
            t.event(ts, f"TARGET idx {c:,.0f}")
            return self.close_all(ctx, st, d, "target")
        # 2. time stop
        if st["ts_day"] is not None and d >= st["ts_day"]:
            t.event(ts, f"TIME STOP idx {c:,.0f}")
            return self.close_all(ctx, st, d, "time_stop")
        # 3. adjustment (2:2), at most once, from the day after entry
        if not st["converted"] and not st["fut"] and d > st["entry_day"]:
            if p["conversion"] == "touch":
                hit = hi >= B["vah"] if side == "short" else lo <= B["val"]
            else:
                hit = c > B["vah"] if side == "short" else c < B["val"]
            if hit:
                lot = D.lot_size(ctx["sym"], st["expiry"])
                px = self.eod_price(ctx, st, st["expiry"], st["typ"], st["atm"], d)
                t.fill(Fill(ts, st["expiry"], st["typ"], st["atm"], "SELL", px, 1, lot, "2:2 conversion"))
                edge = B["vah"] if side == "short" else B["val"]
                t.event(ts, f"CONVERT 2:2 sell 1x{st['atm']:.0f}{st['typ'][0]}@{px:.1f} (touched {edge:,.0f})")
                st["converted"] = True
        # 4. expiry day: roll or close
        if d >= st["expiry"]:
            stay = c < B["vah"] if side == "short" else c > B["val"]
            if not stay:
                edge = B["vah"] if side == "short" else B["val"]
                t.event(ts, f"EXPIRY close {c:,.0f} on wrong side of {edge:,.0f} -> OUT")
                return self.close_all(ctx, st, d, "month_close_wrong_side")
            return self.roll(ctx, st, d)
        return st

    def roll(self, ctx, st, d):
        t, sym = st["trade"], ctx["sym"]
        ts = datetime.combine(d, EOD_TIME)
        nexp = self.next_monthly(ctx, st["expiry"])
        if st["fut"]:
            if self.p["futures_mode"] == "near" or st["fexp"] <= d:
                nf = self.fut_contract(ctx, d + pd.Timedelta(days=1), self.p["futures_mode"]) if self.p["futures_mode"] == "quarterly" \
                    else next((e for e in D.futures_contract_expiries(sym) if e > st["fexp"]), None)
                npx = self.fut_price(ctx, nf, d) if nf else None
                if npx is None or nexp is None:
                    t.event(ts, f"ROLL FAILED (no futures {nf}) -> flat")
                    return self.close_all(ctx, st, d, "roll_fail")
                self._close_legs(ctx, st, d, "roll out")
                lot = D.lot_size(sym, nf)
                t.fill(Fill(ts, nf, "FUT", 0.0, "SELL", npx, self.p["futures_lots"], lot, "roll in"))
                t.event(ts, f"ROLL to FUT {nf} @{npx:.2f}")
                st["segs"].append([d, nf, npx, None, None])
                st["fexp"] = nf
            st["expiry"] = nexp
            if nexp is None:
                return self.close_all(ctx, st, d, "roll_fail")
            return st
        s = None
        if nexp is not None and ctx["ch"].has_day(nexp, d):
            s, F, _ = self.eod_select(ctx, nexp, d, st["typ"])
        if s is None or not s["ok"]:
            why = "no chain" if s is None else s["why"]
            t.event(ts, f"ROLL FAILED ({why}, next monthly {nexp}) -> flat")
            return self.close_all(ctx, st, d, "roll_fail")
        self._close_legs(ctx, st, d, "roll out")
        lot = D.lot_size(sym, nexp)
        n_short = 2 if st["converted"] else 1
        t.fill(Fill(ts, nexp, st["typ"], s["itm"], "BUY", s["itm_px"], 2, lot, "roll in ITM"))
        t.fill(Fill(ts, nexp, st["typ"], s["atm"], "SELL", s["atm_px"], n_short, lot, "roll in ATM"))
        t.event(ts, f"ROLL to {nexp}: +2x{s['itm']:.0f}{st['typ'][0]}@{s['itm_px']:.1f}, "
                    f"-{n_short}x{s['atm']:.0f}{st['typ'][0]}@{s['atm_px']:.1f}")
        st.update(expiry=nexp, itm=s["itm"], atm=s["atm"])
        return st

    def _close_legs(self, ctx, st, d, note):
        t = st["trade"]
        ts = datetime.combine(d, EOD_TIME)
        for (e, ty, k), n in list(t.legs.items()):
            if ty == "FUT":
                px = self.fut_price(ctx, e, d)
                if px is None:
                    px = self.fut_price(ctx, e, d, "last") or float(self.daily[ctx["sym"]].loc[d, "close"])
                    t.flags.add("fut_price_fallback")
                lot = next(f.lot for f in t.fills if f.expiry == e and f.typ == "FUT")
                t.fill(Fill(ts, e, ty, k, "BUY" if n < 0 else "SELL", px, abs(n), lot, note))
                for sg in st.get("segs", []):
                    if sg[1] == e and sg[3] is None:
                        sg[3], sg[4] = d, px
                continue
            px = self.eod_price(ctx, st, e, ty, k, d)
            lot = next(f.lot for f in t.fills if f.expiry == e and f.strike == k and f.typ == ty)
            t.fill(Fill(ts, e, ty, k, "SELL" if n > 0 else "BUY", px, abs(n), lot, note))

    def close_all(self, ctx, st, d, reason):
        t = st["trade"]
        self._close_legs(ctx, st, d, reason)
        t.exit, t.exit_reason = datetime.combine(d, EOD_TIME), reason
        if st.get("fut"):
            self.futures_carry(ctx, st)
        return None

    def futures_carry(self, ctx, st):
        """Section 7: carry earned = sum over contract segments of basis(open) - basis(close),
        basis = futures last close - index close (same day)."""
        t, spot = st["trade"], ctx["spot"]
        carry, roll_cost = 0.0, 0.0
        for d0, e, _, d1, _ in st["segs"]:
            if d1 is None:
                continue
            f0, f1 = self.fut_price(ctx, e, d0, "last"), self.fut_price(ctx, e, d1, "last")
            s0, s1 = spot["close"].get(d0, np.nan), spot["close"].get(d1, np.nan)
            if None in (f0, f1) or not (np.isfinite(s0) and np.isfinite(s1)):
                continue
            carry += (f0 - s0) - (f1 - s1)
        lots = self.p["futures_lots"]
        lot = t.fills[0].lot
        roll_cost = sum(f.cost() for f in t.fills if f.note.startswith("roll"))
        t.meta.update(carry_pts=carry, carry_rs=carry * lot * lots, roll_cost_rs=roll_cost,
                      fut_segments=len(st["segs"]), fut_margin_rs=t.capital)
