"""Backtester for the two strategies in "Option Weekly POC ratio.pdf":
  Strategy 1 - weekly POC-retest put ratio (NIFTY)            -> weekly.py
  Strategy 2 - quarterly value-migration ratio (NIFTY, BANKNIFTY) -> quarterly.py
Decision-support research only: nothing here places orders.

Usage:
  python backtest.py --sync                 # download futures / option chains / index from S3
  python backtest.py                        # both strategies, both data modes, reports (+ S3 upload)
  python backtest.py --strategy weekly --modes clean --set weekly.conversion=close15 --set weekly.exit_time=10:30
  python backtest.py --sweep                # + parameter sweeps (clean data)
  python backtest.py --no-upload            # keep results local only

Data modes (config.FUT_SOURCE):
  continuous : futures continuous file as-is = the prototype's data -> reconciles with spec sections 5/6
  clean      : wrong-contract / missing days in the continuous file replaced by the true front month
Results: results/<mode>/<run>/ {summary.txt, trades.csv, fills.csv, reconciliation.csv, daily_equity.csv,
         data_notes.csv, levels, equity.png, backtest.pdf}, results/README.txt (overview).
"""
from __future__ import annotations

import argparse
import itertools
import shutil
from pathlib import Path

import numpy as np
import pandas as pd

import config as C
import data as D
import report as RP
from book import capital_base, fmt_rs, metrics
from quarterly import QuarterlyBacktest
from weekly import WeeklyBacktest


def _parse_sets(sets):
    out = {"weekly": {}, "quarterly": {}}
    for s in sets or []:
        k, v = s.split("=", 1)
        grp, key = k.split(".", 1)
        base = (C.WEEKLY if grp == "weekly" else C.QUARTERLY)[key]
        if isinstance(base, bool):
            v = v.lower() in ("1", "true", "yes")
        elif isinstance(base, (int, float)) and not isinstance(base, bool):
            v = type(base)(v)
        elif isinstance(base, tuple):
            v = tuple(x for x in v.split(",") if x)
        out[grp][key] = v
    return out


def _levels_weekly(bt: WeeklyBacktest) -> dict:
    wp = bt.wp.copy()
    wp.index = wp.index.astype(str)
    return {"weekly_levels": wp, "weekly_setups": pd.DataFrame(bt.setups)}


def _levels_quarterly(bt: QuarterlyBacktest) -> dict:
    out = {}
    for sym, qp in bt.levels.items():
        q = qp.copy()
        q.index = q.index.astype(str)
        out[f"quarterly_levels_{sym}"] = q
    return out


def run_weekly(mode_dir: Path, params: dict, recon: bool, tag="weekly", title="Strategy 1 - Weekly POC-retest ratio (NIFTY)"):
    D.log(f"[{C.FUT_SOURCE}] {tag}: running")
    bt = WeeklyBacktest(params).run()
    rc = RP.reconcile_weekly(bt.trades) if recon else None
    txt = RP.write_run(mode_dir / tag, f"{title}  [{C.FUT_SOURCE} data]", bt.trades, bt.notes, rc, _levels_weekly(bt))
    D.log(f"[{C.FUT_SOURCE}] {tag}: {len(bt.trades)} trades")
    return bt, txt


def run_quarterly(mode_dir: Path, params: dict, recon: bool, tag="quarterly",
                  title="Strategy 2 - Quarterly value-migration ratio (NIFTY + BANKNIFTY)"):
    D.log(f"[{C.FUT_SOURCE}] {tag}: running")
    bt = QuarterlyBacktest(params).run()
    rc = RP.reconcile_quarterly(bt.trades) if recon else None
    txt = RP.write_run(mode_dir / tag, f"{title}  [{C.FUT_SOURCE} data]", bt.trades, bt.notes, rc, _levels_quarterly(bt))
    D.log(f"[{C.FUT_SOURCE}] {tag}: {len(bt.trades)} trades")
    return bt, txt


STOP_TARGET_HOURS = (2, 3, 4, 0)        # 0 = no time target (hold to expiry, stop only)


def stop_target_study(mode_dir: Path) -> list[str]:
    """Weekly with the rolling previous-week VAH/VAL stop and a 2/3/4-hour time target, both sides."""
    rows, out = [], ["  weekly + rolling VA stop (short: prev-week VAH, long: prev-week VAL) + time target:"]
    for h in STOP_TARGET_HOURS:
        tag = f"weekly_sl_{h}h" if h else "weekly_sl_expiry"
        lbl = f"{h}h target" if h else "no target (expiry)"
        bt, _ = run_weekly(mode_dir, {"stop": "va", "hold_hours": h, "sides": ("short", "long")}, recon=False,
                           tag=tag, title=f"Strategy 1 - Weekly + VA stop + {lbl} (NIFTY, both sides)")
        for side in ("all", "short", "long"):
            tr = [t for t in bt.trades if side == "all" or t.side == side]
            m = metrics(tr)
            stops = sum(1 for t in tr if t.exit_reason.startswith("stop"))
            rows.append({"variant": tag, "side": side, "stops_hit": stops, **_mrow(m, tr)})
            if side == "all":
                out += _ov(f"{tag} ({lbl}; {stops} stopped)", tr)
    df = pd.DataFrame(rows)
    df.to_csv(mode_dir / "weekly_stop_target_comparison.csv", index=False)
    out.append(f"      comparison -> {mode_dir.name}/weekly_stop_target_comparison.csv")
    return out


