"""Backtest engine for ETF-Strategy-Spec.pdf: weekly rotation + daily reversal entries (NSE ETFs, long only).

Outputs follow the POLARIS layout: equity curve, round-trip trade log, per-leg orders log, current holdings.
Run via run_backtest.py.
"""
import os

import numpy as np
import pandas as pd

import config
from indicators import breadth, score, weekly_profiles, wilder_rsi
from universe import ALL_ETFS, CASH, CORE, REVERSAL, SECTORAL

BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(BASE, config.DATA_FOLDER)


def trade_fee(sym: str, side: str, notional: float, first_sell_today: bool) -> float:
    """Fee for one execution leg under config.COST_MODEL."""
    if config.COST_MODEL == "flat":
        return notional * config.TRANSACTION_COST_BPS / 10_000
    c = config.INDIA_ETF_COSTS
    taxable = notional * (c["brokerage_pct"] + c["exchange_txn_pct"] + c["sebi_fee_pct"])
    fee = taxable * (1 + c["gst_pct"])
    if side == "BUY":
        fee += notional * c["stamp_buy_pct"]
    else:
        if sym not in config.NO_STT_ETFS:
            fee += notional * c["stt_sell_pct"]
        if first_sell_today:
            fee += c["dp_charge_per_sell"]
    return fee


def approx_cost_rate() -> float:
    """Average per-side cost (fees + slippage) used only to size targets so fees don't push cash negative."""
    if config.COST_MODEL == "flat":
        r = config.TRANSACTION_COST_BPS / 10_000
    else:
        c = config.INDIA_ETF_COSTS
        r = (c["brokerage_pct"] + c["exchange_txn_pct"] + c["sebi_fee_pct"]) * (1 + c["gst_pct"]) \
            + (c["stamp_buy_pct"] + c["stt_sell_pct"]) / 2
    return r + config.SLIPPAGE_BPS / 10_000


# ---------------------------------------------------------------- data
def load_inputs(reversal_poc: str = config.REVERSAL_POC_SOURCE):
    d = pd.read_parquet(os.path.join(DATA, "ohlcv_etf_daily.parquet"))
    d = d[d["date"].dt.hour == 0]                       # drop a few stray intraday rows (2015-16)
    d["dt"] = d["date"].dt.tz_localize(None)
    d = d[d["underlying"].isin(ALL_ETFS) & (d["dt"] >= "2021-01-01")]

    cal = pd.DatetimeIndex(sorted(d.loc[d["underlying"] == "NIFTYBEES", "dt"].unique()))
    # Mon-Fri weeks; weekend special sessions (muhurat, budget Saturday) never end a week
    wkday = cal[cal.dayofweek < 5]
    week_end = pd.Series(wkday, index=wkday).groupby(wkday.to_period("W-SUN")).max()
    is_week_end = pd.Series(cal.isin(week_end.values), index=cal)

    px = {f: d.pivot(index="dt", columns="underlying", values=f).reindex(cal)
          for f in ["open", "high", "low", "close", "volume"]}
    traded = px["close"].notna()

    ind = {k: pd.DataFrame(index=cal, columns=ALL_ETFS, dtype=float)
           for k in ["score", "rsi14", "rsi30", "liq", "dd52", "low7"]}
    for s in ALL_ETFS:
        g = d[d["underlying"] == s].set_index("dt").sort_index()
        if g.empty:
            continue
        c = g["close"]
        ind["score"][s] = score(c)
        ind["rsi14"][s] = wilder_rsi(c, 14)
        ind["rsi30"][s] = wilder_rsi(c, 30)
        ind["liq"][s] = (c * g["volume"]).rolling(60, min_periods=60).median()
        ind["dd52"][s] = c / c.rolling(252, min_periods=1).max() - 1
        ind["low7"][s] = g["low"].rolling(7, min_periods=1).min()
    for k in ind:
        ind[k] = ind[k].reindex(cal).ffill()
    close = px["close"].ffill()

    # weekly profiles: 5-min for rotation; reversal from 5-min or daily bars
    poc5, wid5, p80_5 = {}, {}, {}
    pocR, widR, p80R = {}, {}, {}
    for s in ALL_ETFS:
        f = os.path.join(DATA, "5min", f"{s}.parquet")
        if os.path.exists(f):
            b = pd.read_parquet(f)
            b["date"] = b["date"].dt.tz_localize(None)
            wp = weekly_profiles(b, week_end)
            poc5[s] = wp["poc"]
            wid5[s] = wp["va_width"]
            p80_5[s] = wp["va_width"].rolling(52, min_periods=20).quantile(0.8)
        if s in REVERSAL and reversal_poc == "daily":
            b = d[d["underlying"] == s][["dt", "low", "high", "volume"]].rename(columns={"dt": "date"})
            wp = weekly_profiles(b, week_end)
            pocR[s], widR[s] = wp["poc"], wp["va_width"]
            p80R[s] = wp["va_width"].rolling(52, min_periods=20).quantile(0.8)
    if reversal_poc != "daily":
        pocR, widR, p80R = poc5, wid5, p80_5

    def to_daily(m):
        return pd.DataFrame(m).reindex(cal).ffill()

    poc_rot = to_daily(poc5)
    rev = {"poc": to_daily(pocR), "va_width": to_daily(widR), "p80": to_daily(p80R)}

    # breadth from Nifty 50 + Nifty Smallcap 250 constituents (daily close = last 5-min close)
    syms = []
    for f in ["ind_nifty50list.csv", "ind_niftysmallcap250list.csv"]:
        syms += pd.read_csv(os.path.join(DATA, f))["Symbol"].str.strip().tolist()
    sc = {}
    for s in sorted(set(syms)):
        f = os.path.join(DATA, "5min", f"{s}.parquet")
        if os.path.exists(f):
            b = pd.read_parquet(f, columns=["date", "close"])
            sc[s] = b.groupby(b["date"].dt.tz_localize(None).dt.normalize())["close"].last()
    stock_close = pd.DataFrame(sc).reindex(cal)
    b63, b15 = breadth(stock_close, 63), breadth(stock_close, 15)

    return dict(cal=cal, is_week_end=is_week_end, px=px, close=close, traded=traded, ind=ind,
                poc_rot=poc_rot, rev=rev, b63=b63, b15=b15, n_stocks=stock_close.shape[1],
                breadth_count=stock_close.pct_change(63, fill_method=None).notna().sum(axis=1))


