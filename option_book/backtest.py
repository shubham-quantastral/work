"""Backtest of the Option Book (Option Book Spec.pdf v1.0) - NIFTY 50 only.

  Sleeve 1 : 09:20 ATM short straddle on 0/1 DTE, 1-min close evaluation      (sleeve1.py)
  Sleeve 2 : multi-timeframe Supertrend (5m/15m/1h/4h) ATM option buy        (sleeve2.py)
  Book     : sleeve-1 day P&L + sleeve-2 P&L booked on exit day

Usage:
  python backtest.py --sync      # download chain / futures / index from S3 into config.DATA_DIR
  python backtest.py             # build derived cache (first run) + backtest + reports
  python backtest.py --rebuild   # rebuild derived cache
  python tests.py                # spec §8.4 unit tests
"""
from __future__ import annotations

import argparse
import math

import numpy as np
import pandas as pd

import config as C
import data as D
import reference as R
import sleeve1 as S1
import sleeve2 as S2

SLEEVES = {"S1": "Sleeve 1 - NIFTY 09:20 straddle (0/1 DTE)", "S2": f"Sleeve 2 - Supertrend MTF option buy ({C.FACTOR_MODE})"}


# =============================================================== engine
class Book:
    def __init__(self):
        self.cal = D.calendar()
        self.start, self.end = pd.Timestamp(C.BACKTEST_START).date(), pd.Timestamp(C.BACKTEST_END).date()
        self.days = [d for d in self.cal if self.start <= d <= self.end]
        self.notes: list[str] = []
        self.s1 = pd.DataFrame()
        self.s2_all = pd.DataFrame()
        self.b5 = pd.DataFrame()
        self.sig_src: dict = {}
        self.s2_mtm: dict = {}

    def run(self):
        if C.SLEEVE1_ENABLED:
            self.s1 = pd.DataFrame(S1.run(self.days, self.cal, self.notes))
        if C.SLEEVE2_ENABLED:
            D.log("sleeve 2: building spot-equivalent 1-min signal series ...")
            m1, self.sig_src = D.signal_1min()
            fut = [d for d, s in self.sig_src.items() if s == "futures"]
            prx = sorted(d for d, s in self.sig_src.items() if s == "proxy")
            D.log(f"  futures {len(fut)} sessions ({min(fut)} -> {max(fut)}), parity proxy {len(prx)} sessions"
                  + (f" ({prx[0]} -> {prx[-1]})" if prx else ""))
            self.b5 = S2.align(S2.tf_states(m1))
            s2_start = pd.Timestamp(C.SLEEVE2_START).date()
            self.s2_all = pd.DataFrame(S2.run(self.b5, s2_start, self.end, self.notes))
            if len(self.s2_all):
                self.s2_all["exit_date"] = pd.to_datetime(self.s2_all["exit_fill_time"]).dt.date
                self.s2_mtm = S2.eod_marks(self.s2_all.to_dict("records"), self.cal)
        return self

    # ------------------------------------------------------------ derived
    @property
    def s1_trades(self) -> pd.DataFrame:
        return self.s1[self.s1["exit_reason"] != "SKIP"] if len(self.s1) else self.s1

    @property
    def s2(self) -> pd.DataFrame:
        """Sleeve-2 trades inside the book window (exit >= BACKTEST_START)."""
        if not len(self.s2_all):
            return self.s2_all
        return self.s2_all[self.s2_all["exit_date"] >= self.start]

    def daily(self) -> pd.DataFrame:
        idx = pd.Index(self.days, name="date")
        b = pd.DataFrame(index=idx)
        b["sleeve1_net"] = self.s1_trades.groupby("date")["net"].sum().reindex(idx).fillna(0.0) if len(self.s1) else 0.0
        b["sleeve2_realised"] = self.s2.groupby("exit_date")["net"].sum().reindex(idx).fillna(0.0) if len(self.s2) else 0.0
        b["sleeve2_open_mtm"] = pd.Series(self.s2_mtm).reindex(idx).fillna(0.0)
        b["book_net"] = b["sleeve1_net"] + b["sleeve2_realised"]
        s2_eq = b["sleeve2_realised"].cumsum() + b["sleeve2_open_mtm"]
        b["book_day_mtm"] = b["sleeve1_net"] + s2_eq.diff().fillna(s2_eq)
        b["kill_switch_fired"] = False  # operational only (spec §5), not applied in the backtest
        b["kill_switch_would_fire"] = b["book_day_mtm"] <= C.BOOK_KILL_LOSS
        b["equity"] = b["book_net"].cumsum()
        b["peak"] = b["equity"].cummax().clip(lower=0)
        b["drawdown"] = b["equity"] - b["peak"]
        b["equity_mtm"] = b["sleeve1_net"].cumsum() + s2_eq
        b["s1_cum"] = b["sleeve1_net"].cumsum()
        b["s2_cum"] = b["sleeve2_realised"].cumsum()
        return b


