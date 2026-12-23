"""
Option Book -- live trading (T-1 mode) for a roster of accounts.

Strategy: Option-Book-Strategy-Guide.pdf, four sleeves:
  ITM  ITM call buying on a POC-score breakout
  ITMP ITM put buying on a POC-score breakdown (mirror of ITM; not in the PDF)
  BPS  bull put credit spread  (ROC score > +1)
  BCS  bear call credit spread (ROC score < -1)
  STR  short 0.30-delta strangle (compression > +1, stack MIXED), 3x leg stop

T-1 mode: every decision the PDF makes at 15:25 on day D (with D's data) is
made here from the S3 history that ends at D's close, and executed on the next
session at ENTRY_TIME (09:20). Weekly structures still close at 09:30 on their
expiry day; ITM rolls happen at ENTRY_TIME on the session before expiry.

Day flow (one process per trading day, systemd timer + Restart=on-failure):
  start  load state + roster, build today's PLAN once from history (scores,
         RSI, ITM signal / entry / stop / 2R, weekly signals), alert on GChat.
  09:20  ITM exits (stop, 2R, 14th session) and roll, ITM entry, weekly
         entries for sleeves that are flat.
  09:30  close weekly structures expiring today, then enter the sleeves that
         were waiting on that exit.
  all day  short-strangle stop: exit both legs if a leg trades >= 3x entry.
  15:20  short strangle same-day exit (config.STR_EXIT_TIME_IST; None = hold
         to the 09:30 expiry exit as in the PDF).
  15:30  exit.

State: state/book_state.json (positions per sleeve, ITM signal, today's
plan), state/orders_ledger.csv (idempotency on restart). Orders go through
order_router (one send per position/user/action/leg); entries buy wings first
and sell shorts only after the wings confirm COMPLETE. A send that fails or
does not confirm flags that account MANUAL_REVIEW (Google Chat alert); it is
never auto-unwound except for unconfirmed entry wings, which are reversed.
"""
from __future__ import annotations

import csv
import os
import sys
import time as _time
from datetime import date, datetime, timedelta
from io import BytesIO
from typing import Optional

import numpy as np
import pandas as pd

import config as C
import fill_check
import market_data as MD
import order_router
import s3_utils
import signals as S
import state_store as SS
import users as U

if C.SAMPLE_STRATEGY_PATH and os.path.isdir(os.path.expanduser(C.SAMPLE_STRATEGY_PATH)):
    sys.path.insert(0, os.path.expanduser(C.SAMPLE_STRATEGY_PATH))

from sample_strategy import config_sample  # noqa: E402

config_sample.AWS_PROFILE_NAME = C.AWS_PROFILE_NAME
config_sample.INSTRUMENTS_S3_URI = C.INSTRUMENTS_S3_URI
config_sample.MAX_SYMBOLS = C.MAX_SYMBOLS
from sample_strategy.strategy_framework import SampleStrategy  # noqa: E402

SLEEVE_NAMES = {"ITM": "ITM call", "ITMP": "ITM put", "BPS": "Bull put spread", "BCS": "Bear call spread",
                "STR": "Short strangle"}
WEEKLY = ("BPS", "BCS", "STR")
ITM_SLEEVES = ("ITM", "ITMP")
# Direction-dependent parts of the two ITM sleeves. ITMP mirrors ITM: dir -1
# flips every price comparison, the stop level is the signal-day high, and the
# option bought is a put.
ITM_SPEC = {
    "ITM": {"dir": 1, "signal": "itm_signal", "plan": "itm", "level": "low", "typ": "CE", "role": "call",
            "bands": ("ITM_CE_BAND", "ITM_PE_BAND")},
    "ITMP": {"dir": -1, "signal": "itmp_signal", "plan": "itmp", "level": "high", "typ": "PE", "role": "put",
             "bands": ("ITMP_CE_BAND", "ITMP_PE_BAND")},
}
ENTRY_DEADLINE_IST = "10:30:00"   # no new entries after this (e.g. a late restart)
SEND_RETRY_WINDOW_SEC = 300       # a send error is retried (idempotently) for this long before MANUAL_REVIEW
STALE_RETRY_UNTIL_IST = "09:18:00"  # keep re-reading S3 history until then if it is not updated yet
STALE_RETRY_EVERY_SEC = 120


def _t(hms: str) -> tuple:
    p = [int(x) for x in hms.split(":")]
    return tuple(p + [0] * (3 - len(p)))


# ====================================================================== calendar
def is_trading_day(d: date) -> bool:
    return d.weekday() < 5 and d.isoformat() not in C.NSE_HOLIDAYS


def prev_trading_day(d: date) -> date:
    d -= timedelta(days=1)
    while not is_trading_day(d):
        d -= timedelta(days=1)
    return d


def next_trading_day(d: date) -> date:
    d += timedelta(days=1)
    while not is_trading_day(d):
        d += timedelta(days=1)
    return d


def sessions_between(a: date, b: date) -> int:
    """Trading days d with a < d <= b."""
    n, d = 0, a
    while d < b:
        d += timedelta(days=1)
        n += is_trading_day(d)
    return n


# ====================================================================== instruments
class Instruments:
    """NIFTY NFO instruments (Kite dump on S3, or an injected frame in tests)."""

    def __init__(self, df: pd.DataFrame):
        df = df[(df["name"].astype(str).str.upper() == C.UNDERLYING) & (df["exchange"].astype(str).str.upper() == C.OPTION_EXCHANGE)].copy()
        df["expiry"] = pd.to_datetime(df["expiry"]).dt.date
        df["strike"] = pd.to_numeric(df["strike"], errors="coerce")
        self.opt = df[df["instrument_type"].isin(["CE", "PE"])]
        self.fut = df[df["instrument_type"] == "FUT"].sort_values("expiry")
        self._sym = {(r.expiry, float(r.strike), r.instrument_type): r.tradingsymbol for r in self.opt.itertuples()}
        self._lot = dict(zip(self.opt["tradingsymbol"], self.opt["lot_size"]))

    def front_future(self, today: date) -> tuple[str, date]:
        f = self.fut[self.fut["expiry"] >= today].iloc[0]
        return str(f["tradingsymbol"]), f["expiry"]

    def expiries(self, today: date) -> list[date]:
        return sorted(e for e in self.opt["expiry"].unique() if e >= today)

    def symbol(self, expiry: date, strike: float, typ: str) -> Optional[str]:
        return self._sym.get((expiry, float(strike), typ))

    def lot_size(self, symbol: str) -> int:
        return int(self._lot[symbol])

    def strikes(self, expiry: date, typ: str, lo: float, hi: float) -> list[float]:
        o = self.opt[(self.opt["expiry"] == expiry) & (self.opt["instrument_type"] == typ)]
        return sorted(float(k) for k in o["strike"] if lo <= k <= hi)


def weekly_expiry(inst: Instruments, today: date) -> Optional[date]:
    for e in inst.expiries(today):
        if 1 <= (e - today).days <= C.WEEKLY_MAX_DTE:
            return e
    return None


def itm_expiry(inst: Instruments, today: date) -> Optional[date]:
    for e in inst.expiries(today):
        if (e - today).days >= C.ITM_MIN_DTE:
            return e
    return None


def expiry_after(inst: Instruments, exp: date) -> Optional[date]:
    for e in inst.expiries(exp):
        if e > exp:
            return e
    return None


# ====================================================================== live data source
class S3Market:
    """Production inputs. Tests inject a replacement with the same methods."""

    def futures_raw(self, today: date) -> pd.DataFrame:
        return MD.load_futures_raw(today)

    def index_daily(self, today: date) -> pd.DataFrame:
        return MD.load_index_daily(today)

    def instruments(self) -> pd.DataFrame:
        bucket, key = C.INSTRUMENTS_S3_URI[len("s3://"):].split("/", 1)
        raw = s3_utils.get_s3_client().get_object(Bucket=bucket, Key=key)["Body"].read()
        return pd.read_parquet(BytesIO(raw))