# ---------------------------------------------------------------- regime (spec Section 3)
def market_regime(D):
    r14 = D["ind"]["rsi14"]
    trig = (r14["NIFTYBEES"] < 30) | (r14["HDFCSML250"] < 30)
    b63, b15 = D["b63"].ffill(), D["b15"].ffill()
    wash = np.zeros(len(trig), bool)
    on = False
    for i, (t, b) in enumerate(zip(trig.to_numpy(), b63.to_numpy())):
        if t:
            on = True
        elif on and b >= 0:
            on = False
        wash[i] = on
    wash = pd.Series(wash, index=trig.index)
    gauge = b15.where(wash, b63)
    return pd.DataFrame({"rsi14_niftybees": r14["NIFTYBEES"], "rsi14_hdfcsml250": r14["HDFCSML250"],
                         "breadth63": b63, "breadth15": b15, "breadth_stocks": D["breadth_count"],
                         "washout": wash, "gauge": gauge, "risk_on": gauge >= 0})


# ---------------------------------------------------------------- rotation selection (spec 4.1)
def select_rotation(D, reg, t, held):
    ind, close, traded = D["ind"], D["close"], D["traded"]
    sc, r14, poc, c = ind["score"].loc[t], ind["rsi14"].loc[t], D["poc_rot"].loc[t], close.loc[t]

    def ok(s):  # entry filters apply only to ETFs not already held
        return s in held or (r14[s] <= 63 and c[s] >= poc[s])

    risk_on = bool(reg.at[t, "risk_on"])
    if risk_on:
        core = [s for s in CORE if traded.at[t, s] and pd.notna(sc[s])]
        best = max(sc[s] for s in core)
        elig = [s for s in SECTORAL if s not in CORE and traded.at[t, s] and pd.notna(sc[s])
                and ind["liq"].at[t, s] >= config.LIQUIDITY_MIN_TRADED_VALUE]
        if any(sc[s] > best for s in elig):
            mode, n, cand = "top3", 3, core + elig
        else:
            mode, n, cand = "core1", 1, core
        picked = []
        for s in sorted(cand, key=lambda s: -sc[s]):
            if len(picked) == n:
                break
            if ok(s):
                picked.append(s)
        w = {s: 1 / n for s in picked}
    else:
        mode = "risk_off"
        picked = [s for s in ["GOLDBEES", "SILVERBEES"] if traded.at[t, s] and sc[s] > 0 and ok(s)]
        w = {s: 1 / len(picked) for s in picked}
    return w, mode