def futures_study(mode_dir: Path, params: dict, opt_bt: QuarterlyBacktest):
    """Section 7: short side with futures (front month rolled vs quarterly contract held) vs the option ratio."""
    rows, texts = [], []
    opt_short = [t for t in opt_bt.trades if t.side == "short"]
    for fm in ("near", "quarterly"):
        p = {**params, "instrument": "futures", "futures_mode": fm, "sides": ("short",)}
        D.log(f"[{C.FUT_SOURCE}] futures study: {fm}")
        bt = QuarterlyBacktest(p).run()
        for t in bt.trades:
            o = next((x for x in opt_short if x.index == t.index and x.entry.date() == t.entry.date()), None)
            rows.append(dict(instrument=f"futures-{fm}", index=t.index, entry=t.entry.date(), exit=t.exit.date(),
                             exit_reason=t.exit_reason, entry_close=round(t.meta["entry_close"], 2),
                             fut_contract=t.meta.get("fut_expiry"), segments=t.meta.get("fut_segments"),
                             gross_pts=round(t.gross_pts, 2), lot=t.lot, net=round(t.net()),
                             carry_pts=round(t.meta.get("carry_pts", np.nan), 2), carry_rs=round(t.meta.get("carry_rs", np.nan)),
                             roll_cost_rs=round(t.meta.get("roll_cost_rs", 0)), margin_rs=round(t.capital),
                             opt_net=round(o.net()) if o else np.nan, opt_capital=round(o.capital) if o else np.nan,
                             opt_exit=o.exit.date() if o else None, opt_reason=o.exit_reason if o else ""))
        m = metrics(bt.trades)
        if m.get("trades"):
            texts.append(f"futures-{fm:9s}: {m['trades']} trades, net {fmt_rs(m['net'])}, MDD {fmt_rs(m['mdd'])}, "
                         f"peak margin {fmt_rs(capital_base(bt.trades))}, carry earned "
                         f"{fmt_rs(sum(t.meta.get('carry_rs', 0) or 0 for t in bt.trades))}, roll costs "
                         f"{fmt_rs(sum(t.meta.get('roll_cost_rs', 0) for t in bt.trades))}")
        texts += [f"   note: {n}" for n in bt.notes]
    df = pd.DataFrame(rows)
    mo = metrics(opt_short)
    head = ["Section 7 - short side: option ratio vs short futures",
            f"options ratio  : {mo.get('trades', 0)} trades, net {fmt_rs(mo.get('net', 0))}, "
            f"peak capital {fmt_rs(capital_base(opt_short)) if opt_short else '-'}",
            *texts,
            "carry = sum over contract segments of basis(open) - basis(close), basis = futures last close - index close.",
            "Futures prices exist only to 2026-06-18, so later signals are skipped in futures mode."]
    out = mode_dir / "futures_vs_options"
    out.mkdir(parents=True, exist_ok=True)
    df.to_csv(out / "futures_vs_options.csv", index=False)
    (out / "summary.txt").write_text("\n".join(head) + "\n\n" + (df.to_string(index=False) if len(df) else "no trades") + "\n")
    return "\n".join(head)


def sweep(mode_dir: Path, strategy: str):
    rows = []
    if strategy in ("weekly", "all"):
        grid = dict(conversion=["touch", "close15", "va"], exit_time=["15:15", "10:30"], quarterly_filter=[False, True],
                    expiry=["next-week", "current-week"], sides=[("short",), ("long",)])
        for vals in itertools.product(*grid.values()):
            p = dict(zip(grid, vals))
            bt = WeeklyBacktest(p).run()
            m = metrics(bt.trades)
            rows.append(dict(strategy="weekly", **{k: (",".join(v) if isinstance(v, tuple) else v) for k, v in p.items()},
                             **_mrow(m, bt.trades)))
            D.log(f"  sweep weekly {p}: {m.get('trades', 0)} trades net {m.get('net', 0):,.0f}")
    if strategy in ("quarterly", "all"):
        grid = dict(context=["loose", "strict"], target=["candle", "va_width", "none"], conversion=["touch", "close"])
        for vals in itertools.product(*grid.values()):
            p = dict(zip(grid, vals))
            bt = QuarterlyBacktest(p).run()
            m = metrics(bt.trades)
            rows.append(dict(strategy="quarterly", **p, **_mrow(m, bt.trades)))
            D.log(f"  sweep quarterly {p}: {m.get('trades', 0)} trades net {m.get('net', 0):,.0f}")
    df = pd.DataFrame(rows)
    df.to_csv(mode_dir / "parameter_sweep.csv", index=False)
    return df


