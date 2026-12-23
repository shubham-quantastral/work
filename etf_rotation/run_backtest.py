"""Entry point: ETF Ratio Rotation backtest (ETF Rotation Study.pdf, adopted 'daily v2'), full strategy only.
Runs the backtest + robustness sweep, computes metrics, generates the PDF report and uploads everything to
config.S3_PATH_TO_SAVE/backtest/ (POLARIS layout). Local copies under result/backtest/ if SAVE_FILE_LOCALLY.

    python download_data.py                         # one-time: fetch INFRABEES 5-min (else daily fallback)
    python run_backtest.py                          # study costs: 0.03% per side
    python run_backtest.py --cost-model india_etf   # actual NSE ETF statutory charges
    python run_backtest.py --slippage-bps 5 --exec-delay 1
    python run_backtest.py --no-robustness --no-s3
"""
import argparse
import os
import sys
import time
import traceback
import warnings

import pandas as pd
from dotenv import load_dotenv

import config
from backtest import calculation_tables, load_inputs, run_backtest
from metrics import compute_metrics
from report import generate_report
from notify import send_gchat
from s3_utils import export_file_to_s3, export_to_s3_csv, get_s3_client, split_s3_uri

warnings.filterwarnings("ignore")

TITLE = "Full Strategy (core switch + sectors)"
STUDY = dict(growth="×4.26", cagr="36.7%", sharpe="1.84", mdd="-16.1%", mdd_dates="2024-10-23 -> 2025-04-07",
             recovery="146 sessions", ret_mdd="2.29", h1="30.7% / 1.95 / -13.6%", h2="42.3% / 1.80 / -16.1%",
             pos_weeks="147 / 242", streaks="9 / 7", trades="119 (30 / 89)", win="58%",
             avg="+2.26% / +5.85% / -2.69%", pf="3.00 / 2.12", tstreaks="8 / 6", hold="25",
             exits="79 / 38 / 1 / 1", weeks="101 / 135 / 6")

ROBUSTNESS = [  # (label, overrides, study CAGR / Sharpe)
    ("Base (cost 0.03%, trade Monday close)", {}, "36.7% / 1.84"),
    ("Cost 0.05% per side", {"COST_MODEL": "flat", "TRANSACTION_COST_BPS": 5}, "36.0% / 1.81"),
    ("Cost 0.10% per side", {"COST_MODEL": "flat", "TRANSACTION_COST_BPS": 10}, "34.3% / 1.74"),
    ("Trade Tuesday close (+1 day)", {"EXEC_DELAY": 1}, "35.0% / 1.77"),
    ("Trade Wednesday close (+2 days)", {"EXEC_DELAY": 2}, "35.6% / 1.78"),
    ("India ETF actual charges", {"COST_MODEL": "india_etf"}, "-"),
]


def tag_for(base):
    tag = base
    if config.COST_MODEL == "india_etf":
        tag += "_indiacost"
    elif config.TRANSACTION_COST_BPS != 3:
        tag += f"_cost{config.TRANSACTION_COST_BPS:g}bps"
    if config.SLIPPAGE_BPS:
        tag += f"_slip{config.SLIPPAGE_BPS:g}bps"
    if config.EXEC_DELAY:
        tag += f"_delay{config.EXEC_DELAY}"
    if not config.WEEKLY_VAH_PROFIT_EXIT:
        tag += "_nowkvah"
    if not config.CORE_ST_EXIT_MIN:
        tag += "_nocorest"
    elif config.CORE_ST_EXIT_TF != "hourly":
        tag += "_corest1d"
    return tag


def robustness(D):
    saved = {k: getattr(config, k) for k in ["COST_MODEL", "TRANSACTION_COST_BPS", "EXEC_DELAY"]}
    rows = []
    for label, ov, study in ROBUSTNESS:
        for k, v in {**saved, **ov}.items():
            setattr(config, k, v)
        eq, tr, od, _, _ = run_backtest(D)
        m = compute_metrics(eq, tr, od)
        rows.append(dict(test=label, cagr=m["cagr"], sharpe=m["sharpe"], max_drawdown=m["max_drawdown_pct"],
                         growth_of_1=m["growth_of_1"], trades=m["total_trades"], study=study))
    for k, v in saved.items():
        setattr(config, k, v)
    return pd.DataFrame(rows)


