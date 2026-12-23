"""Trade bookkeeping, costs, capital and the section 4.5 metrics."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime

import numpy as np
import pandas as pd

import config as C


def leg_slippage(price: float, units: int, pct: float | None = None) -> float:
    """Slippage in rupees for one leg order, one side (4.5): pct of premium, with a
    minimum of SLIPPAGE_MIN rupees per leg (per order, as the prototype applies it)."""
    pct = C.SLIPPAGE_PCT if pct is None else pct
    return max(pct * price * units, C.SLIPPAGE_MIN)


@dataclass
class Fill:
    ts: datetime
    expiry: date
    typ: str            # CE / PE / FUT
    strike: float
    side: str           # BUY / SELL
    price: float
    lots: int
    lot: int
    note: str = ""

    @property
    def sign(self) -> int:          # premium cash-flow sign (+ received)
        return 1 if self.side == "SELL" else -1

    @property
    def pts(self) -> float:         # premium points x lots
        return self.sign * self.price * self.lots

    @property
    def cash(self) -> float:
        return self.pts * self.lot

    def cost(self, pct: float | None = None) -> float:
        if self.typ == "FUT":
            return C.FUT_SLIPPAGE_PCT * self.price * self.lots * self.lot
        return leg_slippage(self.price, self.lots * self.lot, pct)

    def label(self) -> str:
        k = "FUT" if self.typ == "FUT" else f"{self.strike:.0f}{self.typ}"
        return f"{self.ts:%Y-%m-%d %H:%M} {self.side} {self.lots}x{self.lot} {k} {self.expiry} @{self.price:.2f} ({self.note})"


@dataclass
class Trade:
    strategy: str       # weekly / quarterly
    index: str
    side: str           # short / long
    entry: datetime
    meta: dict = field(default_factory=dict)
    fills: list = field(default_factory=list)
    events: list = field(default_factory=list)
    exit: datetime | None = None
    exit_reason: str = ""
    capital: float = 0.0
    flags: set = field(default_factory=set)
    # open legs: key (expiry, typ, strike) -> signed lots (+ long)
    legs: dict = field(default_factory=dict)

    def fill(self, f: Fill) -> None:
        self.fills.append(f)
        key = (f.expiry, f.typ, f.strike)
        self.legs[key] = self.legs.get(key, 0) + (f.lots if f.side == "BUY" else -f.lots)
        if self.legs[key] == 0:
            del self.legs[key]
        self._update_capital()

    def _update_capital(self) -> None:
        """Approx. margin: net debit x lot + 2% of ATM notional per short lot (4.5),
        evaluated on the open legs at their own fill prices; the trade keeps the max."""
        if not self.legs:
            return
        last_px = {}
        for f in self.fills:
            last_px[(f.expiry, f.typ, f.strike)] = (f.price, f.lot)
        debit, margin = 0.0, 0.0
        for key, n in self.legs.items():
            px, lot = last_px[key]
            if key[1] == "FUT":
                margin += abs(n) * lot * px * C.QUARTERLY["futures_margin_pct"]
                continue
            debit += n * px * lot
            if n < 0:
                margin += C.SHORT_MARGIN_PCT * key[2] * lot * (-n)
        self.capital = max(self.capital, max(debit, 0.0) + margin)

    def event(self, ts, msg: str) -> None:
        self.events.append(f"{ts:%Y-%m-%d %H:%M} {msg}")

    @property
    def lot(self) -> int:
        return self.fills[0].lot if self.fills else 0

    @property
    def gross_pts(self) -> float:
        return sum(f.pts for f in self.fills)

    @property
    def gross(self) -> float:
        return sum(f.cash for f in self.fills)

    def costs(self, pct: float | None = None) -> float:
        return sum(f.cost(pct) for f in self.fills)

    def net(self, pct: float | None = None) -> float:
        return self.gross - self.costs(pct)


# =================================================================== metrics (4.5)
def _dd_stats(eq: pd.Series) -> dict:
    """eq: cumulative P&L indexed by date (starts at 0 before the first trade)."""
    peak = eq.cummax().clip(lower=0)
    dd = eq - peak
    if dd.min() >= 0:
        return dict(mdd=0.0, peak=None, trough=None, recovered=None, rec_days_trough=0, rec_days_peak=0, underwater=0)
    t = dd.idxmin()
    pk = eq.loc[:t][eq.loc[:t] == peak.loc[t]].index[-1] if peak.loc[t] > 0 else eq.index[0]
    after = eq.loc[t:]
    rec = after[after >= peak.loc[t]]
    out = dict(mdd=float(dd.min()), peak=pk, trough=t)
    if len(rec):
        r = rec.index[0]
        out.update(recovered=r, rec_days_trough=(r - t).days, rec_days_peak=(r - pk).days, underwater=0)
    else:
        out.update(recovered=None, rec_days_trough=None, rec_days_peak=None, underwater=(eq.index[-1] - pk).days)
    return out


def _streaks(nets: list) -> tuple:
    best_w = best_l = cw = cl = 0
    run = worst_run = 0.0
    for v in nets:
        if v > 0:
            cw += 1
            cl, run = 0, 0.0
        else:
            cl += 1
            cw = 0
            run += v
            worst_run = min(worst_run, run)
        best_w, best_l = max(best_w, cw), max(best_l, cl)
    return best_w, best_l, worst_run


def capital_base(trades: list) -> float:
    """Peak capital deployed: max over time of the summed capital of open positions."""
    ev = []
    for t in trades:
        ev.append((pd.Timestamp(t.entry), t.capital))
        ev.append((pd.Timestamp(t.exit), -t.capital))
    ev.sort(key=lambda x: (x[0], x[1]))  # releases before new commitments at the same instant
    cur = peak = 0.0
    for _, v in ev:
        cur += v
        peak = max(peak, cur)
    return peak


def metrics(trades: list, pct: float | None = None, capital: float | None = None) -> dict:
    """All section 4.5 numbers on the closed-trade equity curve (by exit date)."""
    if not trades:
        return {"trades": 0}
    tr = sorted(trades, key=lambda t: (t.exit, t.entry))
    nets = [t.net(pct) for t in tr]
    exits = [pd.Timestamp(t.exit).normalize() for t in tr]
    s = pd.Series(nets, index=exits).groupby(level=0).sum()
    start = pd.Timestamp(min(t.entry for t in tr)).normalize() - pd.Timedelta(days=1)
    eq = pd.concat([pd.Series([0.0], index=[start]), s.cumsum()])
    cap = capital or capital_base(tr)
    wins = [v for v in nets if v > 0]
    losses = [v for v in nets if v <= 0]
    dd = _dd_stats(eq)
    total = float(sum(nets))
    w, l, worst_run = _streaks(nets)
    best3 = sorted(nets, reverse=True)[3:]
    years = {}
    for y in sorted({e.year for e in exits}):
        ys = s[s.index.year == y]
        prev = float(eq[eq.index.year < y].iloc[-1]) if (eq.index.year < y).any() else 0.0
        yeq = pd.concat([pd.Series([prev], index=[pd.Timestamp(y, 1, 1) - pd.Timedelta(days=1)]), prev + ys.cumsum()])
        # drawdown inside the year, against the running peak from the year's start
        ydd = float((yeq - yeq.cummax()).min())
        n = float(ys.sum())
        years[y] = dict(trades=int(sum(1 for e in exits if e.year == y)), net=n,
                        ret_pct=100 * n / cap if cap else np.nan, mdd=ydd,
                        ret_mdd=(n / -ydd) if ydd < 0 else np.inf)
    span_years = max((exits[-1] - start).days / 365.25, 1e-9)
    if dd["mdd"] < 0:
        if dd["recovered"] is not None:
            rec = f"{dd['rec_days_trough']} days trough->new high ({dd['rec_days_peak']} days peak->new high)"
        else:
            rec = f"not recovered, {dd['underwater']} days underwater"
    else:
        rec = "-"
    return dict(
        trades=len(tr), wins=len(wins), win_pct=100 * len(wins) / len(tr), net=total,
        gross=float(sum(t.gross for t in tr)), costs=float(sum(t.costs(pct) for t in tr)),
        pf=(sum(wins) / -sum(losses)) if losses and sum(losses) < 0 else np.inf,
        avg=total / len(tr), best=max(nets), worst=min(nets),
        capital=cap, ret_pct=100 * total / cap if cap else np.nan,
        ret_pct_yr=100 * total / cap / span_years if cap else np.nan,
        mdd=dd["mdd"], mdd_pct=100 * dd["mdd"] / cap if cap else np.nan,
        dd_peak=dd["peak"], dd_trough=dd["trough"], dd_recovered=dd["recovered"], recovery=rec,
        ret_mdd=(total / -dd["mdd"]) if dd["mdd"] < 0 else np.inf,
        ret_mdd_yr=(total / span_years / -dd["mdd"]) if dd["mdd"] < 0 else np.inf,
        max_win_streak=w, max_loss_streak=l, worst_losing_run=worst_run,
        net_ex_best3=float(sum(best3)), trades_ex_best3=len(best3),
        years=years, equity=eq,
    )


def fmt_rs(x: float) -> str:
    if x is None or not np.isfinite(x):
        return "inf" if x == np.inf else "-"
    return f"-₹{abs(x):,.0f}" if x < 0 else f"₹{x:,.0f}"


def metrics_text(m: dict, title: str) -> str:
    if not m.get("trades"):
        return f"{title}\n  no trades\n"
    L = [title, "-" * len(title),
         f"  Trades                 : {m['trades']}   wins {m['wins']}  ({m['win_pct']:.0f}%)",
         f"  Net P&L                : {fmt_rs(m['net'])}   (gross {fmt_rs(m['gross'])}, costs {fmt_rs(m['costs'])})",
         f"  Profit factor          : {m['pf']:.2f}",
         f"  Avg / best / worst     : {fmt_rs(m['avg'])} / {fmt_rs(m['best'])} / {fmt_rs(m['worst'])}",
         f"  Capital (peak deployed): {fmt_rs(m['capital'])}",
         f"  Return on capital      : {m['ret_pct']:.1f}%   ({m['ret_pct_yr']:.1f}% per year)",
         f"  Max drawdown           : {fmt_rs(m['mdd'])}   ({m['mdd_pct']:.1f}% of capital)"
         + (f"   peak {m['dd_peak']:%Y-%m-%d} trough {m['dd_trough']:%Y-%m-%d}" if m["dd_trough"] is not None else ""),
         f"  Drawdown recovery      : {m['recovery']}",
         f"  Return / MDD           : {m['ret_mdd']:.2f} total, {m['ret_mdd_yr']:.2f} per year",
         f"  Max winning streak     : {m['max_win_streak']}",
         f"  Max losing streak      : {m['max_loss_streak']}   (worst losing run {fmt_rs(m['worst_losing_run'])})",
         f"  Without best 3 trades  : {fmt_rs(m['net_ex_best3'])} over {m['trades_ex_best3']} trades",
         "  By year                : year  trades        net   ret%      MDD  ret/MDD"]
    for y, r in m["years"].items():
        rm = f"{r['ret_mdd']:.2f}" if np.isfinite(r["ret_mdd"]) else "inf"
        L.append(f"                           {y}  {r['trades']:6d} {fmt_rs(r['net']):>10} {r['ret_pct']:6.1f} {fmt_rs(r['mdd']):>8}  {rm:>7}")
    return "\n".join(L) + "\n"
