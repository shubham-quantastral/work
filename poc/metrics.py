"""Performance metrics from an equity curve + closed-trade log."""
import numpy as np
import pandas as pd

import config

TD = config.TRADING_DAYS_PER_YEAR


def drawdown_series(equity: pd.Series) -> pd.Series:
    return equity / equity.cummax() - 1.0


def compute_metrics(equity_df: pd.DataFrame, trades_df: pd.DataFrame,
                    benchmark_equity: pd.Series | None = None) -> dict:
    eq = equity_df["equity"].astype(float)
    rets = eq.pct_change().dropna()
    n_days = len(eq)
    years = n_days / TD if n_days else float("nan")

    start_v, end_v = float(eq.iloc[0]), float(eq.iloc[-1])
    total_return = end_v / start_v - 1.0
    cagr = (end_v / start_v) ** (1.0 / years) - 1.0 if years and years > 0 else float("nan")
    ann_vol = rets.std() * np.sqrt(TD) if len(rets) else float("nan")
    sharpe = (rets.mean() / rets.std() * np.sqrt(TD)) if rets.std() > 0 else float("nan")
    downside = rets[rets < 0].std()
    sortino = (rets.mean() / downside * np.sqrt(TD)) if downside and downside > 0 else float("nan")

    dd = drawdown_series(eq)
    max_dd = float(dd.min()) if len(dd) else float("nan")
    trough_date = dd.idxmin() if len(dd) else None
    calmar = cagr / abs(max_dd) if max_dd and max_dd < 0 else float("nan")

    closed = trades_df[trades_df["status"] == "closed"] if not trades_df.empty else trades_df
    n_tr = len(closed)
    wins = closed[closed["pnl"] > 0]
    losses = closed[closed["pnl"] <= 0]
    win_rate = len(wins) / n_tr if n_tr else float("nan")
    gross_p = wins["pnl"].sum()
    gross_l = losses["pnl"].sum()
    profit_factor = gross_p / abs(gross_l) if gross_l != 0 else float("nan")

    monthly = eq.resample("ME").last().pct_change().dropna()
    pos_months = int((monthly > 0).sum())

    out = {
        "start_date": str(eq.index[0].date()),
        "end_date": str(eq.index[-1].date()),
        "years": round(years, 2),
        "initial_capital": round(start_v, 2),
        "final_equity": round(end_v, 2),
        "total_return": round(total_return, 4),
        "cagr": round(cagr, 4),
        "annual_volatility": round(ann_vol, 4),
        "sharpe": round(sharpe, 3),
        "sortino": round(sortino, 3),
        "max_drawdown": round(max_dd, 4),
        "max_drawdown_date": str(trough_date.date()) if trough_date is not None else None,
        "calmar": round(calmar, 3),
        "num_trades": int(n_tr),
        "win_rate": round(win_rate, 4),
        "avg_trade_pnl": round(float(closed["pnl"].mean()), 2) if n_tr else None,
        "avg_trade_return_pct": round(float(closed["return_pct"].mean()), 4) if n_tr else None,
        "avg_win_pct": round(float(wins["return_pct"].mean()), 4) if len(wins) else None,
        "avg_loss_pct": round(float(losses["return_pct"].mean()), 4) if len(losses) else None,
        "best_trade_pct": round(float(closed["return_pct"].max()), 4) if n_tr else None,
        "worst_trade_pct": round(float(closed["return_pct"].min()), 4) if n_tr else None,
        "profit_factor": round(profit_factor, 3),
        "positive_months": pos_months,
        "total_months": int(len(monthly)),
        "avg_positions": round(float(equity_df["n_positions"].mean()), 2) if "n_positions" in equity_df else None,
        "pct_days_full": round(float((equity_df["n_positions"] >= config.MAX_POSITIONS).mean()), 4)
        if "n_positions" in equity_df else None,
        "total_costs_paid": round(float(trades_df["cost"].sum()), 2) if not trades_df.empty else 0.0,
    }

    if benchmark_equity is not None and len(benchmark_equity) > 1:
        b = benchmark_equity.reindex(eq.index).ffill().dropna()
        b_rets = b.pct_change().dropna()
        b_years = len(b) / TD
        out["benchmark_symbol"] = config.BENCHMARK_SYMBOL
        out["benchmark_total_return"] = round(float(b.iloc[-1] / b.iloc[0] - 1.0), 4)
        out["benchmark_cagr"] = round(float((b.iloc[-1] / b.iloc[0]) ** (1.0 / b_years) - 1.0), 4)
        out["benchmark_max_drawdown"] = round(float(drawdown_series(b).min()), 4)
        out["benchmark_sharpe"] = round(float(b_rets.mean() / b_rets.std() * np.sqrt(TD)), 3) \
            if b_rets.std() > 0 else None

    return out


def yearly_returns(equity: pd.Series) -> pd.DataFrame:
    ann = equity.resample("YE").last()
    first = pd.Series([equity.iloc[0]], index=[equity.index[0]])
    ann = pd.concat([first, ann]).drop_duplicates()
    ret = ann.pct_change().dropna()
    dd_by_year = equity.groupby(equity.index.year).apply(lambda s: drawdown_series(s).min())
    df = pd.DataFrame({"year": ret.index.year, "return": ret.values})
    df["max_drawdown"] = df["year"].map(dd_by_year).values
    return df.reset_index(drop=True)