# ---------------------------------------------------------------- engine
def run_backtest(D, reg, with_reversal=True):
    cal, px, close, ind, rev = D["cal"], D["px"], D["close"], D["ind"], D["rev"]
    i0 = cal.searchsorted(pd.Timestamp(config.BACKTEST_START_DATE))
    i1 = cal.searchsorted(pd.Timestamp(config.BACKTEST_END_DATE), side="right")

    shares = {"rotation": {}, "reversal": {}}   # sleeve -> {symbol: shares}
    cash = [float(config.CAPITAL)]
    rpos = {}            # reversal setup details: sym -> dict(kind, entry_i, entry_px, stop, target)
    cur_w = None         # current rotation target weights
    pending = None       # (weights, mode, signal date) executes next weekday session
    last_os_exit = {}    # sym -> calendar index of last oversold-reclaim exit
    orders, round_trips, lifecycles = [], [], {}
    equity = []
    sold_today = set()   # (date, symbol) already charged a DP fee
    SLIP = config.SLIPPAGE_BPS / 10_000
    RATE = approx_cost_rate()

    def mv(sleeve, t):
        return sum(q * close.at[t, s] for s, q in shares[sleeve].items())

    def update_lifecycle(key, date, i, reason, before, after, fill, fee, setup):
        lot = lifecycles.get(key)
        sleeve, sym = key
        if lot is None:
            lifecycles[key] = dict(entry_date=date, entry_index=i, entry_price=fill, cost_basis=after * fill,
                                   shares=after, allocated=after * fill, realized_pnl=0.0, fees=fee, setup=setup)
            return
        if after <= 1e-9:
            avg = lot["cost_basis"] / lot["shares"]
            pnl = lot["realized_pnl"] + (fill - avg) * before - lot["fees"] - fee
            round_trips.append(dict(symbol=sym, entry_date=lot["entry_date"], entry_price=round(lot["entry_price"], 4),
                                    exit_date=date, exit_price=round(fill, 4), shares=round(before, 4),
                                    allocated=round(lot["allocated"], 2), pnl=round(pnl, 2),
                                    pnl_pct=round(100 * pnl / lot["allocated"], 2), days_held=i - lot["entry_index"],
                                    exit_reason=reason, sleeve=sleeve, setup=lot["setup"]))
            del lifecycles[key]
            return
        if after > before:
            lot["cost_basis"] += (after - before) * fill
        else:
            avg = lot["cost_basis"] / lot["shares"]
            lot["realized_pnl"] += (fill - avg) * (before - after)
            lot["cost_basis"] = avg * after
        lot["shares"] = after
        lot["fees"] += fee

    def trade_to(date, i, sleeve, sym, target, price, reason, setup=""):
        cur = shares[sleeve].get(sym, 0.0)
        delta = target - cur
        if abs(delta) * price < 1e-6:
            return
        side = "BUY" if delta > 0 else "SELL"
        fill = price * (1 + SLIP) if side == "BUY" else price * (1 - SLIP)
        notional = abs(delta) * fill
        fee = trade_fee(sym, side, notional, side == "SELL" and (date, sym) not in sold_today)
        if side == "SELL":
            sold_today.add((date, sym))
        cash[0] += (-notional - fee) if side == "BUY" else (notional - fee)
        if target <= 1e-9:
            shares[sleeve].pop(sym, None)
        else:
            shares[sleeve][sym] = target
        orders.append(dict(date=date, symbol=sym, side=side, reason=reason, shares=round(abs(delta), 4),
                           fill_price=round(fill, 4), notional=round(notional, 2), fee=round(fee, 2),
                           sleeve=sleeve))
        update_lifecycle((sleeve, sym), date, i, reason, cur, target, fill, fee, setup)

    # reversal signal inputs (spec 4.2)
    if with_reversal:
        rC = close[REVERSAL]
        poc = rev["poc"][REVERSAL]
        cross = (rC > poc) & (rC.shift(1) <= poc.shift(1))
        idx = pd.DataFrame(np.arange(len(cal))[:, None].repeat(len(REVERSAL), 1), index=cal, columns=REVERSAL)
        last_low_rsi = idx.where(ind["rsi30"][REVERSAL] < 37).ffill()
        dd = ind["dd52"][REVERSAL]
        pull_ok = (dd <= -0.20) & (dd >= -0.30) & (rev["va_width"][REVERSAL] <= rev["p80"][REVERSAL])

    for i in range(i0, i1):
        t = cal[i]
        if i > i0:
            cash[0] *= (1 + config.CASH_RATE) ** ((t - cal[i - 1]).days / 365)
        rev_changed, exited = False, set()
        rot_cash_before = cash[0]  # cash belonging to the rotation sleeve (all cash, outside exit proceeds)

        # 1) reversal exits (spec 6)
        for s in list(rpos):
            p = rpos[s]
            n_held = i - p["entry_i"]
            o, h, l, c = (px[k].at[t, s] for k in ["open", "high", "low", "close"])
            c = close.at[t, s] if pd.isna(c) else c
            exit_px = reason = None
            if p["kind"] == "oversold":
                if pd.notna(l) and l <= p["stop"]:
                    exit_px, reason = (c if h < p["stop"] else p["stop"]), "STOP_LOSS_EXIT"
                elif pd.notna(h) and h >= p["target"]:
                    exit_px, reason = max(p["target"], o), "TARGET_EXIT"
                elif n_held >= 60:
                    exit_px, reason = c, "TIME_EXIT"
            elif n_held >= 7:
                exit_px, reason = c, "TIME_EXIT"
            if exit_px is not None:
                trade_to(t, i, "reversal", s, 0.0, exit_px, reason)
                if p["kind"] == "oversold":
                    last_os_exit[s] = i
                del rpos[s]
                exited.add(s)
                rev_changed = True
        exit_proceeds = cash[0] - rot_cash_before

        # 2) reversal entries at today's close
        new_rev = {}
        if with_reversal:
            for s in REVERSAL:
                if s in rpos or s in exited or not cross.at[t, s] or not D["traded"].at[t, s]:
                    continue
                lr = last_low_rsi.at[t, s]
                e = close.at[t, s]
                if pd.notna(lr) and i - lr <= 4 and lr > last_os_exit.get(s, -1):
                    stop = ind["low7"].at[t, s]
                    new_rev[s] = dict(kind="oversold", entry_i=i, entry_px=e, stop=stop, target=e + 3 * (e - stop))
                elif pull_ok.at[t, s]:
                    new_rev[s] = dict(kind="pullback", entry_i=i, entry_px=e, stop=np.nan, target=np.nan)
            rev_changed |= bool(new_rev)

        # 3) rotation order from last week's signal (next weekday session)
        rot_changed = False
        if pending is not None and t.dayofweek < 5:
            w, mode, sig_t = pending
            pending = None
            if cur_w is None or w != cur_w:
                rot_changed, cur_w = True, w

        # 4) capital allocation at today's close (spec 5 & 7)
        if rot_changed or rev_changed:
            nav = mv("rotation", t) + mv("reversal", t) + cash[0]
            rot_sleeve = mv("rotation", t) + cash[0] - exit_proceeds
            all_rev = {**rpos, **new_rev}
            if rev_changed:
                rev_tgt = {s: 0.5 * nav / len(all_rev) for s in all_rev} if all_rev else {}
            else:
                rev_tgt = {s: q * close.at[t, s] for s, q in shares["reversal"].items()}
            T = nav - sum(rev_tgt.values())
            if rot_changed:
                rot_tgt = {s: T * wt for s, wt in cur_w.items()}
            else:
                k = T / rot_sleeve
                rot_tgt = {s: q * close.at[t, s] * k for s, q in shares["rotation"].items()}

            # shrink targets so the fees of this rebalance are paid out of NAV (no negative cash)
            def fees(scale):
                f = sum(abs(v * scale - shares["rotation"].get(s, 0) * close.at[t, s]) for s, v in rot_tgt.items())
                f += sum(q * close.at[t, s] for s, q in shares["rotation"].items() if s not in rot_tgt)
                f += sum(abs(v * scale - shares["reversal"].get(s, 0) * close.at[t, s]) for s, v in rev_tgt.items())
                return f * RATE
            scale = (nav - fees((nav - fees(1.0)) / nav)) / nav

            rot_reason = "REBALANCE" if rot_changed else ("REVERSAL_SHIFT" if all_rev else "REVERSAL_RELEASE")
            legs = []
            for s in set(shares["rotation"]) | set(rot_tgt):
                tgt = rot_tgt.get(s, 0.0) * scale / close.at[t, s]
                cur = shares["rotation"].get(s, 0.0)
                reason = ("ENTRY" if cur == 0 else "REBALANCE_EXIT" if tgt == 0
                          else f"{rot_reason}_TOPUP" if tgt > cur else f"{rot_reason}_TRIM")
                legs.append(("rotation", s, tgt, reason, ""))
            for s, v in rev_tgt.items():
                tgt = v * scale / close.at[t, s]
                cur = shares["reversal"].get(s, 0.0)
                reason = "ENTRY" if cur == 0 else ("REVERSAL_RESPLIT_TOPUP" if tgt > cur else "REVERSAL_RESPLIT_TRIM")
                legs.append(("reversal", s, tgt, reason, all_rev[s]["kind"]))
            # sells first, then buys
            legs.sort(key=lambda x: x[2] - shares[x[0]].get(x[1], 0.0))
            for sleeve, s, tgt, reason, setup in legs:
                trade_to(t, i, sleeve, s, tgt, close.at[t, s], reason, setup)
            rpos.update(new_rev)

        # 5) weekly signal at the close of the last weekday session of the week
        if D["is_week_end"].at[t] and i < i1 - 1:
            w, mode = select_rotation(D, reg, t, set(shares["rotation"]))
            pending = (w, mode, t)

        rv, rr = mv("rotation", t), mv("reversal", t)
        pv = rv + rr + cash[0]
        equity.append(dict(date=t, portfolio_value=pv, cash=cash[0],
                           num_holdings=len(shares["rotation"]) + len(shares["reversal"]),
                           rotation_value=rv, reversal_value=rr, num_reversal=len(shares["reversal"]),
                           rotation_mode=mode if rot_changed else None,
                           holdings=" ".join(sorted(shares["rotation"])) or CASH,
                           reversal_holdings=" ".join(sorted(shares["reversal"])),
                           gauge=reg.at[t, "gauge"], washout=bool(reg.at[t, "washout"]),
                           risk_on=bool(reg.at[t, "risk_on"]),
                           exposure=(rv + rr) / pv))

    # still-open positions -> OPEN_AT_END rows + current holdings (POLARIS format)
    last_date, last_i = cal[i1 - 1], i1 - 1
    pv = equity[-1]["portfolio_value"]
    current = []
    for (sleeve, sym), lot in lifecycles.items():
        price = close.at[last_date, sym]
        avg = lot["cost_basis"] / lot["shares"]
        unreal = (price - avg) * lot["shares"]
        pnl = lot["realized_pnl"] + unreal - lot["fees"]
        round_trips.append(dict(symbol=sym, entry_date=lot["entry_date"], entry_price=round(lot["entry_price"], 4),
                                exit_date=last_date, exit_price=round(price, 4), shares=round(lot["shares"], 4),
                                allocated=round(lot["allocated"], 2), pnl=round(pnl, 2),
                                pnl_pct=round(100 * pnl / lot["allocated"], 2), days_held="open",
                                exit_reason="OPEN_AT_END", sleeve=sleeve, setup=lot["setup"]))
        current.append(dict(date_yymmdd=last_date.strftime("%Y-%m-%d"), symbol=sym, quantity=round(lot["shares"], 4),
                            avg_entry_price=round(avg, 4), invested=round(avg * lot["shares"], 2),
                            unrealized_pnl=round(unreal, 2), allocation=round(100 * lot["shares"] * price / pv, 2),
                            is_rebalancing=bool(D["is_week_end"].at[last_date]), sleeve=sleeve))

    equity_df = pd.DataFrame(equity).set_index("date")
    equity_df["rotation_mode"] = equity_df["rotation_mode"].ffill()
    equity_df["daily_return"] = equity_df["portfolio_value"].pct_change()
    trade_log_df = pd.DataFrame(round_trips).sort_values("entry_date").reset_index(drop=True)
    orders_df = pd.DataFrame(orders)
    holdings_df = pd.DataFrame(current, columns=["date_yymmdd", "symbol", "quantity", "avg_entry_price", "invested",
                                                 "unrealized_pnl", "allocation", "is_rebalancing", "sleeve"]
                               ).sort_values("symbol").reset_index(drop=True)
    return equity_df, trade_log_df, orders_df, holdings_df
