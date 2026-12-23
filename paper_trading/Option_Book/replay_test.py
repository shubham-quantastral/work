"""Replay test: run the LIVE code (option_book_live.py) over past days with a
fake clock and a quote feed rebuilt from historical 1-min data, paper orders
only. Each day is a fresh process run sharing one state dir, exactly like
production (plan at start, 09:20 actions, 09:30 weekly exits, strangle stop).

Data (from the Option_buy backtest project):
  --fut-dir     continuous_futures_<YYYY>.parquet.gz files (1-min futures)
  --index       ohlcv_idx.parquet (NIFTY 50 daily)
  --chain-dir   upstox chain files nifty_data_<expiry>.parquet (1-min options)
  --cache-dir   snapshots.parquet / lots.parquet (instrument universe, lot sizes)

  python replay_test.py --start 2024-09-02 --end 2026-11-09 --out /tmp/replay
"""
from __future__ import annotations

import argparse
import glob
import os
import shutil
from datetime import date, datetime, timedelta
from functools import lru_cache

import pandas as pd

import config as C

C.S3_SYNC = False
C.GCHAT_WEBHOOK_URL = ""
C.LIVE_TRADING_ENABLED = False

import fill_check  # noqa: E402
import option_book_live as L  # noqa: E402
import state_store as SS  # noqa: E402
import users as U  # noqa: E402

GCHAT: list[str] = []


def _quiet_gchat(text):
    GCHAT.append(text)


fill_check.send_gchat = _quiet_gchat


class ReplayMarket:
    def __init__(self, fut_dir, index_path, chain_dir, cache_dir):
        files = sorted(glob.glob(os.path.join(fut_dir, "continuous_futures_[0-9][0-9][0-9][0-9].parquet.gz")))
        self.fut = pd.concat([pd.read_parquet(f) for f in files], ignore_index=True)
        self.fut["datetime"] = pd.to_datetime(self.fut["datetime"])
        self.fut = self.fut.drop_duplicates("datetime").sort_values("datetime")
        self.fut["date"] = self.fut["datetime"].dt.date
        idx = pd.read_parquet(index_path)
        self.idx_raw = idx
        self.chain_dir = chain_dir
        snaps = pd.read_parquet(os.path.join(cache_dir, "snapshots.parquet"), columns=["date", "expiry", "strike", "type"])
        self.universe = snaps.drop_duplicates(["date", "expiry", "strike", "type"])
        self.lots = pd.read_parquet(os.path.join(cache_dir, "lots.parquet")).set_index(["expiry", "date"])["lot"].to_dict()
        self.today = None

    # --- S3Market interface
    def futures_raw(self, today):
        return self.fut[self.fut["date"] < today]

    def index_daily(self, today):
        import market_data as MD

        MD._read_s3_parquet = lambda key: self.idx_raw  # noqa: E731
        return MD.load_index_daily(today)

    def instruments(self):
        d = self.today
        u = self.universe[self.universe["date"] == d]
        rows = []
        for r in u.itertuples():
            lot = self.lots.get((r.expiry, d)) or self.lots.get((r.expiry, max(k[1] for k in self.lots if k[0] == r.expiry)), 75)
            rows.append({"name": "NIFTY", "exchange": "NFO", "instrument_type": r.type, "expiry": r.expiry,
                         "strike": r.strike, "tradingsymbol": sym(r.expiry, r.strike, r.type), "lot_size": lot})
        # the contract the continuous series actually holds that morning (breeze rolls
        # before expiry); a day missing from the data: the last known contract
        day = self.fut[self.fut["date"] == d]
        fexp = day["expiry_date"].iloc[0] if len(day) else self.fut.loc[self.fut["date"] < d, "expiry_date"].iloc[-1]
        rows.append({"name": "NIFTY", "exchange": "NFO", "instrument_type": "FUT", "expiry": pd.Timestamp(fexp).date(),
                     "strike": 0.0, "tradingsymbol": "NIFTYFUT", "lot_size": 0})
        return pd.DataFrame(rows)

    # --- quote feed
    @lru_cache(maxsize=8)
    def chain(self, expiry: date) -> pd.DataFrame:
        df = pd.read_parquet(os.path.join(self.chain_dir, f"nifty_data_{expiry.isoformat()}.parquet"),
                             columns=["timestamp", "close", "strike", "type"])
        ts = df["timestamp"]
        if ts.dt.tz is not None:
            ts = ts.dt.tz_convert("Asia/Kolkata").dt.tz_localize(None)
        df["timestamp"] = ts
        df["date"] = ts.dt.date
        df["sym"] = [sym(expiry, k, t) for k, t in zip(df["strike"], df["type"])]
        return df

    def day_quotes(self, d: date, symbols: list[str]) -> pd.DataFrame:
        """minute x symbol close (forward-filled) for day d."""
        by_exp = {}
        for s in symbols:
            if s == "NIFTYFUT":
                continue
            by_exp.setdefault(SYMS[s][0], []).append(s)
        parts = []
        for exp, syms in by_exp.items():
            try:
                c = self.chain(exp)
            except FileNotFoundError:
                continue
            c = c[(c["date"] == d) & c["sym"].isin(set(syms))]
            parts.append(c.pivot_table(index="timestamp", columns="sym", values="close"))
        f = self.fut[self.fut["date"] == d].set_index("datetime")["close"].rename("NIFTYFUT")
        parts.append(f.to_frame())
        q = pd.concat(parts, axis=1).sort_index().ffill()
        return q


