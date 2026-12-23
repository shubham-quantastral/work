import numpy as np
import pandas as pd

TRADING_DAYS = 252


def compute_drawdown(portfolio_value: pd.Series) -> pd.Series:
    running_max = portfolio_value.cummax()
    return portfolio_value / running_max - 1.0


def compute_metrics(equity_df: pd.DataFrame, trade_log_df: pd.DataFrame) -> dict:
    returns = equity_df["daily_return"].dropna()
    portfolio_value = equity_df["portfolio_value"]

    years = len(equity_df) / TRADING_DAYS
    start_value = portfolio_value.iloc[0]
    end_value = portfolio_value.iloc[-1]
    total_return = end_value / start_value - 1.0
    cagr = (end_value / start_value) ** (1.0 / years) - 1.0 if years > 0 else float("nan")

    ann_vol = returns.std() * (TRADING_DAYS ** 0.5)
    sharpe = _sharpe(returns)

    drawdown_pct = compute_drawdown(portfolio_value)
    max_dd_pct = drawdown_pct.min()
    trough_date = drawdown_pct.idxmin()
    max_dd_rupees = portfolio_value.cummax().loc[trough_date] - portfolio_value.loc[trough_date]
    calmar = cagr / abs(max_dd_pct) if max_dd_pct not in (0, float("nan")) else float("nan")

    # Trade-based stats (closed round-trips only; still-open positions are excluded)
    closed = trade_log_df[trade_log_df["days_held"] != "open"] if not trade_log_df.empty else trade_log_df
    total_trades = len(closed)
    wins = closed[closed["pnl"] > 0]
    losses = closed[closed["pnl"] <= 0]

    win_rate = len(wins) / total_trades if total_trades else float("nan")
    gross_profit = wins["pnl"].sum()
    gross_loss = losses["pnl"].sum()
    profit_factor = gross_profit / abs(gross_loss) if gross_loss != 0 else float("nan")

    monthly = portfolio_value.resample("ME").last()
    monthly_returns = monthly.pct_change().dropna()
    positive_months = int((monthly_returns > 0).sum())
    total_months = len(monthly_returns)

    exit_counts = closed["exit_reason"].value_counts().to_dict() if total_trades else {}
    total_fees = 0.0  # tracked separately via orders_log if needed

    if "exposure" in equity_df.columns:
        avg_exposure = equity_df["exposure"].mean()
        pct_days_full_invested = (equity_df["exposure"] >= 0.999).mean()
    else:
        avg_exposure = float("nan")
        pct_days_full_invested = float("nan")

    return {
        "start_date": equity_df.index[0],
        "end_date": equity_df.index[-1],
        "years": years,
        "start_value": start_value,
        "end_value": end_value,
        "total_return": total_return,
        "cagr": cagr,
        "annual_volatility": ann_vol,
        "sharpe": sharpe,
        "max_drawdown_pct": max_dd_pct,
        "max_drawdown_rupees": max_dd_rupees,
        "calmar": calmar,
        "total_trades": total_trades,
        "win_rate": win_rate,
        "profit_factor": profit_factor,
        "total_pnl": closed["pnl"].sum() if total_trades else 0.0,
        "avg_pnl_per_trade": closed["pnl"].mean() if total_trades else float("nan"),
        "avg_win": wins["pnl"].mean() if len(wins) else float("nan"),
        "avg_loss": losses["pnl"].mean() if len(losses) else float("nan"),
        "max_win": closed["pnl"].max() if total_trades else float("nan"),
        "max_loss": closed["pnl"].min() if total_trades else float("nan"),
        "winners": len(wins),
        "losers": len(losses),
        "positive_months": positive_months,
        "total_months": total_months,
        "exit_counts": exit_counts,
        "total_fees_paid": total_fees,
        "avg_holdings": equity_df["num_holdings"].mean(),
        "avg_exposure": avg_exposure,
        "pct_days_full_invested": pct_days_full_invested,
    }


def _sharpe(returns: pd.Series) -> float:
    std = returns.std()
    return (returns.mean() / std) * (TRADING_DAYS ** 0.5) if std > 0 else float("nan")


def compute_benchmark_stats(equity_df: pd.DataFrame, oos_start: str) -> dict:
    """Down-beta (beta to NIFTY on days NIFTY fell) and in-sample / out-of-sample Sharpe."""
    returns = equity_df["daily_return"]
    stats = {"down_beta": float("nan"), "beta": float("nan")}
    if "benchmark_close" in equity_df.columns:
        bench = equity_df["benchmark_close"].pct_change()
        both = pd.concat([returns, bench], axis=1, keys=["strat", "bench"]).dropna()
        if len(both) > 2 and both["bench"].var() > 0:
            stats["beta"] = both["strat"].cov(both["bench"]) / both["bench"].var()
        down = both[both["bench"] < 0]
        if len(down) > 2 and down["bench"].var() > 0:
            stats["down_beta"] = down["strat"].cov(down["bench"]) / down["bench"].var()

    oos_ts = pd.Timestamp(oos_start)
    stats["is_sharpe"] = _sharpe(returns[returns.index < oos_ts].dropna())
    stats["oos_sharpe"] = _sharpe(returns[returns.index >= oos_ts].dropna())
    return stats


def compute_turnover(orders_log_df: pd.DataFrame, equity_df: pd.DataFrame, hedge_symbol: str) -> dict:
    """Stock turnover per rebalance = (buys + sells notional) / NAV on each rebalance day,
    averaged; annual cost drag = total stock fees / average NAV / years."""
    out = {"turnover_per_rebalance": float("nan"), "annual_cost_drag": float("nan"),
           "gate_switches": 0, "gate_switches_per_year": float("nan")}
    if orders_log_df.empty:
        return out
    stock_orders = orders_log_df[orders_log_df["symbol"] != hedge_symbol]
    years = len(equity_df) / TRADING_DAYS

    if "is_rebalance" in equity_df.columns:
        rebalance_dates = equity_df.index[equity_df["is_rebalance"].astype(bool)][1:]  # skip initial build
        traded = stock_orders.groupby("date")["notional"].sum()
        per_rebalance = traded.reindex(rebalance_dates).fillna(0.0) / equity_df["portfolio_value"].reindex(rebalance_dates)
        if len(per_rebalance):
            out["turnover_per_rebalance"] = per_rebalance.mean()

    if years > 0:
        out["annual_cost_drag"] = stock_orders["fee"].sum() / equity_df["portfolio_value"].mean() / years

    if "exposure" in equity_df.columns:
        switches = int((equity_df["exposure"].diff().fillna(0) != 0).sum())
        out["gate_switches"] = switches
        out["gate_switches_per_year"] = switches / years if years > 0 else float("nan")
    return out


def compute_fees(orders_log_df: pd.DataFrame) -> float:
    return orders_log_df["fee"].sum() if not orders_log_df.empty else 0.0
