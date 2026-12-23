"""Backtest engine for ETF Rotation Study.pdf (adopted 'daily v2' rules).

Core switch (NIFTYBEES / HDFCSML250 / SILVERBEES / GOLDBEES, 100% in one, -7% stop) else up to 3 sector
breakouts (1/3 each), else cash (LIQUID565). Supertrend(10,3) + monthly value-area-high on ratio lines.
Friday decision -> trade at the next session's close; stop / Supertrend exits at the next session's open.

Outputs follow the etf_strategy layout: equity curve, round-trip trade log, per-leg orders log, current holdings,
plus the Friday decision table. Run via run_backtest.py.
"""
import io
import os

import boto3
import numpy as np
import pandas as pd

import config
from indicators import (monthly_levels, monthly_value_area, ratio_candles, recent_cross, supertrend,
                        weekly_levels, weekly_value_area)
from universe import ALL_ETFS, BENCH, CORE, SECTORS


# ---------------------------------------------------------------- costs
def trade_fee(sym: str, side: str, notional: float, first_sell_today: bool) -> float:
    if config.COST_MODEL == "flat":
        return notional * config.TRANSACTION_COST_BPS / 10_000
    c = config.INDIA_ETF_COSTS
    fee = notional * (c["brokerage_pct"] + c["exchange_txn_pct"] + c["sebi_fee_pct"]) * (1 + c["gst_pct"])
    if side == "BUY":
        fee += notional * c["stamp_buy_pct"]
    else:
        if sym not in config.NO_STT_ETFS:
            fee += notional * c["stt_sell_pct"]
        if first_sell_today:
            fee += c["dp_charge_per_sell"]
    return fee


def buy_cost_rate() -> float:
    if config.COST_MODEL == "flat":
        r = config.TRANSACTION_COST_BPS / 10_000
    else:
        c = config.INDIA_ETF_COSTS
        r = (c["brokerage_pct"] + c["exchange_txn_pct"] + c["sebi_fee_pct"]) * (1 + c["gst_pct"]) + c["stamp_buy_pct"]
    return r + config.SLIPPAGE_BPS / 10_000


# ---------------------------------------------------------------- data
COLS = ["date", "open", "high", "low", "close", "volume"]


def _fetch_s3(s3, sym: str):
    """5-min bars of one ETF from S3, or None if the key does not exist."""
    try:
        body = s3.get_object(Bucket=config.S3_BUCKET, Key=f"{config.FIVE_MIN_S3_PREFIX}{sym}.NSE.5min.parquet")["Body"]
    except s3.exceptions.NoSuchKey:
        return None
    return pd.read_parquet(io.BytesIO(body.read()), columns=COLS)


def _read_bars(sym: str, s3):
    if config.DATA_SOURCE == "s3":
        return _fetch_s3(s3, sym)
    for d in config.FIVE_MIN_DIRS:
        f = os.path.join(d, f"{sym}.parquet")
        if os.path.exists(f):
            return pd.read_parquet(f, columns=COLS)
    b = _fetch_s3(s3, sym)                       # local mode: download a missing file once and cache it
    if b is not None:
        os.makedirs(config.FIVE_MIN_DIRS[0], exist_ok=True)
        b.to_parquet(os.path.join(config.FIVE_MIN_DIRS[0], f"{sym}.parquet"))
    return b


def _load_5min(sym: str, s3, daily_fb):
    b = _read_bars(sym, s3)
    if b is not None:
        b["date"] = b["date"].dt.tz_localize(None)
        return b, "5min"
    # fallback: two pseudo bars per day from the daily candle (open at 09:15, close + volume at 15:25)
    if daily_fb[0] is None:
        d = pd.read_parquet(config.DAILY_FALLBACK)
        daily_fb[0] = d[d["date"].dt.hour == 0]
    g = daily_fb[0][daily_fb[0]["underlying"] == sym]
    if g.empty:
        return None, "missing"
    day = g["date"].dt.tz_localize(None).dt.normalize()
    o = pd.DataFrame({"date": day + pd.Timedelta("9h15min"), "open": g["open"].values, "high": g["open"].values,
                      "low": g["open"].values, "close": g["open"].values, "volume": 0.0})
    c = pd.DataFrame({"date": day + pd.Timedelta("15h25min"), "open": g["close"].values, "high": g["close"].values,
                      "low": g["close"].values, "close": g["close"].values, "volume": g["volume"].values.astype(float)})
    return pd.concat([o, c]).sort_values("date").reset_index(drop=True), "daily-fallback"


