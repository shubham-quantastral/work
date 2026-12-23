"""Performance metrics (etf_strategy definitions + the study's: split periods, weekly streaks, PF ex-top-3...)."""
import numpy as np
import pandas as pd

import config

TRADING_DAYS = 252
SPLIT_DATE = "2024-07-01"      # study: Apr-22 -> Jun-24 | Jul-24 -> Nov-26


def compute_drawdown(v: pd.Series) -> pd.Series:
    return v / v.cummax() - 1.0


def _sharpe(r: pd.Series) -> float:
    r = r.dropna()
    return float(r.mean() / r.std() * np.sqrt(TRADING_DAYS)) if len(r) > 1 and r.std() > 0 else float("nan")


def _cagr(v: pd.Series) -> float:
    yrs = (v.index[-1] - v.index[0]).days / 365.25
    return float((v.iloc[-1] / v.iloc[0]) ** (1 / yrs) - 1) if yrs > 0 else float("nan")


def _streaks(flags) -> tuple:
    best = {True: 0, False: 0}
    cur, last = 0, None
    for f in flags:
        cur = cur + 1 if f == last else 1
        last = f
        best[f] = max(best[f], cur)
    return best[True], best[False]


def series_stats(v: pd.Series) -> dict:
    """Stats of one value series (strategy or benchmark). v starts at the initial capital on day 0."""
    r = v.pct_change()
    dd = compute_drawdown(v)
    trough = dd.idxmin()
    peak = v.loc[:trough].idxmax()
    after = v.loc[trough:]
    rec = after[after >= v.loc[peak]]
    recovery = (v.index.get_loc(rec.index[0]) - v.index.get_loc(trough)) if len(rec) else None
    weekly = v.resample("W-FRI").last().pct_change().dropna()
    mdd = float(dd.min())
    cagr = _cagr(v)
    first = v[v.index < SPLIT_DATE]
    second = v[v.index >= first.index[-1]]
    return {
        "growth_of_1": float(v.iloc[-1] / v.iloc[0]),
        "cagr": cagr,
        "sharpe": _sharpe(r),
        "annual_volatility": float(r.std() * TRADING_DAYS ** 0.5),
        "max_drawdown_pct": mdd,
        "max_drawdown_rupees": float(v.cummax().loc[trough] - v.loc[trough]),
        "mdd_peak": peak, "mdd_trough": trough,
        "mdd_recovery_sessions": recovery,
        "mdd_unrecovered_sessions": None if len(rec) else len(after) - 1,
        "return_over_mdd": cagr / abs(mdd) if mdd else float("nan"),
        "h1": (_cagr(first), _sharpe(first.pct_change()), float(compute_drawdown(first).min())),
        "h2": (_cagr(second), _sharpe(second.pct_change()), float(compute_drawdown(second).min())),
        "weekly_streaks": _streaks(list(weekly > 0)),
        "positive_weeks": int((weekly > 0).sum()), "total_weeks": len(weekly),
    }


def trade_stats(tr: pd.DataFrame) -> dict:
    if tr.empty:
        return {"total_trades": 0}
    r = tr["pnl_pct"]
    win, loss = r[r > 0], r[r <= 0]
    top3 = r.sort_values(ascending=False).iloc[3:]
    pf = lambda x: x[x > 0].sum() / abs(x[x <= 0].sum()) if (x <= 0).any() and x[x <= 0].sum() else float("nan")
    ordered = tr.sort_values(["exit_date", "entry_date"])
    return {
        "total_trades": len(tr),
        "win_rate": float((r > 0).mean()),
        "avg_return_pct": float(r.mean()),
        "avg_win_pct": float(win.mean()) if len(win) else float("nan"),
        "avg_loss_pct": float(loss.mean()) if len(loss) else float("nan"),
        "avg_days_held": float(tr["days_held"].mean()),
        "profit_factor": pf(r),
        "profit_factor_ex_top3": pf(top3),
        "profit_factor_rupees": float(tr.loc[tr.pnl > 0, "pnl"].sum() / abs(tr.loc[tr.pnl <= 0, "pnl"].sum()))
        if (tr.pnl <= 0).any() else float("nan"),
        "trade_streaks": _streaks(list(ordered["pnl"] > 0)),
        "total_pnl": float(tr["pnl"].sum()),
        "avg_pnl_per_trade": float(tr["pnl"].mean()),
        "max_win": float(tr["pnl"].max()), "max_loss": float(tr["pnl"].min()),
        "winners": int((tr.pnl > 0).sum()), "losers": int((tr.pnl <= 0).sum()),
        "best_trade_pct": float(r.max()), "worst_trade_pct": float(r.min()),
    }