def save_outputs(tag, eq, tr, od, hd, sg, m, reference, rob, upload, calc=None):
    out = config.BACKTEST_OUTPUT_FOLDER
    os.makedirs(out, exist_ok=True)   # report needs a real file even when only uploading
    tables = {config.EQUITY_CURVE_FILENAME: eq.reset_index(), config.TRADE_LOG_FILENAME: tr,
              config.ORDERS_LOG_FILENAME: od, config.CURRENT_HOLDINGS_FILENAME: hd, config.SIGNALS_FILENAME: sg}
    if rob is not None:
        tables["robustness.csv"] = rob
    tables.update(calc or {})        # ratio_indicators / monthly_value_area / weekly_value_area / etf_daily
    paths = {}
    for fn, df in tables.items():
        paths[fn] = os.path.join(out, f"{tag}_{fn}")
        df.to_csv(paths[fn], index=False)
    paths[config.REPORT_FILENAME] = os.path.join(out, f"{tag}_{config.REPORT_FILENAME}")
    generate_report(paths[config.REPORT_FILENAME], eq, tr, m, TITLE, reference, rob)
    if config.SAVE_FILE_LOCALLY:
        for p in paths.values():
            print(f"[run_backtest] Saved locally: {p}")

    if upload:
        s3 = get_s3_client()
        bucket, prefix = split_s3_uri(config.S3_PATH_TO_SAVE)
        bt_prefix = f"{prefix.rstrip('/')}/backtest"
        for fn, df in tables.items():
            export_to_s3_csv(s3, bucket, df, f"{bt_prefix}/{tag}_{fn}")
        export_file_to_s3(s3, bucket, paths[config.REPORT_FILENAME], f"{bt_prefix}/{tag}_{config.REPORT_FILENAME}")

    if not config.SAVE_FILE_LOCALLY:
        for p in paths.values():
            os.remove(p)
        if not os.listdir(out):
            os.rmdir(out)


def main():
    load_dotenv(config.ENV_FILE)
    ap = argparse.ArgumentParser()
    ap.add_argument("--cost-model", choices=["flat", "india_etf"], default=config.COST_MODEL)
    ap.add_argument("--cost-bps", type=float, default=config.TRANSACTION_COST_BPS)
    ap.add_argument("--slippage-bps", type=float, default=config.SLIPPAGE_BPS)
    ap.add_argument("--exec-delay", type=int, default=config.EXEC_DELAY)
    ap.add_argument("--no-robustness", action="store_true")
    ap.add_argument("--no-weekly-vah-exit", action="store_true",
                    help="disable the previous-week-VAH profit exit (original study rules)")
    ap.add_argument("--no-core-st-exit", action="store_true",
                    help="disable the daily core exit (>= CORE_ST_EXIT_MIN core ratio lines below Supertrend)")
    ap.add_argument("--no-s3", action="store_true", help="skip the S3 upload (local files only)")
    a = ap.parse_args()
    config.COST_MODEL, config.TRANSACTION_COST_BPS = a.cost_model, a.cost_bps
    config.SLIPPAGE_BPS, config.EXEC_DELAY = a.slippage_bps, a.exec_delay
    if a.no_weekly_vah_exit:
        config.WEEKLY_VAH_PROFIT_EXIT = False
    if a.no_core_st_exit:
        config.CORE_ST_EXIT_MIN = 0
    upload = config.UPLOAD_TO_S3 and not a.no_s3
    if not upload:
        config.SAVE_FILE_LOCALLY = True
    study_settings = (config.COST_MODEL == "flat" and config.TRANSACTION_COST_BPS == 3
                      and not config.SLIPPAGE_BPS and not config.EXEC_DELAY and not config.WEEKLY_VAH_PROFIT_EXIT
                      and not config.CORE_ST_EXIT_MIN)

    print("[run_backtest] Loading 5-min ETF data -> daily candles, ratio lines, Supertrend, monthly VAH ...")
    D = load_inputs()
    fb = [s for s, src in D["source"].items() if src != "5min"]
    if fb:
        print(f"[run_backtest] WARNING: no 5-min data for {fb} -> daily-candle fallback. Run download_data.py.")
    last = D["cal"][-1]
    print(f"[run_backtest] BACKTEST_END_DATE={config.BACKTEST_END_DATE}  last session in data={last.date()}")
    if (pd.Timestamp(config.BACKTEST_END_DATE) - last).days > 3:
        print(f"[run_backtest] WARNING: 5-min data stops at {last.date()} - run `python download_data.py --refresh` "
              f"for the latest sessions.")

    tag = tag_for(config.RESULT_TAG)
    print(f"[run_backtest] Running: {TITLE} ...")
    eq, tr, od, hd, sg = run_backtest(D)
    m = compute_metrics(eq, tr, od)
    rob = None if a.no_robustness else robustness(D)
    print(f"[run_backtest] {TITLE}: Rs1 -> {m['growth_of_1']:.2f}  CAGR={m['cagr']:.1%}  Sharpe={m['sharpe']:.2f}  "
          f"MaxDD={m['max_drawdown_pct']:.1%}  Trades={m['total_trades']}  Win={m.get('win_rate', 0):.0%}  "
          f"Fees={m['total_fees_paid']:,.0f}")
    ref = STUDY if study_settings else None
    if ref:
        print(f"[run_backtest]   study: x{ref['growth'][1:]}  CAGR {ref['cagr']}  Sharpe {ref['sharpe']}  MaxDD {ref['mdd']}")
    print(f"[run_backtest]   current holdings: {len(hd)} positions, total allocation={hd['allocation'].sum():.2f}%")
    calc = calculation_tables(D)
    save_outputs(tag, eq, tr, od, hd, sg, m, ref, rob, upload, calc)
    print("[run_backtest] Done.")
    return dict(last=last, fallback=fb, eq=eq, od=od, hd=hd, m=m, upload=upload)