def load_inputs():
    s3 = boto3.client("s3", region_name=os.environ.get("AWS_REGION"))
    daily_fb = [None]                            # loaded lazily, only if an ETF has no 5-min file
    bars, source = {}, {}
    for s in ALL_ETFS:
        b, src = _load_5min(s, s3, daily_fb)
        source[s] = src
        if b is not None:
            bars[s] = b[b["date"] <= pd.Timestamp(config.BACKTEST_END_DATE) + pd.Timedelta("1D")]

    cal = pd.DatetimeIndex(sorted(bars[BENCH]["date"].dt.normalize().unique()))
    cal = cal[cal <= pd.Timestamp(config.BACKTEST_END_DATE)]
    long = pd.concat([b.assign(sym=s) for s, b in bars.items()])
    long = long[long["date"].dt.normalize().isin(cal)]
    c5 = long.pivot_table(index="date", columns="sym", values="close", aggfunc="last").reindex(columns=ALL_ETFS)
    v5 = long.pivot_table(index="date", columns="sym", values="volume", aggfunc="sum").reindex(columns=ALL_ETFS)
    o5 = long.pivot_table(index="date", columns="sym", values="open", aggfunc="first").reindex(index=c5.index,
                                                                                            columns=ALL_ETFS)
    day5 = pd.Series(c5.index.normalize(), index=c5.index)
    c5f = c5.groupby(day5.values).ffill()        # align legs inside a session only (no stale cross-day prices)

    # tradable daily candles (open = first 5-min open, close = last 5-min close)
    g = long.groupby(["sym", long["date"].dt.normalize()])
    px_open = g["open"].first().unstack(0).reindex(index=cal, columns=ALL_ETFS)
    px_close = g["close"].last().unstack(0).reindex(index=cal, columns=ALL_ETFS)
    traded = px_close.notna()
    hist = traded.cumsum()
    close = px_close.ffill()

    cash_idx = 100 * (1 + config.CASH_RATE) ** ((cal - pd.Timestamp(config.CASH_BASE_DATE)).days / 365)
    cash_idx = pd.Series(cash_idx, index=cal)
    cash5 = day5.map(cash_idx)

    monthly_va = []                              # monthly volume profile (POC / VAH / VAL) of every ratio line
    weekly_va = []                               # weekly volume profile of every ratio line (profit exit)

    def line(key, num: pd.Series, den: pd.Series, vol: pd.Series = None):
        r = num / den
        cand = ratio_candles(r, day5.values).reindex(cal)
        st = supertrend(cand)
        out = {"open": cand["open"], "high": cand["high"], "low": cand["low"], "close": cand["close"],
               "tr": st["tr"], "atr": st["atr"], "upper_band": st["upper_band"], "lower_band": st["lower_band"],
               "st": st["st"].ffill(), "dir": st["dir"].ffill()}
        if vol is not None:
            va = monthly_value_area(r, vol)
            monthly_va.append(va.assign(numerator=key[0], denominator=key[1]))
            lv = monthly_levels(va, cal)
            out["poc"], out["vah"], out["val"] = lv["poc"], lv["vah"], lv["val"]
            out["va_start_date"], out["va_end_date"] = lv["va_start_date"], lv["va_end_date"]
            out["cross"] = recent_cross(cand["close"], out["vah"])
            wva = weekly_value_area(r, vol)
            weekly_va.append(wva.assign(numerator=key[0], denominator=key[1]))
            wl = weekly_levels(wva, cal)
            out["wk_poc"], out["wk_vah"], out["wk_val"] = wl["poc"], wl["vah"], wl["val"]
            out["wk_start_date"], out["wk_end_date"] = wl["va_start_date"], wl["va_end_date"]
        return pd.DataFrame(out)

    lines = {}
    for x in CORE:
        lines[(x, "CASH")] = line((x, "CASH"), c5f[x], cash5, v5[x])
        for y in CORE:
            if y != x:
                lines[(x, y)] = line((x, y), c5f[x], c5f[y])
    for s in SECTORS:
        lines[(s, BENCH)] = line((s, BENCH), c5f[s], c5f[BENCH], v5[s])

    core_hourly = hourly_core_exit(c5f, o5, cash5, day5) if config.CORE_ST_EXIT_TF == "hourly" else {}

    price_levels = {}
    for s in ALL_ETFS:
        pva = monthly_value_area(c5f[s], v5[s])
        monthly_va.append(pva.assign(numerator=s, denominator="PRICE"))
        price_levels[s] = monthly_levels(pva, cal)

    ret61 = close / close.shift(config.CORE_RANK_LOOKBACK) - 1
    vol20 = px_close.pct_change(fill_method=None).rolling(config.VOL_LOOKBACK, min_periods=config.VOL_LOOKBACK).std()

    wk = cal[cal.dayofweek < 5]
    week_end = pd.Series(wk, index=wk).groupby(wk.to_period("W-SUN")).max()
    # the data's last (possibly incomplete) week: its last session is a decision day only if it is a Friday,
    # otherwise e.g. a Thursday cut-off would be treated as the Friday decision
    if len(week_end) and week_end.iloc[-1].dayofweek != 4:
        week_end = week_end.iloc[:-1]
    is_week_end = pd.Series(cal.isin(week_end.values), index=cal)
    return dict(cal=cal, px_open=px_open, px_close=px_close, close=close, traded=traded, hist=hist,
                cash_idx=cash_idx, lines=lines, price_levels=price_levels, ret61=ret61, vol20=vol20,
                is_week_end=is_week_end, source=source, core_hourly=core_hourly, monthly_va=pd.concat(monthly_va, ignore_index=True),
                weekly_va=pd.concat(weekly_va, ignore_index=True))