# =============================================================== metrics
def streaks(pnl: pd.Series):
    """Longest win / loss streaks over days with P&L != 0, and the worst losing run (sum)."""
    x = pnl[pnl != 0]
    best_w = best_l = cur_w = cur_l = 0
    run, worst = 0.0, 0.0
    for v in x:
        if v > 0:
            cur_w, cur_l, run = cur_w + 1, 0, 0.0
        else:
            cur_l, cur_w = cur_l + 1, 0
            run += v
            worst = min(worst, run)
        best_w, best_l = max(best_w, cur_w), max(best_l, cur_l)
    return best_w, best_l, worst


def drawdown_info(b: pd.DataFrame):
    eq, dd = b["equity"], b["drawdown"]
    if dd.min() >= 0:
        return 0.0, None, None, None, None
    trough = dd.idxmin()
    peak_val = b.loc[trough, "peak"]
    before = eq.loc[:trough]
    peak_day = before[before >= peak_val].index[-1] if (before >= peak_val).any() else b.index[0]
    after = eq.loc[trough:]
    rec = after[after >= peak_val]
    rec_day = rec.index[0] if len(rec) else None
    rec_sessions = (list(b.index).index(rec_day) - list(b.index).index(trough)) if rec_day else None
    return float(dd.min()), peak_day, trough, rec_day, rec_sessions


def headline(bk: Book, b: pd.DataFrame) -> list[tuple[str, str]]:
    net = b["book_net"].sum()
    s1n, s2n = b["sleeve1_net"].sum(), b["sleeve2_realised"].sum()
    mdd, pk, tr, rec, rec_n = drawdown_info(b)
    years = max((bk.days[-1] - bk.days[0]).days / 365.25, 1e-9)
    monthly = b["book_net"].groupby(pd.to_datetime(b.index).to_period("M")).sum()
    w, l, worst = streaks(b["book_net"])
    per = []
    for a, z in R.SPEC_PERIODS:
        m = (b.index >= pd.Timestamp(a).date()) & (b.index <= pd.Timestamp(z).date())
        per.append(rupee(b.loc[m, "book_net"].sum()))
    s1t, s2t = bk.s1_trades, bk.s2
    out = [
        ("Window", f"{bk.days[0]} -> {bk.days[-1]} ({len(bk.days)} sessions)"),
        ("Net P&L (book)", rupee(net)),
        ("Straddle / Supertrend share", f"{rupee(s1n)} / {rupee(s2n)}"),
        ("By period Oct-24->Sep-25 · Oct-25->Mar-26 · Apr-26->Nov-26", " · ".join(per)),
        ("Max drawdown (closed, book)", f"{rupee(mdd)}" + (f" ({pk} -> {tr})" if tr else "")),
        ("MDD recovery", f"{rec_n} sessions ({rec})" if rec else "not recovered"),
        ("Return / MDD (total · per year)", f"{net / -mdd:.2f} · {net / years / -mdd:.2f}" if mdd < 0 else "-"),
        ("Positive months", f"{(monthly > 0).sum()} / {len(monthly)}"),
        ("Max win / loss streak (days)", f"{w} / {l} (worst run {rupee(worst)})"),
        ("Sleeve 1 trades / win% / avg", f"{len(s1t)} / {pct((s1t.net > 0).mean())} / {rupee(s1t.net.mean() if len(s1t) else 0)}"),
        ("Sleeve 2 trades / win% / avg", f"{len(s2t)} / {pct((s2t.net > 0).mean())} / {rupee(s2t.net.mean() if len(s2t) else 0)}"),
        ("Total charges (S1 / S2)", f"{rupee(s1t.charges.sum() if len(s1t) else 0)} / {rupee(s2t.charges.sum() if len(s2t) else 0)}"),
        ("Return on capital", f"{100 * net / C.CAPITAL:.1f}% of {rupee(C.CAPITAL)} (not compounded)"),
        ("Kill-switch days (would fire, not applied)", f"{int(b['kill_switch_would_fire'].sum())}"),
    ]
    return out