def by_leg(tr: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for leg, g in [("all", tr)] + list(tr.groupby("leg")):
        r = g["pnl_pct"]
        rows.append(dict(leg=leg, trades=len(g), win_rate=(r > 0).mean(), avg_pct=r.mean(),
                         avg_win_pct=r[r > 0].mean(), avg_loss_pct=r[r <= 0].mean(), avg_days=g["days_held"].mean(),
                         pnl=g["pnl"].sum()))
    return pd.DataFrame(rows)


def exit_table(tr: pd.DataFrame) -> pd.DataFrame:
    g = tr.groupby("exit_reason")["pnl_pct"]
    return pd.DataFrame({"trades": g.size(), "avg_pct": g.mean(), "win_rate": g.apply(lambda x: (x > 0).mean())})


def etf_table(tr: pd.DataFrame) -> pd.DataFrame:
    g = tr.groupby(["symbol", "leg"])
    out = pd.DataFrame({"trades": g.size(), "win_rate": g["pnl_pct"].apply(lambda x: (x > 0).mean()),
                        "avg_pct": g["pnl_pct"].mean(), "sum_pct": g["pnl_pct"].sum(), "pnl": g["pnl"].sum()})
    return out.reset_index().sort_values("sum_pct", ascending=False)


def calendar_years(equity_df: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for col in ["portfolio_value", "benchmark_value"]:
        v = equity_df[col]
        y = v.resample("YE").last()
        prev = pd.concat([pd.Series([v.iloc[0]]), y.iloc[:-1]]).to_numpy()
        rows.append(pd.Series(y.to_numpy() / prev - 1, index=y.index.year, name=col))
    out = pd.concat(rows, axis=1)
    out.columns = ["strategy", "niftybees"]
    out["difference"] = out["strategy"] - out["niftybees"]
    out["max_drawdown"] = compute_drawdown(equity_df["portfolio_value"]).resample("YE").min().to_numpy()
    return out


def compute_metrics(equity_df: pd.DataFrame, trade_df: pd.DataFrame, orders_df: pd.DataFrame) -> dict:
    v = equity_df["portfolio_value"]
    s = series_stats(v)
    b = series_stats(equity_df["benchmark_value"])
    monthly = v.resample("ME").last().pct_change().dropna()
    weeks_mode = equity_df["mode"].resample("W-FRI").last().value_counts().to_dict()
    m = {
        "start_date": v.index[0], "end_date": v.index[-1],
        "start_value": float(config.CAPITAL), "end_value": float(v.iloc[-1]),
        "total_return": float(v.iloc[-1] / config.CAPITAL - 1),
        **s, **trade_stats(trade_df),
        "bench": b,
        "positive_months": int((monthly > 0).sum()), "total_months": len(monthly),
        "exit_counts": trade_df["exit_reason"].value_counts().to_dict() if len(trade_df) else {},
        "core_trades": int((trade_df["leg"] == "core").sum()) if len(trade_df) else 0,
        "sector_trades": int((trade_df["leg"] == "sector").sum()) if len(trade_df) else 0,
        "weeks_by_mode": weeks_mode,
        "avg_exposure": float(equity_df["exposure"].mean()),
        "total_fees_paid": float(orders_df["fee"].sum()) if len(orders_df) else 0.0,
    }
    return m