def hourly_core_exit(c5f, o5, cash5, day5):
    """Hourly core exit table per core ETF X, one row per hourly candle (index = candle start).

    Hourly candles of each 5-min ratio line X/CASH and X/Y (other cores): 09:15-10:15, ..., 15:15-15:30
    (open/close = first/last 5-min ratio, high/low = max/min). Supertrend(CORE_HOURLY_ST_PERIOD, _FACTOR) runs on these hourly candles
    (continuous across sessions). n_down = number of X's ratio lines whose hourly Supertrend is down at the
    candle's close; next_open = X's price at the open of the next hourly candle of the same session (NaN after
    the session's last candle -> the exit then happens at the next session's open)."""
    ts = c5f.index
    day = pd.DatetimeIndex(day5.values)
    start = day + pd.Timedelta("9h15min")
    off = pd.Series(ts - start).clip(lower=pd.Timedelta(0))
    bucket = start + pd.TimedeltaIndex(off.dt.floor("1h"))
    out = {}
    for x in CORE:
        dens = {"CASH": cash5}
        dens.update({y: c5f[y] for y in CORE if y != x})
        cols, down = {}, []
        for y, den in dens.items():
            cand = ratio_candles(c5f[x] / den, bucket)
            st = supertrend(cand, config.CORE_HOURLY_ST_PERIOD, config.CORE_HOURLY_ST_FACTOR)
            cols[f"{x}/{y}_close"] = cand["close"]
            cols[f"{x}/{y}_supertrend"] = st["st"]
            cols[f"{x}/{y}_dir"] = st["dir"]
            down.append(st["dir"] == -1)
        h = pd.DataFrame(cols)
        h.index.name = "hour"
        h["n_down"] = sum(d.astype(int) for d in down)
        h["day"] = h.index.normalize()
        h["etf_open"] = o5[x].groupby(bucket).first().reindex(h.index)
        h["next_hour"] = pd.Series(h.index, index=h.index).groupby(h["day"]).shift(-1)
        h["next_open"] = h.groupby("day")["etf_open"].shift(-1)
        out[x] = h
    return out