SYMS: dict = {}


def sym(expiry, strike, typ) -> str:
    s = f"NIFTY{pd.Timestamp(expiry):%y%m%d}{int(strike)}{typ}"
    SYMS[s] = (pd.Timestamp(expiry).date(), float(strike), typ)
    return s


def run_replay(start: date, end: date, mkt: ReplayMarket, roster, out: str, stop_mult: float):
    C.STR_STOP_MULT = stop_mult
    C.STATE_DIR = os.path.join(out, "state")
    C.LOG_DIR = os.path.join(out, "logs")
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(C.STATE_DIR)
    idx = mkt.index_daily(end + timedelta(days=1))
    sessions = [d for d in idx.index if start <= d <= end]
    # holidays = weekdays without an index row (the calendar the live code uses)
    allw = pd.bdate_range(sessions[0] - timedelta(days=400), end + timedelta(days=30)).date
    have = set(idx.index)
    C.NSE_HOLIDAYS = {d.isoformat() for d in allw if d not in have and d <= max(have)}
    have_chain = set(mkt.universe["date"].unique())
    router = L.make_router()
    for d in sessions:
        if d not in have_chain or d.weekday() >= 5:
            continue
        mkt.today = d
        state = SS.load_state()
        L.prepare_day(state, d, mkt)
        plan = state["plan"]
        has_work = any(p and (L._active_users(p) or p.get("pending_action")) for p in state["positions"].values())
        wants = not plan.get("stale") and (
            any((plan.get(L.ITM_SPEC[sl]["plan"]) or {}).get("enter") for sl in L.ITM_SLEEVES) or any(plan["weekly"].values()))
        if not has_work and not wants:
            continue
        inst = L.Instruments(mkt.instruments())
        bot = L.OptionBookLive(state, roster, router, mkt, inst, d)
        bot._last_close = plan.get("price") or 0.0
        bot.build_universe()
        q = mkt.day_quotes(d, [s for s, _ in bot._subscriptions])
        clock = {"t": datetime.combine(d, datetime.min.time()) + timedelta(hours=9, minutes=10)}
        bot.now = lambda: clock["t"]  # noqa: E731
        bot.stop = lambda: None  # noqa: E731
        end_t = datetime.combine(d, datetime.min.time()) + timedelta(hours=15, minutes=30)
        while clock["t"] <= end_t and not bot.done:
            snap = q[q.index <= clock["t"]]
            if len(snap):
                last = snap.iloc[-1]
                bot._latest_quotes = {s: {"ltp": float(v)} for s, v in last.items() if pd.notna(v)}
            bot.on_timer()
            clock["t"] += timedelta(minutes=1)
        if not bot.done:
            print(f"  {d}: day ended with work pending: {bot.day}")
    return pd.read_csv(os.path.join(C.LOG_DIR, "option_book_trades.csv")) if os.path.exists(
        os.path.join(C.LOG_DIR, "option_book_trades.csv")) else pd.DataFrame()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    base = "/home/shubham/quant_work/Option_buy/backtest_data"
    ap.add_argument("--fut-dir", required=True)
    ap.add_argument("--index", default=f"{base}/ohlcv_idx.parquet")
    ap.add_argument("--chain-dir", default=f"{base}/upstox_chain")
    ap.add_argument("--cache-dir", default=f"{base}/cache")
    ap.add_argument("--start", default="2024-09-02")
    ap.add_argument("--end", default="2026-11-09")
    ap.add_argument("--out", required=True)
    ap.add_argument("--stop-mult", type=float, default=1e9, help="strangle stop multiple (default off)")
    ap.add_argument("--itm-lots", type=int, default=1)
    ap.add_argument("--itmp-lots", type=int, default=0, help="ITM put lots (default 0 = sleeve off)")
    ap.add_argument("--weekly-lots", type=int, default=3)
    a = ap.parse_args()
    roster = [U.User("replay", "PAPER1", "active", {"ITM": a.itm_lots, "ITMP": a.itmp_lots, "BPS": a.weekly_lots,
                                                     "BCS": a.weekly_lots, "STR": a.weekly_lots})]
    m = ReplayMarket(a.fut_dir, a.index, a.chain_dir, a.cache_dir)
    tr = run_replay(date.fromisoformat(a.start), date.fromisoformat(a.end), m, roster, a.out, a.stop_mult)
    with open(os.path.join(a.out, "gchat.txt"), "w") as fh:
        fh.write("\n\n".join(GCHAT))
    print(f"trades: {len(tr)}  net (LTP est.) Rs {tr['net_rs'].sum() if len(tr) else 0:,.0f}")
    if len(tr):
        print(tr.groupby("sleeve")["net_rs"].agg(["size", "sum"]))