def health_message(r, secs):
    """Google Chat text for a finished run: status, data freshness, sanity checks, results, holdings."""
    today = pd.Timestamp.now().normalize()
    expected = today - pd.offsets.BDay(1)            # data lands next morning -> previous weekday is the latest
    lag = len(pd.bdate_range(r["last"] + pd.Timedelta(days=1), expected))
    eq, hd, od = r["eq"], r["hd"], r["od"]
    warn = []
    if lag:
        warn.append(f"data is {lag} weekday(s) behind: last session {r['last'].date()}, expected {expected.date()}"
                    " (ignore if NSE holiday)")
    if r["fallback"]:
        warn.append(f"no 5-min data, daily fallback used for: {', '.join(r['fallback'])}")
    if eq["portfolio_value"].isna().any() or (eq["portfolio_value"] <= 0).any():
        warn.append("equity curve has NaN / non-positive values")
    alloc = hd["allocation"].sum() if len(hd) else 0.0
    if alloc > 101:
        warn.append(f"holdings allocation {alloc:.1f}% > 100%")
    if not r["upload"]:
        warn.append("S3 upload was OFF (--no-s3)")
    status = "SUCCESS" if not warn else "SUCCESS with warnings"
    last_orders = od[pd.to_datetime(od["date"]) == r["last"]] if len(od) else od
    orders = ", ".join(f"{o.side} {o.symbol} ({o.reason})" for o in last_orders.itertuples()) or "none"
    holds = ", ".join(f"{h.symbol} {h.allocation:.1f}%" for h in hd.itertuples()) or "CASH"
    lines = [f"*{RUN_NAME}: {status}*" + (" ✅" if not warn else " ⚠️"),
             f"Finished {pd.Timestamp.now():%d %b %Y %H:%M} | took {secs / 60:.1f} min",
             f"Data up to: {r['last']:%d %b %Y (%a)}",
             f"Holdings: {holds}",
             f"Orders on {r['last']:%d %b}: {orders}",
             f"S3 upload: {'done' if r['upload'] else 'skipped'}"]
    lines += [f"⚠️ {w}" for w in warn]
    return "\n".join(lines)


RUN_NAME = os.environ.get("RUN_NAME", "ETF Rotation")


if __name__ == "__main__":
    t0 = time.time()
    load_dotenv(config.ENV_FILE)
    RUN_NAME = os.environ.get("RUN_NAME", RUN_NAME)
    try:
        res = main()
    except Exception:
        tb = traceback.format_exc()
        print(tb, file=sys.stderr)
        send_gchat(f"*{RUN_NAME}: FAILED* ❌\n{pd.Timestamp.now():%d %b %Y %H:%M} | "
                   f"after {(time.time() - t0) / 60:.1f} min\nResults were NOT updated.\n```{tb[-1500:]}```")
        sys.exit(2)                                   # 2 = failure already reported (run_backtest.sh skips its alert)
    send_gchat(health_message(res, time.time() - t0))