# ---------------------------------------------------------------- calculation tables (for saving)
def calculation_tables(D):
    """All intermediate calculations as flat tables:
      ratio_indicators  - every ratio line, every session: ratio OHLC, TR/ATR, Supertrend bands / value / direction,
                          previous month's POC / VAH / VAL + date window, 5-day cross flag
      monthly_value_area - every ratio & price line with volume, every month: POC / VAH / VAL, date window,
                          POC bin, value-area %, bars
      etf_daily         - every ETF, every session: open / close, sessions of history, 61-day return, 20-day vol,
                          price POC / VAH / VAL + date window, cash (LIQUID565) index, Friday decision-day flag
    """
    cols = ["date", "line", "numerator", "denominator", "leg", "open", "high", "low", "close", "tr", "atr",
            "upper_band", "lower_band", "supertrend", "st_dir", "poc", "vah", "val", "va_start_date", "va_end_date",
            "close_above_vah", "cross_5d", "wk_poc", "wk_vah", "wk_val", "wk_start_date", "wk_end_date",
            "close_below_wk_vah"]
    parts = []
    for (num, den), df in D["lines"].items():
        f = df.rename(columns={"st": "supertrend", "dir": "st_dir", "cross": "cross_5d"}).copy()
        for c in ["poc", "vah", "val", "va_start_date", "va_end_date", "cross_5d",
                  "wk_poc", "wk_vah", "wk_val", "wk_start_date", "wk_end_date"]:
            if c not in f:
                f[c] = np.nan
        f["close_above_vah"] = (f["close"] > f["vah"]).where(f["vah"].notna())
        f["close_below_wk_vah"] = (f["close"] < f["wk_vah"]).where(f["wk_vah"].notna())
        f["numerator"], f["denominator"], f["line"] = num, den, f"{num}/{den}"
        f["leg"] = "core_vs_cash" if den == "CASH" else ("sector" if num in SECTORS else "core_vs_core")
        f = f[f["close"].notna()]
        parts.append(f.rename_axis("date").reset_index()[cols])
    ratio = pd.concat(parts, ignore_index=True).sort_values(["date", "line"]).reset_index(drop=True)

    mva = D["monthly_va"].copy()
    mva["line"] = mva["numerator"] + "/" + mva["denominator"]
    mva["month"], mva["applies_to"] = mva["month"].astype(str), mva["applies_to"].astype(str)
    mva = mva[["line", "numerator", "denominator", "month", "applies_to", "va_start_date", "va_end_date",
               "poc", "vah", "val", "poc_bin_low", "poc_bin_high", "va_volume_pct", "bars", "volume"]
              ].sort_values(["line", "month"]).reset_index(drop=True)

    daily = pd.concat({"open": D["px_open"], "close": D["px_close"], "history_sessions": D["hist"],
                       "ret61": D["ret61"], "vol20": D["vol20"]}, axis=1).stack(future_stack=True)
    daily.index.names = ["date", "etf"]
    daily = daily.reset_index()
    daily = daily[daily["close"].notna() | daily["history_sessions"].gt(0)]
    daily["usable"] = daily["history_sessions"] >= config.MIN_HISTORY
    daily["cash_index"] = daily["date"].map(D["cash_idx"])
    daily["is_decision_day"] = daily["date"].map(D["is_week_end"])
    pl_df = pd.concat(D["price_levels"], names=["etf", "date"]).rename(
        columns={"poc": "price_poc", "vah": "price_vah", "val": "price_val"}
    ).reset_index()
    daily = daily.merge(pl_df, on=["date", "etf"], how="left")
    wva = D["weekly_va"].copy()
    wva["line"] = wva["numerator"] + "/" + wva["denominator"]
    wva["week"] = wva["week"].map(lambda p: p.start_time.date())          # Monday of the profile week
    wva["applies_to"] = wva["applies_to"].map(lambda p: p.start_time.date())
    wva = wva[["line", "numerator", "denominator", "week", "applies_to", "va_start_date", "va_end_date",
               "poc", "vah", "val", "poc_bin_low", "poc_bin_high", "va_volume_pct", "bars", "volume"]
              ].sort_values(["line", "week"]).reset_index(drop=True)
    tables = {"ratio_indicators.csv": ratio, "monthly_value_area.csv": mva, "weekly_value_area.csv": wva,
              "etf_daily.csv": daily}
    if D.get("core_hourly"):
        tables["core_hourly_exit.csv"] = pd.concat(
            {x: h.drop(columns="day").rename(columns=lambda c: c.replace(f"{x}/", "")) for x, h in D["core_hourly"].items()},
            names=["etf", "hour"]).reset_index()
    return tables