def _mrow(m, trades):
    if not m.get("trades"):
        return dict(trades=0)
    clean = [t for t in trades if "proxy_levels" not in t.flags]
    mc = metrics(clean)
    return dict(trades=m["trades"], win_pct=round(m["win_pct"], 1), net=round(m["net"]), pf=round(m["pf"], 2),
                capital=round(m["capital"]), ret_pct=round(m["ret_pct"], 1), mdd=round(m["mdd"]),
                ret_mdd=round(m["ret_mdd"], 2), net_ex_best3=round(m["net_ex_best3"]),
                net_slip_0_5=round(metrics(trades, 0.005)["net"]),
                trades_no_proxy=mc.get("trades", 0), net_no_proxy=round(mc.get("net", 0)))


def upload(results: Path):
    import boto3

    s3 = boto3.client("s3")
    files = [p for p in results.rglob("*") if p.is_file()]
    for p in files:
        s3.upload_file(str(p), C.S3_BUCKET, C.RESULTS_S3_PREFIX + str(p.relative_to(results)))
    D.log(f"uploaded {len(files)} files -> s3://{C.S3_BUCKET}/{C.RESULTS_S3_PREFIX}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sync", action="store_true", help="download data from S3 first")
    ap.add_argument("--strategy", default="all", choices=["weekly", "quarterly", "all"])
    ap.add_argument("--modes", default="continuous,clean", help="futures data modes to run (continuous,clean)")
    ap.add_argument("--set", action="append", help="override a parameter, e.g. weekly.conversion=close15")
    ap.add_argument("--sweep", action="store_true", help="also run parameter sweeps (clean data)")
    ap.add_argument("--no-upload", action="store_true", help="do not upload results to S3")
    ap.add_argument("--rebuild", action="store_true", help="rebuild the cached futures series")
    a = ap.parse_args()
    if a.sync:
        D.log("syncing data from S3")
        D.sync_from_s3()
    if a.rebuild:
        for p in C.CACHE_DIR.glob("fut1m_*.parquet"):
            p.unlink()
    sets = _parse_sets(a.set)
    custom = bool(a.set)
    res = C.RESULTS_DIR
    if res.exists() and not custom:
        shutil.rmtree(res)
    res.mkdir(parents=True, exist_ok=True)
    overview = ["Backtest overview - Weekly POC-retest ratio & Quarterly value-migration ratio",
                "Spec: Option Weekly POC ratio.pdf (v1, 14-Dec-2026). Research only, no orders.", ""]
    if custom:
        overview.append(f"Parameter overrides: {sets}")
    for mode in [m.strip() for m in a.modes.split(",") if m.strip()]:
        C.FUT_SOURCE = mode
        md = res / mode
        overview.append(f"#### data mode: {mode}")
        if a.strategy in ("weekly", "all"):
            bt, _ = run_weekly(md, sets["weekly"], recon=not custom)
            overview += _ov("weekly (reference params)", bt.trades, md / "weekly" / "reconciliation.csv")
            if not custom:
                btl, _ = run_weekly(md, {"sides": ("long",)}, recon=False, tag="weekly_long",
                                    title="Strategy 1 - Weekly POC-retest ratio, LONG side (NIFTY)")
                overview += _ov("weekly long side", btl.trades)
                overview += stop_target_study(md)
        if a.strategy in ("quarterly", "all"):
            btq, _ = run_quarterly(md, sets["quarterly"], recon=not custom)
            overview += _ov("quarterly (reference params)", btq.trades, md / "quarterly" / "reconciliation.csv")
            if not custom:
                overview.append(futures_study(md, sets["quarterly"], btq))
        if a.sweep and mode == "clean":
            D.log("running parameter sweeps ...")
            sw = sweep(md, a.strategy)
            overview.append(f"parameter sweep: {len(sw)} runs -> {mode}/parameter_sweep.csv")
        overview.append("")
    txt = "\n".join(overview)
    (res / "README.txt").write_text(txt)
    print("\n" + txt)
    if C.RESULTS_TO_S3 and not a.no_upload:
        upload(res)


def _ov(name, trades, recon_path: Path | None = None):
    m = metrics(trades)
    if not m.get("trades"):
        return [f"  {name}: no trades"]
    s = (f"  {name}: {m['trades']} trades, win {m['win_pct']:.0f}%, net {fmt_rs(m['net'])}, PF {m['pf']:.2f}, "
         f"MDD {fmt_rs(m['mdd'])} ({m['mdd_pct']:.1f}% of {fmt_rs(m['capital'])}), ret/MDD {m['ret_mdd']:.2f}, "
         f"recovery: {m['recovery']}")
    out = [s]
    if recon_path is not None and recon_path.exists():
        rc = pd.read_csv(recon_path)
        out.append("      reconciliation: " + ", ".join(f"{k} {v}" for k, v in rc["status"].value_counts().items()))
    return out


if __name__ == "__main__":
    main()