# ====================================================================== plan (T-1 decisions)
def build_plan(state: dict, today: date, fut_raw: pd.DataFrame, idx: pd.DataFrame) -> dict:
    """Decisions for `today` from history ending at the previous session.
    Mutates state['itm_signal'] / state['itmp_signal'] (signal tracking happens
    once per plan)."""
    fut = MD.prepare_futures(fut_raw, today)
    expected = prev_trading_day(today)
    plan = {"date": today.isoformat(), "built_at": datetime.now(C.IST).isoformat(timespec="seconds"),
            "stale": False, "notes": [], "itm": {}, "itmp": {}, "weekly": {s: False for s in WEEKLY}}
    if fut.empty:
        plan.update(stale=True, reason="no futures history")
        return plan
    D = max(fut["date"])
    plan["signal_date"] = D.isoformat()
    if D < expected:
        plan.update(stale=True, retryable=True, reason=f"futures history ends {D}, expected {expected}")
        return plan
    if D not in idx.index:
        plan.update(stale=True, retryable=True, reason=f"index OHLC has no row for {D} (last {idx.index.max()})")
        return plan

    sc = S.compute_scores(MD.profile_minutes(fut))
    daily = MD.daily_futures(fut)
    rsi = S.rsi_wilder(idx["close"]).loc[D]
    i = idx.index.get_loc(D)
    gap = idx["open"].iloc[i] / idx["close"].iloc[i - 1] - 1
    row = sc.loc[D]
    price, low, high = float(daily.loc[D, "price"]), float(daily.loc[D, "low"]), float(daily.loc[D, "high"])
    rsi_ok = bool(np.isfinite(rsi) and rsi <= C.RSI_MAX)
    plan["scores"] = MD.nan_to_none({k: row[k] for k in (
        "poc", "chg1", "chg3", "poc_score", "roc1", "roc3", "roc5", "roc_score",
        "poc1", "poc3", "poc5", "val1", "vah1", "val5", "vah5", "spread", "overlap",
        "contraction", "compression")})
    plan["scores"]["stack"] = str(row["stack"])
    plan.update(rsi=float(rsi), rsi_ok=rsi_ok, price=price, low=low, high=high, gap=float(gap))

    # ---- ITM call / ITM put (decided at D's close)
    for sl in ITM_SLEEVES:
        _itm_plan(plan, state, sl, D, row, price, {"low": low, "high": high}, float(gap), float(rsi))

    # ---- weekly (decided at D's close)
    if rsi_ok:
        plan["weekly"]["BPS"] = bool(row["roc_score"] > C.SCORE_THRESHOLD)
        plan["weekly"]["BCS"] = bool(row["roc_score"] < -C.SCORE_THRESHOLD)
        plan["weekly"]["STR"] = bool(row["compression"] > C.SCORE_THRESHOLD and row["stack"] == "MIXED")
    return plan


def _itm_blockers(sl: str, price: float, poc: float, gap: float, rsi: float) -> list:
    """Why the ITM call / put may not enter on this close (empty list = enter)."""
    why = []
    if sl == "ITM":
        if not price > poc:
            why.append(f"price {price:.1f} <= POC {poc:.1f}")
        if gap > C.MAX_GAP_UP:
            why.append(f"gap {100 * gap:+.2f}% > {100 * C.MAX_GAP_UP:.1f}%")
        if not (np.isfinite(rsi) and rsi <= C.RSI_MAX):
            why.append(f"RSI {rsi:.1f} > {C.RSI_MAX}")
    else:
        if not price < poc:
            why.append(f"price {price:.1f} >= POC {poc:.1f}")
        if gap < -C.ITMP_MAX_GAP_DOWN:
            why.append(f"gap {100 * gap:+.2f}% < -{100 * C.ITMP_MAX_GAP_DOWN:.1f}%")
        if not (np.isfinite(rsi) and rsi >= C.ITMP_RSI_MIN):
            why.append(f"RSI {rsi:.1f} < {C.ITMP_RSI_MIN}")
    return why


def _itm_plan(plan: dict, state: dict, sl: str, D: date, row, price: float, levels: dict,
              gap: float, rsi: float) -> None:
    """ITM call (sl='ITM') or ITM put (sl='ITMP') decision at D's close:
    exit check for an open position, else signal tracking and the entry check."""
    sp = ITM_SPEC[sl]
    d, lvl = sp["dir"], sp["level"]
    pos = state["positions"].get(sl)
    if pos is not None and _active_users(pos):
        out = {"in_trade": True}
        if d * (price - pos["meta"][lvl]) <= 0:          # call: close <= low; put: close >= high
            out["exit"] = "stop"
        elif d * (price - pos["meta"]["target"]) >= 0:   # call: close >= target; put: close <= target
            out["exit"] = "2R"
        plan[sp["plan"]] = out
        return
    sig = state.get(sp["signal"])
    if sig and sessions_between(date.fromisoformat(sig["date"]), D) > C.ITM_SIGNAL_LIFE:
        plan["notes"].append(f"{SLEEVE_NAMES[sl]} signal {sig['date']} expired")
        sig = None
    enter = False
    if sig:
        why = _itm_blockers(sl, price, sig["poc"], gap, rsi)
        enter = not why
        plan[sp["plan"]] = {"signal": dict(sig), "enter": enter, "why_not": "; ".join(why)}
    if not enter and d * row["poc_score"] > C.SCORE_THRESHOLD:  # call: score > +1; put: score < -1
        sig = {"date": D.isoformat(), "poc": float(row["poc"]), lvl: levels[lvl], "score": float(row["poc_score"])}
        plan[sp["plan"]]["new_signal"] = dict(sig)
    state[sp["signal"]] = sig


def _active_users(pos: dict) -> dict:
    return {uid: us for uid, us in pos["users"].items() if us["phase"] in (SS.ENTERED, SS.PENDING)}


def plan_text(plan: dict) -> str:
    if plan.get("stale"):
        return f"⚠️ Option Book {plan['date']}: data stale ({plan.get('reason')}) -- no new entries today"
    s = plan["scores"]
    f = lambda v: "nan" if v is None else f"{v:+.2f}"  # noqa: E731
    lines = [
        f"📋 Option Book plan {plan['date']} (data up to {plan['signal_date']})",
        f"RSI {plan['rsi']:.1f}{'' if plan['rsi_ok'] else f' > {C.RSI_MAX:g}: no call / weekly entries'} | NIFTY(15:25) {plan['price']:.1f} | gap {100 * plan['gap']:+.2f}%",
        f"POC score {f(s['poc_score'])} | ROC {f(s['roc_score'])} | compression {f(s['compression'])} ({s['stack']})",
    ]
    for sl in ITM_SLEEVES:
        sp, name = ITM_SPEC[sl], SLEEVE_NAMES[sl]
        itm, lvl = plan.get(sp["plan"]) or {}, sp["level"]
        if itm.get("in_trade"):
            lines.append(f"{name}: in trade{' -> EXIT (' + itm['exit'] + ')' if itm.get('exit') else ''}")
        elif itm.get("enter"):
            lines.append(f"{name}: ENTER (signal {itm['signal']['date']}, POC {itm['signal']['poc']:.1f}, "
                         f"{lvl} {itm['signal'][lvl]:.1f})")
        elif itm.get("signal"):
            lines.append(f"{name}: signal {itm['signal']['date']} alive, no entry ({itm['why_not']})")
        if itm.get("new_signal"):
            lines.append(f"{name}: new signal (score {itm['new_signal']['score']:+.2f}, POC {itm['new_signal']['poc']:.1f})")
    want = [SLEEVE_NAMES[k] for k, v in plan["weekly"].items() if v]
    lines.append("Weekly: " + (", ".join(want) if want else "no signal"))
    lines += plan.get("notes", [])
    return "\n".join(lines)


# ====================================================================== costs / results
def leg_cost(price: float, qty: int, side: str) -> float:
    """Statutory charges for one fill (no slippage: live fills are real)."""
    t = price * qty
    exch, sebi = 0.0003503 * t, 1e-6 * t
    stt = 0.001 * t if side == "SELL" else 0.0
    stamp = 0.00003 * t if side == "BUY" else 0.0
    return 20.0 + stt + exch + sebi + stamp + 0.18 * (20.0 + exch + sebi)


_RESULT_FIELDS = ["exit_date", "sleeve", "position_id", "user_id", "client_id", "lots", "lot_size",
                  "entry_date", "expiry", "legs", "exit_reason", "gross_rs", "est_costs_rs", "net_rs", "fills"]


def write_result(row: dict) -> None:
    os.makedirs(C.LOG_DIR, exist_ok=True)
    path = os.path.join(C.LOG_DIR, "option_book_trades.csv")
    new = not os.path.isfile(path)
    with open(path, "a", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=_RESULT_FIELDS, extrasaction="ignore")
        if new:
            w.writeheader()
        w.writerow(row)
    _sync_log(path)


def write_plan_row(plan: dict) -> None:
    os.makedirs(C.LOG_DIR, exist_ok=True)
    path = os.path.join(C.LOG_DIR, "option_book_daily_plan.csv")
    flat = {"date": plan["date"], "signal_date": plan.get("signal_date"), "stale": plan.get("stale"),
            "reason": plan.get("reason", ""), "rsi": plan.get("rsi"), "price": plan.get("price"),
            "low": plan.get("low"), "gap": plan.get("gap"), **(plan.get("scores") or {}),
            "itm": str(plan.get("itm")), **{f"want_{k}": v for k, v in plan["weekly"].items()},
            "notes": " | ".join(plan.get("notes", [])),
            "high": plan.get("high"), "itmp": str(plan.get("itmp"))}
    _append_csv(path, flat)
    _sync_log(path)