# ---------------------------------------------------------------- Friday decision (study 3.3)
def decide(D, t, held: dict, use_core=True, use_sectors=True):
    """held: sym -> leg for positions still held after today's exit checks. Returns (weights, mode, rows)."""
    L, PL, ok = D["lines"], D["price_levels"], (D["hist"].loc[t] >= config.MIN_HISTORY)
    rows = []
    avail_core = [x for x in CORE if ok[x]]

    def up(key):
        return L[key].at[t, "dir"] == 1

    core_q, core_info = [], {}
    for x in avail_core:
        a = up((x, "CASH"))
        cross = bool(L[(x, "CASH")].at[t, "cross"])
        outp = all(up((x, y)) for y in avail_core if y != x)
        core_info[x] = (a, cross, outp)
        k, pl = L[(x, "CASH")], PL[x]
        rows.append(dict(date=t, etf=x, leg="core", ratio=k.at[t, "close"],
                         supertrend=k.at[t, "st"], st_dir=k.at[t, "dir"],
                         poc=k.at[t, "poc"], vah=k.at[t, "vah"], val=k.at[t, "val"], wk_vah=k.at[t, "wk_vah"],
                         price=D["px_close"].at[t, x],
                         price_poc=pl.at[t, "poc"], price_vah=pl.at[t, "vah"], price_val=pl.at[t, "val"],
                         va_start_date=k.at[t, "va_start_date"], va_end_date=k.at[t, "va_end_date"],
                         cross_5d=cross, outperforms_all=outp,
                         ret61=D["ret61"].at[t, x], vol20=np.nan, held=x in held,
                         qualifies=a and cross and outp, keep=(x in held) and a and outp))
        if a and cross and outp:
            core_q.append(x)

    held_core = [x for x, leg in held.items() if leg == "core"]
    if use_core and held_core and all(core_info.get(x, (False,) * 3)[0] and core_info[x][2] for x in held_core):
        x = held_core[0]
        return {x: 1.0}, "core", rows, x
    if use_core and core_q:
        x = max(core_q, key=lambda s: D["ret61"].at[t, s])
        return {x: 1.0}, "core", rows, x

    kept, cands = [], []
    for s in SECTORS:
        if not ok[s]:
            continue
        k, pl = L[(s, BENCH)], PL[s]
        a, cross = k.at[t, "dir"] == 1, bool(k.at[t, "cross"])
        rows.append(dict(date=t, etf=s, leg="sector", ratio=k.at[t, "close"], supertrend=k.at[t, "st"],
                         st_dir=k.at[t, "dir"], poc=k.at[t, "poc"], vah=k.at[t, "vah"], val=k.at[t, "val"],
                         wk_vah=k.at[t, "wk_vah"], price=D["px_close"].at[t, s],
                         price_poc=pl.at[t, "poc"], price_vah=pl.at[t, "vah"], price_val=pl.at[t, "val"],
                         va_start_date=k.at[t, "va_start_date"], va_end_date=k.at[t, "va_end_date"],
                         cross_5d=cross, outperforms_all=np.nan,
                         ret61=np.nan, vol20=D["vol20"].at[t, s], held=s in held, qualifies=a and cross,
                         keep=(s in held) and a))
        if held.get(s) == "sector" and a:
            kept.append(s)
        elif a and cross and s not in held:
            cands.append(s)
    if not use_sectors:
        return {}, "cash", rows, None
    cands.sort(key=lambda s: D["vol20"].at[t, s] if pd.notna(D["vol20"].at[t, s]) else np.inf)
    picked = kept + cands[:max(0, config.MAX_SECTORS - len(kept))]
    if not picked:
        return {}, "cash", rows, None
    return {s: 1 / config.MAX_SECTORS for s in picked}, "sectors", rows, None