def rupee(x, dec=0):
    if x is None or (isinstance(x, float) and not math.isfinite(x)):
        return "-"
    s = f"{abs(x):,.{dec}f}"
    return f"-₹{s}" if x < 0 else f"₹{s}"


def pct(x):
    return "-" if x is None or not np.isfinite(x) else f"{100 * x:.0f}%"


# =============================================================== reconciliation
def slippage_table(bk: Book) -> pd.DataFrame:
    rows = []
    s1 = bk.s1_trades
    if len(s1):
        r = {"item": "S1 NIFTY (0/1 DTE)", "trades": len(s1)}
        for sl in C.SLIPPAGE_SWEEP:
            r[sl] = sum(t.gross - S1.s1_costs([t.ce_entry, t.pe_entry] if t.exit_reason != "ENTRY_PARTIAL" else [x for x in (t.ce_entry, t.pe_entry) if np.isfinite(x)],
                                              [x for x in (t.ce_exit, t.pe_exit) if np.isfinite(x)], t.qty, sl) for t in s1.itertuples())
        rows.append(r)
    for name, t2 in (("S2 STD all trades" if C.FACTOR_MODE == "STD" else "S2 ADJ all trades", bk.s2_all),
                     ("S2 STD book window" if C.FACTOR_MODE == "STD" else "S2 ADJ book window", bk.s2)):
        if len(t2):
            r = {"item": name, "trades": len(t2)}
            for sl in C.SLIPPAGE_SWEEP:
                r[sl] = sum(t.gross - S2.s2_costs(t.entry_fill, t.exit_fill, t.qty, sl) for t in t2.itertuples())
            rows.append(r)
    out = []
    for r in rows:
        exp = R.EXPECTED.get(r["item"], {})
        o = {"item": r["item"], "trades": r["trades"], "spec_trades": exp.get("trades", "")}
        for sl in C.SLIPPAGE_SWEEP:
            o[f"net@{sl:.2%}"] = round(r[sl])
            o[f"spec@{sl:.2%}"] = exp.get(sl, "")
        out.append(o)
    return pd.DataFrame(out)


def reconcile(bk: Book) -> pd.DataFrame:
    rows = []
    s1 = bk.s1.set_index(pd.to_datetime(bk.s1["date"]).dt.strftime("%Y-%m-%d")) if len(bk.s1) else pd.DataFrame()
    for ref in R.S1_TRADES:
        got = s1.loc[ref["date"]] if ref["date"] in s1.index else None
        rows.append(dict(sleeve="S1", key=ref["date"],
                         spec=f"DTE {ref['dte']} K {ref['strike']} q{ref['qty']} CE/PE {ref['ce_in']}/{ref['pe_in']} {ref['reason']}",
                         ours="-" if got is None else f"DTE {got.dte} K {got.strike:.0f} q{got.qty} CE/PE {got.ce_entry}/{got.pe_entry} {got.exit_reason}",
                         spec_gross=ref["gross"], gross=None if got is None else round(got.gross),
                         spec_net=ref["net"], net=None if got is None else round(got.net)))
    s2 = bk.s2_all
    for ref in R.S2_TRADES:
        got = None
        if len(s2):
            m = s2[pd.to_datetime(s2["signal_time"]) == pd.Timestamp(ref["entry"])]
            got = m.iloc[0] if len(m) else None
        rows.append(dict(sleeve="S2", key=ref["entry"],
                         spec=f"{ref['side']} {ref['option']} exp {ref['expiry']} {ref['px_in']}->{ref['px_out']} exit {ref['exit']} {ref['reason']} | 5m {ref['close5']} vs {ref['line5']}",
                         ours="no trade at this bar" if got is None else
                         f"{got.side} {got.option} exp {got.expiry} {got.entry_fill}->{got.exit_fill} exit {pd.Timestamp(got.exit_time):%Y-%m-%d %H:%M} {got.exit_reason} | 5m {got.close5} vs {got.line5}",
                         spec_gross=ref["gross"], gross=None if got is None else round(got.gross),
                         spec_net=ref["net"], net=None if got is None else round(got.net)))
    return pd.DataFrame(rows)