def _append_csv(path: str, row: dict) -> None:
    """Append a row; if the row has columns the file's header lacks (a newer
    version added fields), rewrite the file once with the wider header."""
    cols = list(row)
    if os.path.isfile(path):
        with open(path, newline="") as fh:
            old = list(csv.DictReader(fh))
            fh.seek(0)
            header = next(csv.reader(fh), [])
        extra = [c for c in cols if c not in header]
        if not extra:
            with open(path, "a", newline="") as fh:
                csv.DictWriter(fh, fieldnames=header, extrasaction="ignore").writerow(row)
            return
        cols = header + extra
        with open(path, "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=cols)
            w.writeheader()
            w.writerows(old)
            w.writerow(row)
        return
    with open(path, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        w.writerow(row)


def _sync_log(path: str) -> None:
    if not getattr(C, "S3_SYNC", True):
        return
    try:
        s3_utils.upload_file(path, f"{C.LOG_S3_SUBPATH}/{os.path.basename(path)}")
    except Exception as exc:  # pragma: no cover
        print(f"[option_book] WARN: S3 sync of {path} failed: {exc}")


# ====================================================================== the day's process
class OptionBookLive(SampleStrategy):
    def __init__(self, state: dict, roster: list, router: order_router.OrderRouter, market, inst: Instruments,
                 today: date):
        super().__init__(C)
        self.state, self.roster, self.router, self.market, self.inst = state, roster, router, market, inst
        self.today = today
        self.td = today.isoformat()
        self.fut_symbol, self.fut_expiry = inst.front_future(today)
        self._next_stop_check = None
        self._entry_started = None
        self._picks: dict = {}
        self.done = False

    # ---------------------------------------------------------------- clock
    def now(self) -> datetime:
        return datetime.now(C.IST).replace(tzinfo=None)

    def _at(self, hms: str) -> bool:
        return self.now().time() >= datetime.strptime(hms, "%H:%M:%S").time()

    def save(self) -> None:
        SS.save_state(self.state)

    @property
    def plan(self) -> dict:
        return self.state["plan"]

    @property
    def day(self) -> dict:
        """Today's progress flags (persisted, so a restart does not redo work)."""
        return self.state.setdefault("day", {})

    # ---------------------------------------------------------------- universe
    def build_universe(self) -> None:
        ref = self.plan.get("price") or self._last_close
        subs = [(self.fut_symbol, "FUT")]
        for pos in self.state["positions"].values():
            if pos:
                subs += [(leg["symbol"], leg["stype"]) for leg in pos["legs"]]
        subs = list(dict.fromkeys(subs))
        n_fixed = len(subs)
        for sl in ITM_SLEEVES:
            sp = ITM_SPEC[sl]
            itm = self.state["positions"].get(sl)
            need_itm = []
            if (self.plan.get(sp["plan"]) or {}).get("enter"):
                need_itm.append(itm_expiry(self.inst, self.today))
            if itm and _active_users(itm) and self._roll_due(itm):
                need_itm.append(expiry_after(self.inst, date.fromisoformat(itm["expiry"])))
            ce_band, pe_band = getattr(C, sp["bands"][0]), getattr(C, sp["bands"][1])
            for e in filter(None, need_itm):
                subs += self._band(e, "CE", ref * ce_band[0], ref * ce_band[1])
                subs += self._band(e, "PE", ref * pe_band[0], ref * pe_band[1])
        if any(self.plan["weekly"].values()):
            e = weekly_expiry(self.inst, self.today)
            if e:
                subs += self._band(e, "CE", ref * C.WEEKLY_CE_BAND[0], ref * C.WEEKLY_CE_BAND[1])
                subs += self._band(e, "PE", ref * C.WEEKLY_PE_BAND[0], ref * C.WEEKLY_PE_BAND[1])
        subs = list(dict.fromkeys(subs))
        if len(subs) > C.MAX_SYMBOLS:
            # keep the future + held legs, then the strikes nearest the reference
            fixed = subs[:n_fixed]
            rest = sorted((s for s in subs[n_fixed:] if s not in fixed),
                          key=lambda s: abs(self._rev_key(s[0])[1] / ref - 1))
            print(f"[option_book] {len(subs)} symbols > MAX_SYMBOLS {C.MAX_SYMBOLS}: dropping the furthest strikes")
            subs = fixed + rest[:C.MAX_SYMBOLS - len(fixed)]
        print(f"[option_book] subscribing {len(subs)} symbols (ref {ref:.1f})")
        self.subscribe(subs)

    _last_close = 0.0

    def _band(self, expiry, typ, lo, hi):
        return [(self.inst.symbol(expiry, k, typ), typ) for k in self.inst.strikes(expiry, typ, lo, hi)]

    def _chain(self, expiry: date, typ: str) -> dict:
        """{strike: ltp} for subscribed strikes of one expiry/type that have a quote."""
        out = {}
        for sym, st in self._subscriptions:
            if st != typ:
                continue
            for k in [self._strike_of(sym, expiry, typ)]:
                if k is not None:
                    px = self.get_ltp(sym)
                    if px is not None and px > 0:
                        out[k] = px
        return out

    def _rev_key(self, sym):
        if not hasattr(self, "_rev"):
            self._rev = {v: k for k, v in self.inst._sym.items()}
        return self._rev.get(sym)

    def _strike_of(self, sym, expiry, typ):
        key = self._rev_key(sym)
        return key[1] if key and key[0] == expiry and key[2] == typ else None

    def spot_now(self) -> Optional[float]:
        """Live NIFTY futures LTP (no carry adjustment, same as the history)."""
        return self.get_ltp(self.fut_symbol)

    # ---------------------------------------------------------------- timer
    def on_timer(self) -> None:
        if self.done:
            return
        try:
            self._step()
        except Exception as exc:  # keep the loop alive; alert once per distinct error
            msg = f"⚠️ Option Book error: {exc!r}"
            if self.day.get("last_error") != msg:
                self.day["last_error"] = msg
                fill_check.send_gchat(msg)
                self.save()
            raise

    def _step(self) -> None:
        # resume an action a crash interrupted
        for sleeve, pos in self.state["positions"].items():
            if pos and pos.get("pending_action"):
                self.run_action(sleeve, pos, pos["pending_action"])
        if not self._at(C.MARKET_OPEN_IST):
            return
        self._expired_check()
        if self._at(C.ENTRY_TIME_IST) and not self.day.get("entry_done"):
            if self._morning_actions():
                self.day["entry_done"] = True
                self.save()
        if self._at(C.WEEKLY_EXIT_TIME_IST) and not self.day.get("weekly_exit_done"):
            if not self.day.get("weekly_exits_sent"):  # exits never wait for the 09:20 entries
                self._weekly_expiry_exits()
                self.day["weekly_exits_sent"] = True
                self.save()
            if any(self.state["positions"].get(sl) and self.state["positions"][sl].get("pending_action") for sl in WEEKLY):
                return  # an exit send is being retried
            if not self.day.get("entry_done"):
                return  # re-entries after the exit come after the 09:20 actions
            self._picks = {}
            self._prefetch(after_exit=True)
            self._weekly_entries(after_exit=True)
            self.day["weekly_exit_done"] = True
            self.save()
        if self.day.get("weekly_exit_done") and not self.day.get("summary_sent"):
            try:
                fill_check.send_gchat(day_summary(self.state, self.today))
            except Exception as exc:  # noqa: BLE001 -- a report must never stop the day
                print(f"[option_book] WARN: day summary failed: {exc!r}")
            self.day["summary_sent"] = True
            self.save()
        self._strangle_same_day_exit()
        self._strangle_stop()
        if self._finished():
            self.done = True
            self.stop()

    def _finished(self) -> bool:
        if not (self.day.get("entry_done") and self.day.get("weekly_exit_done")):
            return False
        strangle = self.state["positions"].get("STR")
        if strangle and _active_users(strangle) and not self._at(C.MARKET_CLOSE_IST):
            return False
        return True

    # ---------------------------------------------------------------- 09:20
    def _morning_actions(self) -> bool:
        """True once done. Returns False (retry next tick) while quotes are missing.
        Every strike is picked from the same quote snapshot BEFORE any order is
        sent: fill polling blocks the event loop, so quotes read after an order
        wave would be stale."""
        self._entry_started = self._entry_started or self.now()
        waited = (self.now() - self._entry_started).total_seconds()
        final = waited >= C.QUOTE_WAIT_SEC
        if self.spot_now() is None and not final:
            return False
        if any(p and p.get("pending_action") for p in self.state["positions"].values()):
            return False  # an action is still being retried
        self._picks = {}
        if not self._prefetch(after_exit=False) and not final:
            return False
        for sl in ITM_SLEEVES:
            flag = f"{sl.lower()}_done"  # itm_done / itmp_done
            if not self.day.get(flag):
                ok = self._itm_actions(sl, final=waited >= C.QUOTE_WAIT_SEC)
                if not ok:
                    return False
                self.day[flag] = True
                self.save()
        return self._weekly_entries(after_exit=False, final=waited >= C.QUOTE_WAIT_SEC)

    def _late(self) -> bool:
        return self._at(ENTRY_DEADLINE_IST)

    def _prefetch(self, after_exit: bool) -> bool:
        """Pick every strike needed now (cached in self._picks). False if any
        pick is still missing quotes."""
        ok = True
        self._picks["spot_at_pick"] = self.spot_now()
        for sl in ITM_SLEEVES:
            if after_exit or self.day.get(f"{sl.lower()}_done"):
                continue
            pos = self.state["positions"].get(sl)
            if pos and _active_users(pos):
                if self._roll_due(pos):
                    nexp = expiry_after(self.inst, date.fromisoformat(pos["expiry"]))
                    ok &= bool(nexp and self._itm_pick(sl, nexp))
            elif (self.plan.get(ITM_SPEC[sl]["plan"]) or {}).get("enter") and not self.plan.get("stale"):
                exp = itm_expiry(self.inst, self.today)
                ok &= bool(exp and self._itm_pick(sl, exp))
        for sl in self._weekly_to_enter(after_exit):
            ok &= self._weekly_legs(sl) is not None
        return ok

    def _weekly_to_enter(self, after_exit: bool) -> list:
        if self.plan.get("stale"):
            return []
        done = self.day.get("weekly_entered", [])
        out = []
        for sl in WEEKLY:
            if not self.plan["weekly"].get(sl) or sl in done:
                continue
            pos = self.state["positions"].get(sl)
            if pos and _active_users(pos):
                continue
            out.append(sl)
        return out

    # ---------------------------------------------------------------- ITM call / ITM put
    def _roll_due(self, pos) -> bool:
        exp = date.fromisoformat(pos["expiry"])
        return next_trading_day(self.today) >= exp

    def _itm_actions(self, sl: str, final: bool) -> bool:
        sp = ITM_SPEC[sl]
        pos = self.state["positions"].get(sl)
        plan_itm = self.plan.get(sp["plan"]) or {}
        if pos and pos.get("pending_action"):
            return False
        if pos and _active_users(pos):
            if date.fromisoformat(pos["expiry"]) < self.today:
                self._manual_all(sl, pos, f"held {sp['role']} {pos['legs'][0]['symbol']} expired before it was rolled")
                return True
            leg = pos["legs"][0]
            px = self.get_ltp(leg["symbol"])
            if px is None and not final:
                return False
            # exits: stop / 2R decided at yesterday's close, time exit by calendar
            sess = sessions_between(date.fromisoformat(pos["entry_date"]), self.today)
            if plan_itm.get("exit") == "stop":
                self._itm_exit(sl, pos, "EXIT_STOP", "stop", lambda u: sum(u.values()), px)
            else:
                if plan_itm.get("exit") == "2R":
                    self._itm_exit(sl, pos, "EXIT_2R", "2R", lambda u: u["t2r"] + u["both"], px)
                if sess >= C.ITM_TIME_EXIT:
                    self._itm_exit(sl, pos, "EXIT_TIME", "time", lambda u: u["time"] + u["both"], px)
            pos = self.state["positions"].get(sl)
            if pos and pos.get("pending_action"):
                return False  # exit send being retried
            if pos and _active_users(pos) and self._roll_due(pos):
                if not self._itm_roll(sl, pos, final):
                    return False
            return True
        if plan_itm.get("enter") and not self.plan.get("stale"):
            if self._late():
                fill_check.send_gchat(f"⚠️ Option Book: {SLEEVE_NAMES[sl]} entry skipped -- process too late ({self.now():%H:%M})")
                return True
            return self._itm_entry(sl, final)
        return True

    def _itm_pick(self, sl: str, expiry: date):
        key = (sl, expiry)
        if key in self._picks:
            return self._picks[key]
        res = self._itm_pick_now(sl, expiry)
        if res is not None:
            self._picks[key] = res
        return res

    def _itm_pick_now(self, sl: str, expiry: date):
        typ = ITM_SPEC[sl]["typ"]
        ce, pe = self._chain(expiry, "CE"), self._chain(expiry, "PE")
        F = S.parity_forward(ce, pe, near=self.spot_now())
        if F is None:
            return None
        pick = S.itm_strike(ce, F) if typ == "CE" else S.itm_put_strike(pe, F)
        if pick is None:
            return None
        k, px = pick
        return k, px, F, self.inst.symbol(expiry, k, typ)

    def _itm_entry(self, sl: str, final: bool) -> bool:
        sp = ITM_SPEC[sl]
        d, lvl, name = sp["dir"], sp["level"], SLEEVE_NAMES[sl]
        sig = self.state.get(sp["signal"]) or self.plan[sp["plan"]]["signal"]
        exp = itm_expiry(self.inst, self.today)
        pick = self._itm_pick(sl, exp) if exp else None
        spot = self.spot_now()
        if pick is None or spot is None:
            if not final:
                return False
            fill_check.send_gchat(f"⚠️ Option Book: {name} entry skipped -- no quotes for expiry {exp}")
            return True
        k, px, F, sym = pick
        spot = self._picks.get("spot_at_pick") or spot
        R = d * (spot - sig[lvl])  # call: spot - signal low; put: signal high - spot
        if R <= 0:
            where = "below signal low" if d > 0 else "above signal high"
            fill_check.send_gchat(f"⚠️ Option Book: {name} entry skipped -- spot {spot:.1f} {where} {sig[lvl]:.1f}")
            self.state[sp["signal"]] = None
            return True
        users = self._entry_users(sl)
        if not users:
            return True
        lot = self.inst.lot_size(sym)
        pos = self._new_position(sl, exp, lot, [
            {"role": sp["role"], "symbol": sym, "stype": sp["typ"], "strike": k, "side": "BUY", "entry_px": px}],
            meta={"signal": sig, lvl: sig[lvl], "entry_spot": spot, "R": R,
                  "target": spot + d * C.ITM_TARGET_R * R, "F": F})
        for uid, u in users.items():
            n = u.lots_for(sl)
            units = {"t2r": 0, "time": 0, "both": n} if n == 1 else {"t2r": n // 2, "time": n - n // 2, "both": 0}
            pos["users"][uid] = self._new_user(u, n, units=units)
        self.state["positions"][sl] = pos
        self.state[sp["signal"]] = None
        self.save()
        act = {"name": "ENTRY", "kind": "entry", "wave": 0,
               "waves": [[self._leg(pos["legs"][0], "BUY", px)]],
               "lots": {uid: us["lots"] for uid, us in pos["users"].items()}}
        self.run_action(sl, pos, act)
        return True

    def _itm_exit(self, sl, pos, name, reason, units_fn, px):
        lots = {uid: units_fn(us["units"]) for uid, us in _active_users(pos).items()}
        lots = {uid: n for uid, n in lots.items() if n > 0}
        if not lots:
            return
        leg = pos["legs"][0]
        act = {"name": f"{name}{pos.get('roll_count', 0)}", "kind": "exit", "reason": reason, "wave": 0,
               "waves": [[self._leg(leg, "SELL", px)]], "lots": lots}
        self.run_action(sl, pos, act)

    def _itm_roll(self, sl, pos, final: bool) -> bool:
        sp = ITM_SPEC[sl]
        nexp = expiry_after(self.inst, date.fromisoformat(pos["expiry"]))
        pick = self._itm_pick(sl, nexp) if nexp else None
        old = pos["legs"][0]
        old_px = self.get_ltp(old["symbol"])
        if pick is None:
            if not final:
                return False
            # cannot roll: close instead (the PDF's roll-fail exit)
            self._itm_exit(sl, pos, "EXIT_ROLLFAIL", "roll-fail", lambda u: sum(u.values()), old_px)
            return True
        k, px, F, sym = pick
        n = pos.get("roll_count", 0) + 1
        role = sp["role"]
        new_leg = {"role": role, "symbol": sym, "stype": sp["typ"], "strike": k, "side": "BUY", "entry_px": px,
                   "expiry": nexp.isoformat()}
        lots = {uid: sum(us["units"].values()) for uid, us in _active_users(pos).items()}
        act = {"name": f"ROLL{n}", "kind": "roll", "wave": 0, "new_leg": new_leg,
               "waves": [[self._leg(old, "SELL", old_px, role=f"{role}_out"), self._leg(new_leg, "BUY", px, role=f"{role}_in")]],
               "lots": lots}
        self.run_action(sl, pos, act)
        return True

    # ---------------------------------------------------------------- weekly
    def _weekly_entries(self, after_exit: bool, final: bool = True) -> bool:
        """Enter flat sleeves that have a signal. At 09:20 (after_exit=False)
        sleeves whose position expires today wait for the 09:30 exit."""
        if self.plan.get("stale"):
            return True
        pending = self.day.setdefault("weekly_entered", [])
        for sl in WEEKLY:
            if not self.plan["weekly"].get(sl) or sl in pending:
                continue
            pos = self.state["positions"].get(sl)
            if pos and _active_users(pos):
                if not after_exit and date.fromisoformat(pos["expiry"]) <= self.today:
                    continue  # expires today: enter after the 09:30 exit
                pending.append(sl)
                self.plan["notes"].append(f"{sl}: signal ignored, position already open")
                continue
            if self._late():
                fill_check.send_gchat(f"⚠️ Option Book: {sl} entry skipped -- process too late ({self.now():%H:%M})")
                pending.append(sl)
                continue
            res = self._weekly_entry(sl, final)
            if res is None:
                return False  # quotes missing, retry
            pending.append(sl)
            self.save()
        return True

    def _weekly_legs(self, sl: str):
        """(expiry, F, legs) for a weekly sleeve from the current quotes (cached
        in self._picks); None if quotes are missing; (None, None, None) if
        there is no weekly expiry."""
        if ("W", sl) in self._picks:
            return self._picks[("W", sl)]
        exp = weekly_expiry(self.inst, self.today)
        if exp is None:
            self._picks[("W", sl)] = (None, None, None)
            return self._picks[("W", sl)]
        ce, pe = self._chain(exp, "CE"), self._chain(exp, "PE")
        F = S.parity_forward(ce, pe, near=self.spot_now())
        T = S.years_to_expiry(self.now(), exp)
        legs = None
        if F is not None:
            if sl == "BPS":
                s = S.pick_by_delta(pe, "PE", C.SHORT_DELTA, F, T)
                w = s and S.pick_by_delta(pe, "PE", C.WING_DELTA, F, T, beyond=s[0])
                legs = s and w and [("short", "PE", s, "SELL"), ("wing", "PE", w, "BUY")]
            elif sl == "BCS":
                s = S.pick_by_delta(ce, "CE", C.SHORT_DELTA, F, T)
                w = s and S.pick_by_delta(ce, "CE", C.WING_DELTA, F, T, beyond=s[0])
                legs = s and w and [("short", "CE", s, "SELL"), ("wing", "CE", w, "BUY")]
            else:
                c = S.pick_by_delta(ce, "CE", C.SHORT_DELTA, F, T)
                p = S.pick_by_delta(pe, "PE", C.SHORT_DELTA, F, T)
                legs = c and p and [("short_call", "CE", c, "SELL"), ("short_put", "PE", p, "SELL")]
        if not legs:
            return None
        self._picks[("W", sl)] = (exp, F, legs)
        return self._picks[("W", sl)]

    def _weekly_entry(self, sl: str, final: bool):
        picked = self._weekly_legs(sl)
        if picked is None:
            if not final:
                return None
            fill_check.send_gchat(f"⚠️ Option Book: {sl} skipped -- could not pick strikes")
            return True
        exp, F, legs = picked
        if exp is None:
            fill_check.send_gchat(f"⚠️ Option Book: {sl} skipped -- no expiry within {C.WEEKLY_MAX_DTE} days")
            return True
        users = self._entry_users(sl)
        if not users:
            return True
        leg_objs = [{"role": role, "symbol": self.inst.symbol(exp, k, typ), "stype": typ, "strike": k,
                     "side": side, "entry_px": px, "delta": dl} for role, typ, (k, px, dl), side in legs]
        lot = self.inst.lot_size(leg_objs[0]["symbol"])
        credit = sum(l["entry_px"] if l["side"] == "SELL" else -l["entry_px"] for l in leg_objs)
        pos = self._new_position(sl, exp, lot, leg_objs, meta={"F": F, "credit": credit})
        for uid, u in users.items():
            pos["users"][uid] = self._new_user(u, u.lots_for(sl))
        self.state["positions"][sl] = pos
        self.save()
        buys = [self._leg(l, "BUY", l["entry_px"]) for l in leg_objs if l["side"] == "BUY"]
        sells = [self._leg(l, "SELL", l["entry_px"]) for l in leg_objs if l["side"] == "SELL"]
        act = {"name": "ENTRY", "kind": "entry", "wave": 0, "waves": [w for w in (buys, sells) if w],
               "lots": {uid: us["lots"] for uid, us in pos["users"].items()}}
        self.run_action(sl, pos, act)
        return True

    def _weekly_expiry_exits(self) -> None:
        for sl in WEEKLY:
            pos = self.state["positions"].get(sl)
            if pos and _active_users(pos) and not pos.get("pending_action") and date.fromisoformat(pos["expiry"]) == self.today:
                self._close_structure(sl, pos, "EXIT", "expiry 09:30")

    def _close_structure(self, sl, pos, name, reason) -> None:
        legs = pos["legs"]
        # buy back shorts first, then sell wings (margin-safe), one wave each
        buys = [self._leg(l, "BUY", self.get_ltp(l["symbol"])) for l in legs if l["side"] == "SELL"]
        sells = [self._leg(l, "SELL", self.get_ltp(l["symbol"])) for l in legs if l["side"] == "BUY"]
        act = {"name": name, "kind": "exit", "reason": reason, "wave": 0, "waves": [w for w in (buys, sells) if w],
               "lots": {uid: us["lots"] for uid, us in _active_users(pos).items()}}
        self.run_action(sl, pos, act)

    def _strangle_stop(self) -> None:
        pos = self.state["positions"].get("STR")
        if not pos or not _active_users(pos) or pos.get("pending_action"):
            return
        if not self._at(C.MARKET_OPEN_IST) or self._at(C.MARKET_CLOSE_IST):
            return
        now = self.now()
        if self._next_stop_check and now < self._next_stop_check:
            return
        self._next_stop_check = now + timedelta(seconds=C.STOP_CHECK_INTERVAL_SEC)
        for leg in pos["legs"]:
            px = self.get_ltp(leg["symbol"])
            if px is not None and px >= C.STR_STOP_MULT * leg["entry_px"]:
                fill_check.send_gchat(f"🛑 Option Book: strangle stop -- {leg['symbol']} {px:.2f} >= "
                                      f"{C.STR_STOP_MULT:g} x {leg['entry_px']:.2f}")
                self._close_structure("STR", pos, "STOP", f"3x stop {leg['symbol']}")
                return

    def _strangle_same_day_exit(self) -> None:
        """Buy back any open strangle at STR_EXIT_TIME_IST (same-day exit)."""
        if not C.STR_EXIT_TIME_IST or self.day.get("str_same_day_exit_done"):
            return
        if not self._at(C.STR_EXIT_TIME_IST):
            return
        pos = self.state["positions"].get("STR")
        if pos and _active_users(pos):
            if pos.get("pending_action"):
                return  # an entry / stop send is still in flight: retry next tick
            self._close_structure("STR", pos, "EOD_EXIT", f"same-day exit {C.STR_EXIT_TIME_IST[:5]}")
        self.day["str_same_day_exit_done"] = True
        self.save()

    def _expired_check(self) -> None:
        if self.day.get("expired_checked"):
            return
        for sl in WEEKLY:
            pos = self.state["positions"].get(sl)
            if pos and _active_users(pos) and date.fromisoformat(pos["expiry"]) < self.today:
                self._manual_all(sl, pos, f"position expired on {pos['expiry']} without the 09:30 exit")
        self.day["expired_checked"] = True
        self.save()

    # ---------------------------------------------------------------- blocks
    def _entry_users(self, sl: str) -> dict:
        """Active accounts with lots in `sl`, minus any blocked by an unresolved
        MANUAL_REVIEW position in that sleeve (it may still be open at the
        broker -- never stack a new one on top)."""
        out = {}
        for u in self.roster:
            if not (u.is_active and u.lots_for(sl) > 0):
                continue
            b = self._block(u.user_id, sl)
            if b:
                fill_check.send_gchat(f"⚠️ Option Book: {u.user_id} skips {SLEEVE_NAMES[sl]} entry -- "
                                      f"{b['reason']} (blocked until {b['until']})")
                continue
            out[u.user_id] = u
        return out

    def _block(self, uid: str, sl: str):
        for b in self.state.get("blocks") or []:
            if b["user"] == uid and b["sleeve"] == sl and b["until"] >= self.td:
                return b
        return None

    def _add_block(self, uid: str, sl: str, pos: dict, why: str, extra_expiry: str | None = None) -> None:
        until = max([pos["expiry"]] + [l.get("expiry", pos["expiry"]) for l in pos["legs"]] + ([extra_expiry] if extra_expiry else []))
        blocks = [b for b in (self.state.get("blocks") or []) if b["until"] >= self.td]
        blocks.append({"user": uid, "sleeve": sl, "until": until, "position_id": pos["id"], "reason": f"MANUAL_REVIEW: {why}"})
        self.state["blocks"] = blocks

    # ---------------------------------------------------------------- positions
    def _new_position(self, sl, expiry, lot, legs, meta):
        for l in legs:
            l.setdefault("expiry", expiry.isoformat())
        return {"id": f"{sl}-{self.td}", "sleeve": sl, "entry_date": self.td, "expiry": expiry.isoformat(),
                "lot_size": int(lot), "legs": legs, "meta": meta, "users": {}, "pending_action": None,
                "roll_count": 0, "log": []}

    @staticmethod
    def _new_user(u, lots, units=None):
        d = {"client_id": u.client_id, "lots": int(lots), "phase": SS.PENDING, "cash": 0.0, "costs": 0.0,
             "fills": [], "last_error": ""}
        if units is not None:
            d["units"] = units
        return d

    @staticmethod
    def _leg(leg, side, ltp, role=None):
        return {"role": role or leg["role"], "symbol": leg["symbol"], "stype": leg["stype"], "side": side,
                "ltp": None if ltp is None else float(ltp)}

    # ---------------------------------------------------------------- order execution
    def run_action(self, sl: str, pos: dict, act: dict) -> None:
        """Send `act`'s waves for its users; each wave must confirm COMPLETE
        before the next is sent (live). Persisted first, so a crash resumes it
        (already-sent legs are skipped via the ledger)."""
        if pos.get("pending_action") and pos["pending_action"] is not act and pos["pending_action"].get("name") != act["name"]:
            print(f"[option_book] {pos['id']}: {pos['pending_action']['name']} still pending -- {act['name']} deferred")
            return
        pos["pending_action"] = act
        act.setdefault("failed", {})
        self.save()
        armed = self.router.is_armed()
        for w in range(act["wave"], len(act["waves"])):
            wave = act["waves"][w]
            checks: dict = {}
            for uid, lots in act["lots"].items():
                if uid in act["failed"]:
                    continue
                us = pos["users"][uid]
                for leg in wave:
                    baseline = fill_check.latest_ts(self.td, us["client_id"], leg["symbol"]) if armed else ""
                    res = self.router.place(
                        trading_date=self.td, position_id=pos["id"], action=act["name"], user_id=uid,
                        client_id=us["client_id"], role=leg["role"], symbol=leg["symbol"], symbol_type=leg["stype"],
                        side=leg["side"], lots=lots, lot_size=pos["lot_size"], ltp=leg["ltp"])
                    if res == order_router.OrderResult.SEND_ERROR:
                        first = act.setdefault("send_error_since", self.now().isoformat())
                        if (self.now() - datetime.fromisoformat(first)).total_seconds() < SEND_RETRY_WINDOW_SEC:
                            self.save()
                            print(f"[option_book] {pos['id']} {act['name']}: send error, retrying next tick")
                            return  # stays pending; _step resumes it (sent legs are skipped by the ledger)
                        act["failed"][uid] = f"{act['name']} send error ({leg['symbol']})"
                        break
                    if res in (order_router.OrderResult.SENT, order_router.OrderResult.PAPER):
                        qty = lots * pos["lot_size"]
                        if leg["ltp"] is not None:
                            us["cash"] += (1 if leg["side"] == "SELL" else -1) * leg["ltp"] * qty
                            us["costs"] += leg_cost(leg["ltp"], qty, leg["side"])
                        us["fills"].append(f"{self.now():%Y-%m-%d %H:%M} {leg['side']} {lots}x{pos['lot_size']} "
                                           f"{leg['symbol']} @{leg['ltp']} ({act['name']})")
                    if res in (order_router.OrderResult.SENT, order_router.OrderResult.ALREADY_SENT) and armed:
                        checks.setdefault(uid, []).append({
                            "client_id": us["client_id"], "symbol": leg["symbol"], "role": leg["role"],
                            "after_ts": baseline if res == order_router.OrderResult.SENT else "",
                            "side": leg["side"], "stype": leg["stype"], "lots": lots})
                self.save()
            if checks:
                _, timed_out = fill_check.poll_until_complete(self.td, checks)
                for uid, cs in timed_out.items():
                    act["failed"][uid] = f"{act['name']} wave {w + 1} not confirmed COMPLETE"
                    fill_check.send_gchat(f"⚠️ Option Book {pos['id']} {uid}: {act['failed'][uid]}\n{fill_check.describe(cs)}")
                    if act["kind"] == "entry" and w == 0 and len(act["waves"]) > 1:
                        for c in cs:  # unconfirmed wings: flatten them, never sell the shorts
                            self.router.place(
                                trading_date=self.td, position_id=pos["id"], action=act["name"], user_id=uid,
                                client_id=c["client_id"], role=f"{c['role']}_reverse", symbol=c["symbol"],
                                symbol_type=c["stype"], side="SELL" if c["side"] == "BUY" else "BUY",
                                lots=c["lots"], lot_size=pos["lot_size"], ltp=None)
            act["wave"] = w + 1
            self.save()
        self._apply(sl, pos, act)
        pos["pending_action"] = None
        pos["log"].append(f"{self.now():%Y-%m-%d %H:%M} {act['name']} ok={sorted(set(act['lots']) - set(act['failed']))} "
                          f"failed={act['failed']}")
        self._maybe_archive(sl, pos)
        self.save()

    def _apply(self, sl, pos, act) -> None:
        ok = [uid for uid in act["lots"] if uid not in act["failed"]]
        for uid, why in act["failed"].items():
            us = pos["users"][uid]
            us["phase"], us["last_error"] = SS.MANUAL_REVIEW, why
            self._add_block(uid, sl, pos, why, (act.get("new_leg") or {}).get("expiry"))
        if act["failed"]:
            fill_check.send_gchat(f"⚠️ Option Book {pos['id']}: MANUAL_REVIEW for {sorted(act['failed'])} -- "
                                  "check the broker and square off by hand if needed")
        if act["kind"] == "entry":
            for uid in ok:
                pos["users"][uid]["phase"] = SS.ENTERED
            if ok:
                fill_check.send_gchat(self._entry_text(pos, ok))
        elif act["kind"] == "roll":
            if ok:
                pos["roll_count"] = pos.get("roll_count", 0) + 1
                nl = act["new_leg"]
                pos["legs"] = [nl]
                pos["expiry"] = nl["expiry"]
                fill_check.send_gchat(f"🔁 Option Book {SLEEVE_NAMES[sl]} roll -> {nl['symbol']} @ {nl['entry_px']:.2f} for {ok}")
        else:
            for uid in ok:
                us = pos["users"][uid]
                n = act["lots"][uid]
                if "units" in us:
                    take = n
                    order = {"stop": ("t2r", "time", "both"), "2R": ("t2r", "both"), "time": ("time", "both")}.get(
                        act.get("reason"), ("t2r", "time", "both"))
                    for key in order:
                        x = min(us["units"][key], take)
                        us["units"][key] -= x
                        take -= x
                    remaining = sum(us["units"].values())
                else:
                    remaining = 0
                us.setdefault("exits", []).append(f"{self.td} {act.get('reason')} x{n}")
                if remaining == 0:
                    us["phase"] = SS.CLOSED
                    net = us["cash"] - us["costs"]
                    write_result({
                        "exit_date": self.td, "sleeve": SLEEVE_NAMES[sl], "position_id": pos["id"], "user_id": uid,
                        "client_id": us["client_id"], "lots": us["lots"], "lot_size": pos["lot_size"],
                        "entry_date": pos["entry_date"], "expiry": pos["expiry"],
                        "legs": " / ".join(f"{'-' if l['side'] == 'SELL' else '+'}{l['symbol']}@{l['entry_px']:.2f}" for l in pos["legs"]),
                        "exit_reason": "; ".join(us["exits"]), "gross_rs": round(us["cash"]),
                        "est_costs_rs": round(us["costs"]), "net_rs": round(net), "fills": " | ".join(us["fills"])})
                    fill_check.send_gchat(f"🔴 Option Book EXIT {SLEEVE_NAMES[sl]} {uid}: {act.get('reason')} -- "
                                          f"net ≈ Rs {net:,.0f} (LTP-based estimate)")
                else:
                    fill_check.send_gchat(f"🟠 Option Book {SLEEVE_NAMES[sl]} {uid}: {act.get('reason')} x{n}, "
                                          f"{remaining} lot(s) still open")

    def _entry_text(self, pos, ok) -> str:
        legs = ", ".join(f"{l['side']} {l['symbol']} @{l['entry_px']:.2f}" for l in pos["legs"])
        extra = ""
        if pos["sleeve"] in ITM_SPEC:
            m, sp = pos["meta"], ITM_SPEC[pos["sleeve"]]
            op = "<=" if sp["dir"] > 0 else ">="
            extra = f" | R {m['R']:.1f}, stop close {op} {m[sp['level']]:.1f}, 2R target {m['target']:.1f}"
        elif "credit" in pos["meta"]:
            extra = f" | credit {pos['meta']['credit']:.2f}"
        return f"🟢 Option Book ENTRY {SLEEVE_NAMES[pos['sleeve']]} ({pos['expiry']}): {legs}{extra} -> {ok}"

    def _manual_all(self, sl, pos, why) -> None:
        for uid, us in _active_users(pos).items():
            us["phase"], us["last_error"] = SS.MANUAL_REVIEW, why
            self._add_block(uid, sl, pos, why)
        fill_check.send_gchat(f"⚠️ Option Book {pos['id']}: {why} -- MANUAL_REVIEW, check the broker")
        self._maybe_archive(sl, pos)
        self.save()

    def _maybe_archive(self, sl, pos) -> None:
        if _active_users(pos) or pos.get("pending_action"):
            return
        self.state["closed"] = (self.state.get("closed") or [])[-49:] + [pos]
        self.state["positions"][sl] = None


# ====================================================================== entry point
def make_router() -> order_router.OrderRouter:
    r = order_router.OrderRouter(C.HOST, C.PORT, live_enabled=C.LIVE_TRADING_ENABLED,
                                 confirmation=C.LIVE_TRADING_CONFIRMATION, timeout=C.ORDER_SEND_TIMEOUT_SEC,
                                 retries=C.ORDER_MAX_RETRIES, expect_reply=C.ORDER_EXPECT_REPLY)
    print(r.arming_banner())
    return r


def _add_sessions(d: date, n: int) -> date:
    for _ in range(n):
        d = next_trading_day(d)
    return d


def _num(v, fmt="+.2f") -> str:
    return "n/a" if v is None else format(v, fmt)


def market_lines(plan: dict) -> list:
    """The numbers behind today's decisions (data up to the previous session)."""
    if plan.get("stale"):
        return [f"📊 Market: data stale ({plan.get('reason')}) -- scores / RSI not computed"]
    s = plan.get("scores") or {}
    rsi = plan.get("rsi")
    rsi_txt = "n/a" if rsi is None else (
        (f"{rsi:.1f} -> OK for call / weekly (<= {C.RSI_MAX:g})" if plan.get("rsi_ok")
         else f"{rsi:.1f} -> BLOCKS call / weekly entries (> {C.RSI_MAX:g})")
        + f"; ITM put {'OK' if rsi >= C.ITMP_RSI_MIN else 'blocked'} (needs >= {C.ITMP_RSI_MIN:g})")
    gap = plan.get("gap")
    gap_txt = "n/a" if gap is None else (
        f"{100 * gap:+.2f}% (ITM call {'OK' if gap <= C.MAX_GAP_UP else 'too big'}, max +{100 * C.MAX_GAP_UP:.1f}%; "
        f"ITM put {'OK' if gap >= -C.ITMP_MAX_GAP_DOWN else 'too big'}, max -{100 * C.ITMP_MAX_GAP_DOWN:.1f}%)")
    return [
        f"📊 Market (data up to {plan.get('signal_date')}):",
        f"• RSI(14): {rsi_txt}",
        f"• NIFTY 15:25: {_num(plan.get('price'), '.1f')} | day low {_num(plan.get('low'), '.1f')} "
        f"| day high {_num(plan.get('high'), '.1f')} | gap {gap_txt}",
        f"• POC 1d / 3d / 5d: {_num(s.get('poc1'), '.1f')} / {_num(s.get('poc3'), '.1f')} / {_num(s.get('poc5'), '.1f')} "
        f"-> stack {s.get('stack', 'n/a')}",
        f"• Value area (1d): {_num(s.get('val1'), '.0f')} - {_num(s.get('vah1'), '.0f')}",
        f"• Scores: POC {_num(s.get('poc_score'))} | ROC {_num(s.get('roc_score'))} | compression "
        f"{_num(s.get('compression'))} (signal when beyond ±{C.SCORE_THRESHOLD:g})",
    ]


def day_summary(state: dict, today: date) -> str:
    """What actually happened today: actions completed (from the position logs)
    and orders sent (from the ledger)."""
    td = today.isoformat()
    acts = []
    for p in [*(p for p in state["positions"].values() if p), *(state.get("closed") or [])]:
        for entry in p.get("log", []):
            if entry.startswith(td):
                acts.append(f"• {SLEEVE_NAMES.get(p.get('sleeve'), p.get('sleeve'))}: {entry[11:]}")
    rows = [r for r in SS._read_ledger() if r.get("trading_date") == td]
    sent = [r for r in rows if r.get("send_status") == SS.SEND_SENT]
    paper = [r for r in sent if r.get("note") == "paper"]
    errors = [r for r in rows if r.get("send_status") == SS.SEND_ERROR]
    if not sent and not errors:
        return f"📭 Option Book {td}: NO trade executed today (no order sent)"
    head = (f"📬 Option Book {td}: {len(sent)} order(s) sent"
            + (f" ({len(paper)} paper)" if paper else "") + (f", {len(errors)} send error(s)" if errors else ""))
    legs = [f"• {r['side']} {r['lots']}x{r['lot_size']} {r['symbol']} @ {r.get('ltp') or 'mkt'} "
            f"[{r['user_id']}, {r['action']}]" for r in sent]
    return "\n".join([head, *acts, "Orders:", *legs] if acts else [head, "Orders:", *legs])


def day_brief(plan: dict, state: dict, roster: list, inst: Optional[Instruments], today: date) -> str:
    """Plain-language 'what happens today and why' for every sleeve, plus open
    positions, the live ITM signal, the weekly expiry and blocked accounts.
    Sent once per day with the plan. Mirrors the rules the bot applies at 09:20
    / 09:30, so a sleeve marked TRADE can still be skipped at run time (quotes,
    late start, fills) -- those cases alert separately."""
    s = plan.get("scores") or {}
    stale = bool(plan.get("stale"))
    rsi_ok = bool(plan.get("rsi_ok"))
    active = [u for u in roster if u.is_active]
    open_pos = {sl: p for sl, p in state["positions"].items() if p and _active_users(p)}
    try:
        wexp = weekly_expiry(inst, today) if inst else None
        nexp = next(iter(inst.expiries(today + timedelta(days=1))), None) if inst else None
    except Exception:  # noqa: BLE001 -- the brief must never stop the day
        wexp = nexp = None
    trades, lines = [], []

    def sleeve_users(sl):
        return [u.user_id for u in active if u.lots_for(sl) > 0]

    # ---- ITM call / ITM put
    for sl in ITM_SLEEVES:
        sp, name = ITM_SPEC[sl], SLEEVE_NAMES[sl]
        lvl, call = sp["level"], sp["dir"] > 0
        itm, pos = plan.get(sp["plan"]) or {}, open_pos.get(sl)
        if pos:
            m, sess = pos["meta"], sessions_between(date.fromisoformat(pos["entry_date"]), today)
            acts = []
            if itm.get("exit"):
                acts.append(f"EXIT at 09:20 ({itm['exit']})")
            if sess >= C.ITM_TIME_EXIT:
                acts.append(f"EXIT at 09:20 (session {sess} >= {C.ITM_TIME_EXIT})")
            if next_trading_day(today) >= date.fromisoformat(pos["expiry"]):
                acts.append("ROLL at 09:20 (expiry next session)")
            txt = (f"open {pos['legs'][0]['symbol']} since {pos['entry_date']} (session {sess}/{C.ITM_TIME_EXIT}), "
                   f"stop close {'<=' if call else '>='} {m[lvl]:.0f}, 2R target {m['target']:.0f}")
            if stale:
                txt += " -- data stale: check stop / 2R against yesterday's 15:25 close BY HAND"
            lines.append(f"• {name}: {txt}" + (f" -> {', '.join(acts)}" if acts else " -> hold"))
            if acts:
                trades.append(f"{sl} " + "/".join(a.split(" ")[0] for a in acts))
        elif stale:
            lines.append(f"• {name}: no entry -- data stale")
        elif itm.get("enter"):
            who = sleeve_users(sl)
            if who:
                trades.append(f"{sl} ENTRY")
                lines.append(f"• {name}: ENTRY at 09:20 (signal {itm['signal']['date']}, POC {itm['signal']['poc']:.0f}) for {', '.join(who)}")
            else:
                lines.append(f"• {name}: entry conditions met, but no active account has {sl} lots")
        elif itm.get("signal"):
            sig = itm["signal"]
            last = _add_sessions(date.fromisoformat(sig["date"]), C.ITM_SIGNAL_LIFE + 1)
            lines.append(f"• {name}: no entry -- signal {sig['date']} alive (last entry day {last}) but {itm.get('why_not')}")
        elif itm.get("new_signal"):
            lines.append(f"• {name}: no entry today -- signal formed at yesterday's close; entry is checked from the next session")
        else:
            need = f"> +{C.SCORE_THRESHOLD:g}" if call else f"< -{C.SCORE_THRESHOLD:g}"
            lines.append(f"• {name}: no entry -- no live signal (POC score {_num(s.get('poc_score'))}, needs {need})")
        if itm.get("new_signal"):
            ns = itm["new_signal"]
            last = _add_sessions(date.fromisoformat(ns["date"]), C.ITM_SIGNAL_LIFE + 1)
            if call:
                rule = (f"15:25 close > POC {ns['poc']:.0f}, gap <= {100 * C.MAX_GAP_UP:.1f}% and RSI <= {C.RSI_MAX:g}; "
                        f"stop below {ns['low']:.0f}")
            else:
                rule = (f"15:25 close < POC {ns['poc']:.0f}, gap >= -{100 * C.ITMP_MAX_GAP_DOWN:.1f}% and "
                        f"RSI >= {C.ITMP_RSI_MIN:g}; stop above {ns['high']:.0f}")
            lines.append(f"   new {name} signal (score {ns['score']:+.2f}): entry from the next session until {last} if the {rule}")

    # ---- weekly
    roc, comp, stack = s.get("roc_score"), s.get("compression"), s.get("stack")
    cond = {
        "BPS": (roc is not None and roc > C.SCORE_THRESHOLD, f"ROC {_num(roc)}, needs > +{C.SCORE_THRESHOLD:g}"),
        "BCS": (roc is not None and roc < -C.SCORE_THRESHOLD, f"ROC {_num(roc)}, needs < -{C.SCORE_THRESHOLD:g}"),
        "STR": (comp is not None and comp > C.SCORE_THRESHOLD and stack == "MIXED",
                "; ".join([f"compression {_num(comp)}" + ("" if comp is not None and comp > C.SCORE_THRESHOLD
                                                         else f", needs > +{C.SCORE_THRESHOLD:g}")]
                          + ([] if stack == "MIXED" else [f"stack {stack}, needs MIXED"]))),
    }
    for sl in WEEKLY:
        name, pos = SLEEVE_NAMES[sl], open_pos.get(sl)
        signal, why = cond[sl]
        expiring = bool(pos and date.fromisoformat(pos["expiry"]) == today)
        if pos:
            legs = " / ".join(f"{'-' if l['side'] == 'SELL' else '+'}{l['symbol']}" for l in pos["legs"])
            txt = f"open {legs} (expiry {pos['expiry']})"
            if expiring:
                txt += " -> EXIT at 09:30 (expiry)"
                trades.append(f"{sl} EXIT")
            if sl == "STR":
                txt += f"; {C.STR_STOP_MULT:g}x stop watched all day"
                if C.STR_EXIT_TIME_IST and not expiring:
                    txt += f" -> EXIT at {C.STR_EXIT_TIME_IST[:5]} (same-day exit)"
                    trades.append("STR EXIT")
            lines.append(f"• {name}: {txt}")
            if not expiring:
                continue
        if stale:
            lines.append(f"• {name}: no entry -- data stale")
        elif not signal:
            lines.append(f"• {name}: no entry -- no signal ({why})")
        elif not rsi_ok:
            lines.append(f"• {name}: signal ({why.split(',')[0]}) but RSI {plan['rsi']:.1f} > {C.RSI_MAX:g} blocks entries")
        elif inst is not None and wexp is None:
            lines.append(f"• {name}: signal but SKIPPED -- no expiry within 1-{C.WEEKLY_MAX_DTE} days "
                         f"(next expiry {nexp or 'unknown'})")
        elif not sleeve_users(sl):
            lines.append(f"• {name}: signal but no active account has {sl} lots")
        else:
            when = "after the 09:30 exit" if expiring else "at 09:20"
            trades.append(f"{sl} ENTRY")
            exit_txt = f", exit {C.STR_EXIT_TIME_IST[:5]} today" if sl == "STR" and C.STR_EXIT_TIME_IST else ""
            lines.append(f"• {name}: ENTRY {when} (expiry {wexp or '?'}{exit_txt}) for {', '.join(sleeve_users(sl))}")

    # ---- headline + context
    if trades:
        head = f"✅ Option Book {today}: action today -> {', '.join(trades)}"
    elif stale:
        head = f"⛔ Option Book {today}: NO trade today -- data stale ({plan.get('reason')})"
    elif not rsi_ok and plan.get("rsi") is not None:
        head = (f"⛔ Option Book {today}: NO trade today -- RSI {plan['rsi']:.1f} > {C.RSI_MAX:g} blocks call / weekly "
                "entries, and the ITM put has no entry")
    else:
        head = f"⛔ Option Book {today}: NO trade today -- no sleeve has an entry signal"
    out = [head, *market_lines(plan), "🎯 Sleeves:", *lines]
    extra = []
    if wexp:
        extra.append(f"weekly expiry used: {wexp} ({(wexp - today).days}d)")
    elif nexp:
        extra.append(f"next expiry {nexp} ({(nexp - today).days}d, outside the 1-{C.WEEKLY_MAX_DTE}d window)")
    extra.append(f"active accounts: {', '.join(u.user_id for u in active) or 'NONE'}")
    out.append("ℹ️ " + " | ".join(extra))
    blocks = [b for b in (state.get("blocks") or []) if b["until"] >= today.isoformat()]
    for b in blocks:
        out.append(f"🚧 {b['user']} blocked in {SLEEVE_NAMES[b['sleeve']]} until {b['until']}: {b['reason']}")
    for sl, p in state["positions"].items():
        for uid, us in ((p or {}).get("users") or {}).items():
            if us.get("phase") == SS.MANUAL_REVIEW:
                out.append(f"🚧 {uid} {SLEEVE_NAMES[sl]} in MANUAL_REVIEW: {us.get('last_error')}")
    return "\n".join(out)


def prepare_day(state: dict, today: date, market, force: bool = False, announce: bool = True) -> dict:
    """Build (once per day) and, if `announce`, send today's plan."""
    plan = state.get("plan")
    if plan and plan.get("date") == today.isoformat() and not force:
        return plan
    try:
        plan = build_plan(state, today, market.futures_raw(today), market.index_daily(today))
    except Exception as exc:
        plan = {"date": today.isoformat(), "stale": True, "reason": f"plan failed: {exc!r}", "notes": [],
                "itm": {}, "itmp": {}, "weekly": {s: False for s in WEEKLY}}
    state["plan"] = plan
    state["day"] = {}
    SS.save_state(state)
    write_plan_row(plan)
    if announce:
        fill_check.send_gchat(plan_text(plan))
    return plan


def announce_day(state: dict, roster: list, inst: Optional[Instruments], today: date) -> None:
    """Plan + per-sleeve brief on GChat, once per day (a restart does not resend)."""
    if state.get("day", {}).get("brief_sent"):
        return
    try:
        brief = day_brief(state["plan"], state, roster, inst, today)
    except Exception as exc:  # noqa: BLE001
        brief = f"⚠️ Option Book: could not build today's brief: {exc!r}"
    notes = state["plan"].get("notes") or []
    fill_check.send_gchat(brief + ("\n📝 " + " | ".join(notes) if notes else ""))
    state.setdefault("day", {})["brief_sent"] = True
    SS.save_state(state)


def run_day(today: date, market=None, router=None, roster=None) -> None:
    market = market or S3Market()
    roster = U.load_roster() if roster is None else roster
    state = SS.load_state()
    prepare_day(state, today, market, announce=False)
    # S3 history not updated yet: re-read it every couple of minutes until shortly before 09:20
    while state["plan"].get("retryable") and datetime.now(C.IST).strftime("%H:%M:%S") < STALE_RETRY_UNTIL_IST:
        print(f"[option_book] plan stale ({state['plan'].get('reason')}) -- retrying in {STALE_RETRY_EVERY_SEC}s")
        _time.sleep(STALE_RETRY_EVERY_SEC)
        prepare_day(state, today, market, force=True, announce=False)
    try:
        inst = Instruments(market.instruments())
    except Exception as exc:  # noqa: BLE001 -- the brief goes out without expiry info; the bot retries below
        print(f"[option_book] WARN: instruments load failed: {exc!r}")
        inst = None
    announce_day(state, roster, inst, today)
    has_work = any(p and (_active_users(p) or p.get("pending_action")) for p in state["positions"].values())
    plan = state["plan"]
    wants = not plan.get("stale") and (
        any((plan.get(ITM_SPEC[sl]["plan"]) or {}).get("enter") for sl in ITM_SLEEVES) or any(plan["weekly"].values()))
    if not has_work and not wants:
        print("[option_book] nothing to do today")
        return
    if not any(u.is_active for u in roster) and not has_work:
        fill_check.send_gchat(f"⚠️ Option Book: no active accounts in {C.USERS_FILE} -- standing aside")
        return
    inst = inst or Instruments(market.instruments())
    router = router or make_router()
    try:
        bot = OptionBookLive(state, roster, router, market, inst, today)
        bot._last_close = plan.get("price") or 0.0
        bot.build_universe()
        bot.run()
    finally:
        router.close()


def main() -> None:
    today = datetime.now(C.IST).date()
    if not any(d.startswith(f"{today.year}-") for d in C.NSE_HOLIDAYS):
        fill_check.send_gchat(f"⚠️ Option Book: config.NSE_HOLIDAYS has no dates for {today.year}")
    if not is_trading_day(today):
        print(f"[option_book] {today} is not a trading day")
        return
    SS.restore_from_s3()
    SS.acquire_lock()
    try:
        run_day(today)
    finally:
        SS.release_lock()
        SS.sync_all()


if __name__ == "__main__":
    main()