# ---------------------------------------------------------------- engine
def run_backtest(D, use_core=True, use_sectors=True):
    cal, op, cl, close, lines = D["cal"], D["px_open"], D["px_close"], D["close"], D["lines"]
    i0 = cal.searchsorted(pd.Timestamp(config.BACKTEST_START_DATE))
    i1 = cal.searchsorted(pd.Timestamp(config.BACKTEST_END_DATE), side="right") - 1
    SLIP, BUY_RATE = config.SLIPPAGE_BPS / 10_000, buy_cost_rate()

    cash = float(config.CAPITAL)
    pos = {}                 # sym -> dict(leg, shares, entry_date, entry_i, entry_px, cost, invested, realized, fees)
    orders, trades, signals, equity = [], [], [], []
    open_exits = {}          # sym -> reason, executed at the next session's open
    pending = None           # (exec index, weights, mode, decision date)
    sold_today = set()
    mode = "cash"
    MTF_DAILY = config.MTF_RATE_PER_LAKH_PER_DAY / 100_000
    mtf_paid = 0.0           # cumulative MTF interest

    def price(sym, i, field):
        p = (op if field == "open" else cl).iat[i, cl.columns.get_loc(sym)]
        return close.iat[i, cl.columns.get_loc(sym)] if pd.isna(p) else p

    def trade(i, sym, qty, px, reason, leg=None, when=None):
        """qty > 0 buy, < 0 sell."""
        nonlocal cash
        t = cal[i]
        side = "BUY" if qty > 0 else "SELL"
        fill = px * (1 + SLIP) if side == "BUY" else px * (1 - SLIP)
        notional = abs(qty) * fill
        fee = trade_fee(sym, side, notional, side == "SELL" and (t, sym) not in sold_today)
        if side == "SELL":
            sold_today.add((t, sym))
            cash += notional - fee
        else:
            cash -= notional + fee
        orders.append(dict(date=t, time=when, symbol=sym, side=side, reason=reason, shares=round(abs(qty), 4),
                           fill_price=round(fill, 4), notional=round(notional, 2), fee=round(fee, 2),
                           leg=leg or pos[sym]["leg"]))
        p = pos.get(sym)
        if side == "BUY":
            if p is None:
                pos[sym] = dict(leg=leg, shares=qty, entry_date=t, entry_i=i, entry_px=fill, cost=notional + fee,
                                cost_ex=notional, invested=notional + fee, realized=0.0, fees=fee)
            else:
                p["shares"] += qty
                p["cost"] += notional + fee
                p["cost_ex"] += notional
                p["invested"] += notional + fee
                p["fees"] += fee
            return
        frac = min(1.0, -qty / p["shares"])
        p["realized"] += notional - fee - p["cost"] * frac
        p["cost"] *= 1 - frac
        p["cost_ex"] *= 1 - frac
        p["shares"] += qty
        p["fees"] += fee
        if p["shares"] <= 1e-9:
            trades.append(dict(symbol=sym, leg=p["leg"], entry_date=p["entry_date"].date(),
                               entry_price=round(p["entry_px"], 4), exit_date=t.date(), exit_price=round(fill, 4),
                               invested=round(p["invested"], 2), pnl=round(p["realized"], 2),
                               pnl_pct=round(100 * p["realized"] / p["invested"], 2),
                               days_held=(t - p["entry_date"]).days, sessions_held=i - p["entry_i"],
                               exit_reason=reason, fees=round(p["fees"], 2)))
            del pos[sym]

    for i in range(i0, i1 + 1):
        t = cal[i]
        if i > i0:
            if cash >= 0:
                cash *= D["cash_idx"].iat[i] / D["cash_idx"].iat[i - 1]
            else:   # borrowed via MTF: interest for every calendar day since the previous session
                interest = -cash * MTF_DAILY * (t - cal[i - 1]).days
                cash -= interest
                mtf_paid += interest

        # 1) stop / Supertrend exits at this session's open (signal at the previous close)
        for sym, reason in list(open_exits.items()):
            if sym in pos:
                trade(i, sym, -pos[sym]["shares"], price(sym, i, "open"), reason, when="09:15")
        open_exits = {}

        # 1b) hourly core exit: at the first hourly close today where >= CORE_ST_EXIT_MIN of the core ETF's ratio
        #     lines are below their hourly Supertrend -> sell at the next hourly candle's open (same session)
        hourly_exited = set()
        if config.CORE_ST_EXIT_MIN and config.CORE_ST_EXIT_TF == "hourly":
            for s, p in list(pos.items()):
                if p["leg"] != "core":
                    continue
                h = D["core_hourly"][s]
                h = h[(h["day"] == t) & (h["n_down"] >= config.CORE_ST_EXIT_MIN) & h["next_open"].notna()]
                if len(h):
                    trade(i, s, -p["shares"], h["next_open"].iat[0], "core ratios < hourly Supertrend",
                          when=h["next_hour"].iat[0].strftime("%H:%M"))
                    hourly_exited.add(s)

        # 2) Friday decision executed at this session's close
        executed = False
        if pending is not None and pending[0] == i:
            _, w, mode, _ = pending
            w = {s: v for s, v in w.items() if s not in hourly_exited}   # no re-buy of an ETF exited earlier today
            pending, executed = None, True
            nav = cash + sum(p["shares"] * price(s, i, "close") for s, p in pos.items())
            for s in [s for s in pos if s not in w]:
                trade(i, s, -pos[s]["shares"], price(s, i, "close"), "rebalance")
            buys = {}
            for s, wt in w.items():
                px = price(s, i, "close")
                tgt = wt * nav * config.LEVERAGE
                cur = pos[s]["shares"] * px if s in pos else 0.0
                if s in pos and abs(tgt - cur) < config.DRIFT_TOLERANCE * nav:
                    continue
                if tgt < cur:
                    trade(i, s, -(cur - tgt) / px, px, "rebalance_trim")
                else:
                    buys[s] = tgt - cur
            need = sum(buys.values()) * (1 + BUY_RATE)
            room = cash + (config.LEVERAGE - 1) * nav          # buying power: positions up to LEVERAGE x equity
            scale = max(0.0, min(1.0, room / need)) if need > 0 else 1.0
            for s, val in buys.items():
                px = price(s, i, "close")
                leg = "core" if mode == "core" else "sector"
                trade(i, s, val * scale / (px * (1 + SLIP)), px, "entry" if s not in pos else "rebalance_topup", leg)

        # 3) daily exit checks at the close (study 3.4 + weekly-VAH profit exit) -> next session's open
        if i < i1:
            for s, p in pos.items():
                px_c = cl.iat[i, cl.columns.get_loc(s)]
                if p["leg"] == "core":
                    k = lines[(s, "CASH")]
                    if px_c < (1 - config.CORE_STOP) * p["entry_px"]:
                        open_exits[s] = "-7% stop"
                        continue
                    if config.CORE_ST_EXIT_MIN and config.CORE_ST_EXIT_TF == "hourly":
                        # signal on the session's last hourly candle -> next session's open
                        h = D["core_hourly"][s]
                        h = h[h["day"] == t]
                        if len(h) and h["n_down"].iat[-1] >= config.CORE_ST_EXIT_MIN:
                            open_exits[s] = "core ratios < hourly Supertrend"
                            continue
                    elif config.CORE_ST_EXIT_MIN:
                        keys = [(s, "CASH")] + [(s, y) for y in CORE if y != s]
                        if sum(lines[key].at[t, "dir"] == -1 for key in keys) >= config.CORE_ST_EXIT_MIN:
                            open_exits[s] = "core ratios < Supertrend"
                            continue
                else:
                    k = lines[(s, BENCH)]
                    if k.at[t, "dir"] == -1:
                        open_exits[s] = "ratio < Supertrend"
                        continue
                # profit exit: ratio closed below last week's VAH while the ETF is above its average buy price
                if config.WEEKLY_VAH_PROFIT_EXIT and pd.notna(px_c):
                    r_c, wk_vah = k.at[t, "close"], k.at[t, "wk_vah"]
                    if pd.notna(r_c) and pd.notna(wk_vah) and r_c < wk_vah and px_c > p["cost_ex"] / p["shares"]:
                        open_exits[s] = "ratio < prev-week VAH (profit)"

        # 4) Friday decision at the close of the week's last weekday session
        if D["is_week_end"].at[t] and i + 1 + config.EXEC_DELAY <= i1:
            held = {s: p["leg"] for s, p in pos.items() if s not in open_exits}
            w, m, rows, _ = decide(D, t, held, use_core, use_sectors)
            for r in rows:
                r["decision"] = ",".join(f"{s}:{v:.0%}" for s, v in w.items()) or "cash"
            signals.extend(rows)
            pending = (i + 1 + config.EXEC_DELAY, w, m, t)

        mv = {s: p["shares"] * close.at[t, s] for s, p in pos.items()}
        core_v = sum(v for s, v in mv.items() if pos[s]["leg"] == "core")
        sec_v = sum(v for s, v in mv.items() if pos[s]["leg"] == "sector")
        pv = cash + core_v + sec_v
        cur_mode = "core" if core_v > 0 else ("sectors" if sec_v > 0 else "cash")
        equity.append(dict(date=t, portfolio_value=pv, cash=cash, core_value=core_v, sector_value=sec_v,
                           num_holdings=len(pos), mode=cur_mode, holdings=" ".join(sorted(pos)) or "CASH",
                           exposure=(core_v + sec_v) / pv, rebalanced=executed,
                           borrowed=max(0.0, -cash), mtf_interest_cum=mtf_paid,
                           benchmark_value=config.CAPITAL * close.at[t, BENCH] / close.iat[i0, close.columns.get_loc(BENCH)]))

    # still-open positions -> 'end' rows (valued at the last close, exit cost included) + current holdings
    last_i, last = i1, cal[i1]
    pv = equity[-1]["portfolio_value"]
    current = []
    for s, p in list(pos.items()):
        px = close.at[last, s]
        fee = trade_fee(s, "SELL", p["shares"] * px, True)
        pnl = p["realized"] + p["shares"] * px - fee - p["cost"]
        avg = p["cost_ex"] / p["shares"]          # POLARIS format: avg cost and unrealized PnL before fees
        current.append(dict(date_yymmdd=last.strftime("%Y-%m-%d"), symbol=s, quantity=round(p["shares"], 4),
                            avg_entry_price=round(avg, 4), invested=round(avg * p["shares"], 2),
                            unrealized_pnl=round((px - avg) * p["shares"], 2),
                            allocation=round(100 * p["shares"] * px / pv, 2),
                            is_rebalancing=bool(D["is_week_end"].at[last])))
        trades.append(dict(symbol=s, leg=p["leg"], entry_date=p["entry_date"].date(), entry_price=round(p["entry_px"], 4),
                           exit_date=last.date(), exit_price=round(px, 4), invested=round(p["invested"], 2),
                           pnl=round(pnl, 2), pnl_pct=round(100 * pnl / p["invested"], 2),
                           days_held=(last - p["entry_date"]).days, sessions_held=last_i - p["entry_i"],
                           exit_reason="end", fees=round(p["fees"] + fee, 2)))

    equity_df = pd.DataFrame(equity).set_index("date")
    equity_df["daily_return"] = equity_df["portfolio_value"].pct_change()
    trade_df = pd.DataFrame(trades).sort_values(["entry_date", "symbol"]).reset_index(drop=True)
    orders_df = pd.DataFrame(orders)
    holdings_df = pd.DataFrame(current, columns=["date_yymmdd", "symbol", "quantity", "avg_entry_price", "invested",
                                                 "unrealized_pnl", "allocation", "is_rebalancing"]
                               ).sort_values("symbol").reset_index(drop=True)
    signals_df = pd.DataFrame(signals)
    return equity_df, trade_df, orders_df, holdings_df, signals_df