# =============================================================== report
def write_outputs(bk: Book) -> dict:
    out = C.RESULTS_DIR
    out.mkdir(parents=True, exist_ok=True)
    b = bk.daily()
    s1, s2 = bk.s1_trades, bk.s2

    # combined trades.csv (same shape as logic_14_Option_buy)
    rows = []
    for t in s1.itertuples():
        rows.append(dict(entry=t.date, exit=t.date, sleeve=SLEEVES["S1"],
                         detail=f"K {t.strike:.0f} exp {t.expiry} DTE {t.dte} q{t.qty} | CE {t.ce_entry}->{t.ce_exit} ({t.ce_exit_time}) PE {t.pe_entry}->{t.pe_exit} ({t.pe_exit_time}) | F {t.ref_forward}",
                         exit_reason=t.exit_reason, gross=round(t.gross), costs=round(t.charges), net=round(t.net), events=t.events))
    for t in bk.s2_all.itertuples():
        rows.append(dict(entry=pd.Timestamp(t.signal_time), exit=pd.Timestamp(t.exit_fill_time), sleeve=SLEEVES["S2"],
                         detail=f"{t.side} {t.option} exp {t.expiry} q{t.qty} | {t.entry_fill}->{t.exit_fill} | 5m {t.close5} vs {t.line5} 1h {t.dir1h:+d} 4h {t.dir4h:+d}",
                         exit_reason=t.exit_reason, gross=round(t.gross), costs=round(t.charges), net=round(t.net),
                         events="in book" if t.exit_date >= bk.start else "before book window"))
    tr = pd.DataFrame(rows)
    tr.to_csv(out / "trades.csv", index=False)

    if len(bk.s1):
        bk.s1.to_csv(out / "sleeve1_nifty_log.csv", index=False)
    if len(bk.s2_all):
        cols = ["signal_time", "side", "close5", "line5", "dir5_prev", "dir5", "dir15", "line15", "dir1h", "line1h", "dir4h", "line4h",
                "factor_mode", "factors", "expiry", "fwd", "strike", "option", "qty", "entry_ref_close", "entry_fill", "entry_fill_time",
                "exit_time", "exit_reason", "exit_dir5", "exit_dir15", "exit_ref_close", "exit_fill", "exit_fill_time", "gross", "charges", "net"]
        bk.s2_all[cols].to_csv(out / "sleeve2_log.csv", index=False)
    b.to_csv(out / "book_daily.csv")
    if len(bk.b5):
        st = bk.b5[bk.b5["E"].dt.date >= bk.start]
        st = st[["L", "E", "open", "high", "low", "close", "tr", "atr", "mid", "bu", "bl", "line", "dir",
                 "dir15m", "line15m", "dir1h", "line1h", "dir4h", "line4h"]].round({c: 2 for c in ("open", "high", "low", "close", "tr", "atr", "mid", "bu", "bl", "line", "line15m", "line1h", "line4h")})
        st.insert(2, "src", st["E"].dt.date.map(bk.sig_src))
        st.to_csv(out / "supertrend_5m.csv", index=False)
    pd.DataFrame({"msg": bk.notes}).to_csv(out / "data_notes.csv", index=False)
    sl = slippage_table(bk)
    sl.to_csv(out / "slippage_sensitivity.csv", index=False)
    rc = reconcile(bk)
    rc.to_csv(out / "reconciliation.csv", index=False)

    # summary.txt
    hl = headline(bk, b)
    monthly = pd.DataFrame({
        "sleeve1": b["sleeve1_net"].groupby(pd.to_datetime(b.index).to_period("M")).sum(),
        "sleeve2": b["sleeve2_realised"].groupby(pd.to_datetime(b.index).to_period("M")).sum(),
    })
    monthly["book"] = monthly.sum(axis=1)
    reasons1 = s1["exit_reason"].value_counts().to_dict() if len(s1) else {}
    reasons2 = s2["exit_reason"].value_counts().to_dict() if len(s2) else {}
    fut_days = sum(1 for d in bk.days if bk.sig_src.get(d) == "futures")
    prx_days = sum(1 for d in bk.days if bk.sig_src.get(d) == "proxy")
    lines = [
        "Option Book backtest - NIFTY 50 only (Option Book Spec v1.0)",
        "=" * 72,
        *[f"{k:<58}: {v}" for k, v in hl],
        "",
        f"Sleeve 1 exit reasons : {reasons1}",
        f"Sleeve 2 exit reasons : {reasons2}",
        f"Sleeve 2 signal series: futures {fut_days} sessions, option-chain parity proxy {prx_days} sessions (futures data ends 2026-06-18)",
        "",
        "Slippage sensitivity vs spec §8.1 (net Rs; spec = original backtest on its own data)",
        sl.to_string(index=False),
        f"NIFTY-only book @0.25%: ours {rupee(b['book_net'].sum())}  vs spec-equivalent {rupee(R.EXPECTED_BOOK_NIFTY)} "
        f"(spec headline {rupee(R.SPEC_BOOK_TOTAL)} also includes SENSEX)",
        "",
        "Reference trades (spec §8.2 / §8.3)",
        rc.to_string(index=False),
        "",
        "Monthly P&L (Rs, book = S1 + S2 booked on exit day)",
        monthly.round(0).to_string(),
    ]
    txt = "\n".join(lines)
    (out / "summary.txt").write_text(txt)
    print(txt)

    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(11, 5))
    x = pd.to_datetime(b.index)
    ax.plot(x, b["s1_cum"], label="Sleeve 1 straddle", lw=1)
    ax.plot(x, b["s2_cum"], label="Sleeve 2 Supertrend", lw=1)
    ax.plot(x, b["equity"], label="Book", lw=2.2, color="black")
    ax.axhline(0, color="grey", lw=0.6)
    ax.set_title("NIFTY Option Book - cumulative net P&L (Rs)")
    ax.legend()
    ax.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(out / "equity.png", dpi=120)
    plt.close(fig)
    return dict(daily=b, slippage=sl, recon=rc, headline=hl, monthly=monthly)


def upload_results() -> None:
    import boto3

    s3 = boto3.client("s3")
    files = sorted(p for p in C.RESULTS_DIR.iterdir() if p.is_file())
    for p in files:
        s3.upload_file(str(p), C.RESULTS_S3_BUCKET, C.RESULTS_S3_PREFIX + p.name)
    D.log(f"uploaded {len(files)} files -> s3://{C.RESULTS_S3_BUCKET}/{C.RESULTS_S3_PREFIX}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--sync", action="store_true", help="download chain / futures / index from S3")
    ap.add_argument("--rebuild", action="store_true", help="rebuild derived cache")
    a = ap.parse_args()
    if a.sync:
        D.log("step 1/4: syncing data from S3")
        D.sync_from_s3()
    D.log("step 2/4: derived cache" + (" (rebuild)" if a.rebuild else ""))
    D.build_cache(rebuild=a.rebuild)
    D.log("step 3/4: backtest")
    bk = Book().run()
    D.log("step 4/4: writing reports")
    res = write_outputs(bk)
    from report_pdf import write_pdf

    write_pdf(bk, res)
    if C.RESULTS_TO_S3:
        upload_results()
    D.log(f"done -> {C.RESULTS_DIR}")
