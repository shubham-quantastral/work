"""Strategy 1: weekly POC-retest ratio (spec section 3).

Setup  (close of week W, static levels = profile of W-1)
  short: high(W) < static POC and low(W) < static VAL ; long: low(W) > POC and high(W) > VAH
Trigger (week W+1, 15-min futures bars from 09:15, bar close <= 15:00)
  short: high > POC(W) and close < POC(W) ; long: low < POC(W) and close > POC(W)
Entry  one minute after the trigger bar (wait up to 10 min for all legs to print)
Trade  +2 x ~0.60-delta ITM, -1 x ATM (puts for short, calls for long), next-week expiry
Adjust first 1-min bar beyond the trigger bar's high (short) / low (long) -> next minute -1 more ATM
Exit   15:15 on expiry day (spec: no stop / target)

Optional, not in the spec (config WEEKLY.stop / hold_hours):
Stop   stop="va": short (puts) exits when NIFTY futures go above the PREVIOUS week's VAH, long (calls)
       when they go below the previous week's VAL. Rolling: for every minute the level is the profile of
       the week before that minute's week, so a trade still open next week uses this week's VAH/VAL.
       Acts one minute after the breaching 1-min bar (like the 2:2 conversion).
Target hold_hours=N: exit N trading hours after the entry fill (counted in session minutes, so it can
       roll into the next day); never later than the expiry-day exit.
Exits other than expiry take, per leg, the first print in [exit minute, +fill_wait_min], else last close.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd

import config as C
import data as D
import levels as L
from book import Fill, Trade


def fifteen_min_bars(f: pd.DataFrame) -> pd.DataFrame:
    """15-min bars anchored at 09:15 per day: start/end minute, high, low, close."""
    x = f.copy()
    x["b"] = (x["mins"] - D.hhmm(C.SESSION[0])) // 15
    g = x.groupby(["date", "b"])
    out = pd.DataFrame({"high": g["high"].max(), "low": g["low"].min(), "close": g["close"].last(),
                        "src": g["src"].first()}).reset_index()
    out["start"] = D.hhmm(C.SESSION[0]) + 15 * out["b"]
    out["end"] = out["start"] + 14            # label, e.g. 13:00-13:14 -> "13:14"
    return out.sort_values(["date", "start"]).reset_index(drop=True)


class WeeklyBacktest:
    def __init__(self, params: dict | None = None):
        self.p = {**C.WEEKLY, **(params or {})}
        self.sym = self.p["index"]
        self.f = D.futures_1min(self.sym)
        self.f_idx = self.f.set_index("timestamp")
        self.wp = L.period_profiles(self.f, "W-FRI", C.MIN_WEEK_BARS)
        self.qp = L.period_profiles(self.f, "Q", C.MIN_QUARTER_BARS)
        self.b15 = fifteen_min_bars(self.f)
        self.ch = D.Chains(self.sym)
        self.trades: list[Trade] = []
        self.notes: list[str] = []
        self.setups: list[dict] = []

    def note(self, msg):
        self.notes.append(msg)

    # ------------------------------------------------------------------ helpers
    def expiry_for(self, week: pd.Period, entry_day: date) -> date | None:
        if self.p["expiry"] == "current-week":
            c = [e for e in self.ch.exps if e >= entry_day]
        else:
            fri = week.end_time.date()
            c = [e for e in self.ch.exps if e > fri]
        return c[0] if c else None

    def fill_legs(self, exp, d, minute, legs: list[tuple[str, float]], wait: int):
        """First minute in [minute, minute+wait] at which every leg printed -> (minute, prices)."""
        for m in range(minute, minute + wait + 1):
            px = [self.ch.price_at(exp, d, typ, k, m, exact=True) for typ, k in legs]
            if all(v is not None for v in px):
                return m, px
        return None, None

    def leg_price(self, exp, d, typ, k, minute, wait, why, tr):
        m, px = self.fill_legs(exp, d, minute, [(typ, k)], wait)
        if m is not None:
            return m, px[0]
        v = self.ch.price_at(exp, d, typ, k, minute, exact=False)
        if v is not None:
            tr.event(datetime.combine(d, datetime.min.time()) + timedelta(minutes=minute),
                     f"no print {k:.0f}{typ} within {wait} min for {why}: used last close")
            return minute, v
        return minute, None

    # ------------------------------------------------------------------ run
    def run(self):
        start, end = (pd.Timestamp(self.p[k]).date() for k in ("start", "end"))
        weeks = list(self.wp.index)
        for i in range(1, len(weeks) - 1):
            W, Wm1 = weeks[i], weeks[i - 1]
            if Wm1 != W - 1:
                continue
            Wp1 = W + 1
            if Wp1.start_time.date() < start or Wp1.start_time.date() > end:
                continue
            st, wk = self.wp.loc[Wm1], self.wp.loc[W]
            for side in self.p["sides"]:
                if side == "short":
                    ok = wk["high"] < st["poc"] and wk["low"] < st["val"]
                else:
                    ok = wk["low"] > st["poc"] and wk["high"] > st["vah"]
                if ok:
                    self.setups.append(dict(side=side, week=str(W), static_poc=st["poc"], static_val=st["val"],
                                            static_vah=st["vah"], week_high=wk["high"], week_low=wk["low"],
                                            entry_poc=wk["poc"], week_val=wk["val"], week_vah=wk["vah"]))
                    self.try_trade(side, W, st, wk)
        self.trades.sort(key=lambda t: t.entry)
        return self

    def try_trade(self, side, W, st, wk):
        p = self.p
        Wp1 = W + 1
        poc = float(wk["poc"])
        bars = self.b15[(self.b15["date"] >= Wp1.start_time.date()) & (self.b15["date"] <= Wp1.end_time.date())]
        bars = bars[bars["end"] + 1 <= D.hhmm(p["last_trigger_close"])]
        if side == "short":
            hit = bars[(bars["high"] > poc) & (bars["close"] < poc)]
        else:
            hit = bars[(bars["low"] < poc) & (bars["close"] > poc)]
        if p["quarterly_filter"] and len(hit):
            keep = []
            for r in hit.itertuples():
                q = pd.Period(r.date, "Q") - 1
                qpoc = self.qp["poc"].get(q, np.nan)
                keep.append(np.isfinite(qpoc) and (r.close < qpoc if side == "short" else r.close > qpoc))
            hit = hit[np.array(keep, dtype=bool)]
        if hit.empty:
            self.setups[-1]["result"] = "no trigger"
            return
        tb = hit.iloc[0]
        d = tb["date"]
        entry_min = int(tb["end"]) + 1
        exp = self.expiry_for(Wp1, d)
        typ = "PE" if side == "short" else "CE"
        base = dict(setup_week=str(W), static_poc=st["poc"], static_val=st["val"], static_vah=st["vah"],
                    week_high=wk["high"], week_low=wk["low"], entry_poc=poc, week_val=wk["val"], week_vah=wk["vah"],
                    trigger_bar=f"{d} {D.fmt_min(int(tb['start']))}-{D.fmt_min(int(tb['end']))}",
                    trigger_high=tb["high"], trigger_low=tb["low"], trigger_close=tb["close"], expiry=exp)
        if exp is None or not self.ch.has_day(exp, d):
            self.note(f"{d} weekly {side}: no chain for expiry {exp} -> skipped")
            self.setups[-1]["result"] = f"no chain {exp}"
            return
        # ---- entry: select strikes at the action minute, wait up to N min for prints
        sel, fill_m, px = None, None, None
        for m in range(entry_min, entry_min + p["fill_wait_min"] + 1):
            snap = self.ch.snapshot(exp, d, m)
            F = D.forward_from_snapshot(snap)
            if F is None:
                continue
            now = datetime.combine(d, datetime.min.time()) + timedelta(minutes=m)
            s = L.select_strikes(snap, F, typ, now, exp, p["itm_delta"])
            if s is None:
                continue
            if not s["ok"]:
                self.note(f"{d} {D.fmt_min(m)} weekly {side}: rejected ({s['why']})")
                self.setups[-1]["result"] = f"rejected: {s['why']}"
                return
            got = [self.ch.price_at(exp, d, typ, s["itm"], m), self.ch.price_at(exp, d, typ, s["atm"], m)]
            if all(v is not None for v in got):
                sel, fill_m, px, Fsel = s, m, got, F
                break
            if sel is None:
                sel_first = s
        if sel is None:
            self.note(f"{d} weekly {side}: legs did not print within {p['fill_wait_min']} min of {D.fmt_min(entry_min)} -> skipped")
            self.setups[-1]["result"] = "no fill"
            return
        lot = D.lot_size(self.sym, exp)
        ts = datetime.combine(d, datetime.min.time()) + timedelta(minutes=fill_m)
        t = Trade("weekly", self.sym, side, ts, meta={**base, "F": Fsel, "itm_delta": sel["itm_delta"],
                                                       "itm_iv": sel["itm_iv"], "itm": sel["itm"], "atm": sel["atm"]})
        t.fill(Fill(ts, exp, typ, sel["itm"], "BUY", px[0], 2, lot, "entry ITM"))
        t.fill(Fill(ts, exp, typ, sel["atm"], "SELL", px[1], 1, lot, "entry ATM"))
        t.event(ts, f"OPEN F {Fsel:.1f} +2x{sel['itm']:.0f}{typ}@{px[0]:.2f} (delta {sel['itm_delta']:.2f}) "
                    f"-1x{sel['atm']:.0f}{typ}@{px[1]:.2f} exp {exp}")
        self.setups[-1]["result"] = f"trade {ts:%Y-%m-%d %H:%M}"
        exit_ts = datetime.combine(exp, datetime.min.time()) + timedelta(minutes=D.hhmm(p["exit_time"]))
        exit_reason = f"expiry {p['exit_time']}"
        # ---- time target / stop loss (optional)
        if int(p.get("hold_hours") or 0) > 0:
            tx = self.add_market_minutes(ts, int(p["hold_hours"]) * 60)
            if tx < exit_ts:
                exit_ts, exit_reason = tx, f"time {int(p['hold_hours'])}h"
        t.meta["stop_level_entry"] = self.stop_level(side, ts)
        if p.get("stop", "none") == "va":
            sl = self.find_stop(side, ts, exit_ts)
            if sl is not None:
                act, lvl, bar_ts, px_hit = sl
                t.event(bar_ts, f"STOP: futures {px_hit:.2f} beyond previous-week "
                                f"{'VAH' if side == 'short' else 'VAL'} {lvl:.2f}")
                if act < exit_ts:
                    exit_ts = act
                exit_reason = f"stop {'VAH' if side == 'short' else 'VAL'} {lvl:.2f}"
                t.meta["stop_hit_level"] = lvl
        # ---- adjustment
        adj_ts = self.find_conversion(side, ts, exit_ts, tb, wk)
        if adj_ts is not None:
            m0 = adj_ts.hour * 60 + adj_ts.minute
            m, apx = self.leg_price(exp, adj_ts.date(), typ, sel["atm"], m0, p["fill_wait_min"], "2:2", t)
            if apx is not None:
                ats = datetime.combine(adj_ts.date(), datetime.min.time()) + timedelta(minutes=m)
                if ats < exit_ts:
                    t.fill(Fill(ats, exp, typ, sel["atm"], "SELL", apx, 1, lot, "2:2 conversion"))
                    t.event(ats, f"CONVERT 2:2 -1x{sel['atm']:.0f}{typ}@{apx:.2f}")
                    t.meta["conversion"] = ats
            else:
                t.event(adj_ts, "conversion: no ATM price -> skipped")
        # ---- exit (expiry-day exit time, or the stop / time-target minute)
        em = exit_ts.hour * 60 + exit_ts.minute
        on_expiry = exit_reason.startswith("expiry")
        for (e, ty, k), n in list(t.legs.items()):
            if on_expiry:
                v = self.ch.price_at(e, exp, ty, k, em, exact=False)
            else:
                _, v = self.leg_price(e, exit_ts.date(), ty, k, em, p["fill_wait_min"], "exit", t)
            if v is None:
                Fx = self.fut_close_at(exit_ts)
                v = max(k - Fx, 0.0) if ty == "PE" else max(Fx - k, 0.0)
                t.event(exit_ts, f"no price {k:.0f}{ty} at exit: intrinsic {v:.2f}")
                t.flags.add("intrinsic_exit")
            t.fill(Fill(exit_ts, e, ty, k, "SELL" if n > 0 else "BUY", v, abs(n), lot, "exit"))
        t.exit, t.exit_reason = exit_ts, exit_reason
        t.event(exit_ts, f"EXIT gross {t.gross_pts:+.2f} pts")
        if (self.f[(self.f["timestamp"] >= ts - timedelta(days=21)) & (self.f["timestamp"] <= exit_ts)]["src"] == "proxy").any():
            t.flags.add("proxy_levels")
        self.trades.append(t)

    def fut_close_at(self, ts) -> float:
        s = self.f_idx["close"].loc[:ts]
        return float(s.iloc[-1])

    # ------------------------------------------------------------------ stop / target helpers
    def add_market_minutes(self, ts: datetime, minutes: int) -> datetime:
        """ts + N minutes of market time (09:15-15:30), rolling over to the next trading days."""
        lo, close = D.hhmm(C.SESSION[0]), D.hhmm(C.SESSION[1]) + 1
        if not hasattr(self, "_days"):
            self._days = sorted(set(self.f["date"]))
        d, m, rem = ts.date(), ts.hour * 60 + ts.minute, minutes
        while m + rem > close:
            rem -= close - m
            nxt = [x for x in self._days if x > d]
            if not nxt:
                return datetime.combine(d, datetime.min.time()) + timedelta(minutes=close - 1)
            d, m = nxt[0], lo
        return datetime.combine(d, datetime.min.time()) + timedelta(minutes=min(m + rem, close - 1))

    def stop_level(self, side, ts) -> float:
        """Rolling stop level for a minute: VAH (short) / VAL (long) of the week before ts's week."""
        prev = pd.Period(ts, "W-FRI") - 1
        col = "vah" if side == "short" else "val"
        return float(self.wp[col].get(prev, np.nan))

    def find_stop(self, side, entry_ts, exit_ts):
        """(act_ts, level, breach bar ts, breach price) of the first stop breach after the entry fill, or None."""
        f = self.f[(self.f["timestamp"] > entry_ts) & (self.f["timestamp"] < exit_ts)]
        if f.empty:
            return None
        col = "vah" if side == "short" else "val"
        prev = f["timestamp"].dt.to_period("W-FRI") - 1
        lvl = prev.map(self.wp[col]).astype(float)
        if self.p.get("stop_trigger", "touch") == "close":
            px = f["close"]
        else:
            px = f["high"] if side == "short" else f["low"]
        hit = (px > lvl) if side == "short" else (px < lvl)
        hit &= lvl.notna()
        if not hit.any():
            return None
        i = hit.idxmax()
        bar_ts = f.at[i, "timestamp"].to_pydatetime()
        return bar_ts + timedelta(minutes=1), float(lvl[i]), bar_ts, float(px[i])

    def find_conversion(self, side, entry_ts, exit_ts, tb, wk):
        """Timestamp at which to act on the 2:2 conversion, or None."""
        mode = self.p["conversion"]
        # the entry-minute bar counts (the prototype converts at 13:01 on a 13:00 entry when
        # the 13:00 bar's high is beyond the trigger high: reference W11)
        f = self.f[(self.f["timestamp"] >= entry_ts) & (self.f["timestamp"] < exit_ts)]
        if f.empty:
            return None
        if mode == "touch":
            hit = f[f["high"] > tb["high"]] if side == "short" else f[f["low"] < tb["low"]]
            if hit.empty:
                return None
            pos = f.index.get_loc(hit.index[0])
            if pos + 1 >= len(f):
                return None
            return f["timestamp"].iloc[pos + 1].to_pydatetime()     # next minute with a bar
        b = self.b15
        b = b[(b["date"] >= entry_ts.date()) & (b["date"] <= exit_ts.date())].copy()
        b["close_ts"] = pd.to_datetime(b["date"]) + pd.to_timedelta(b["end"] + 1, unit="m")
        b = b[(b["close_ts"] > pd.Timestamp(entry_ts) + pd.Timedelta(minutes=1)) & (b["close_ts"] < pd.Timestamp(exit_ts))]
        if mode == "close15":
            lvl = tb["high"] if side == "short" else tb["low"]
        else:  # va: close beyond week W's VAH (short) / VAL (long)
            lvl = wk["vah"] if side == "short" else wk["val"]
        hit = b[b["close"] > lvl] if side == "short" else b[b["close"] < lvl]
        return None if hit.empty else hit["close_ts"].iloc[0].to_pydatetime()
