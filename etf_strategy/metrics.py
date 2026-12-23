"""Performance metrics (same definitions as POLARIS/metrics.py, plus the spec's split-period Sharpe)."""
import numpy as np
import pandas as pd

import config

TRADING_DAYS = 252


def compute_drawdown(portfolio_value: pd.Series) -> pd.Series:
    return portfolio_value / portfolio_value.cummax() - 1.0


def _sharpe(r: pd.Series) -> float:
    return float(r.mean() / r.std() * np.sqrt(TRADING_DAYS)) if len(r) > 1 and r.std() > 0 else float("nan")


def compute_metrics(equity_df: pd.DataFrame, trade_log_df: pd.DataFrame) -> dict:
    returns = equity_df["daily_return"].dropna()
    pv = equity_df["portfolio_value"]

    years = len(equity_df) / TRADING_DAYS
    start_value, end_value = float(config.CAPITAL), pv.iloc[-1]
    total_return = end_value / start_value - 1.0
    cagr = (end_value / start_value) ** (1.0 / years) - 1.0 if years > 0 else float("nan")
    cal_years = (pv.index[-1] - pv.index[0]).days / 365.25
    cagr_calendar = (end_value / start_value) ** (1.0 / cal_years) - 1.0

    dd = compute_drawdown(pv)
    max_dd_pct = min(dd.min(), pv.iloc[0] / start_value - 1)
    trough = dd.idxmin()
    max_dd_rupees = pv.cummax().loc[trough] - pv.loc[trough]

    closed = trade_log_df[trade_log_df["days_held"] != "open"] if not trade_log_df.empty else trade_log_df
    total_trades = len(closed)
    wins, losses = closed[closed["pnl"] > 0], closed[closed["pnl"] <= 0]
    gross_loss = losses["pnl"].sum()

    monthly_returns = pv.resample("ME").last().pct_change().dropna()

    rev = closed[closed["sleeve"] == "reversal"] if total_trades else closed
    return {
        "start_date": equity_df.index[0],
        "end_date": equity_df.index[-1],
        "years": years,
        "start_value": start_value,
        "end_value": end_value,
        "growth_of_1": end_value / start_value,
        "total_return": total_return,
        "cagr": cagr,
        "cagr_calendar": cagr_calendar,
        "annual_volatility": returns.std() * TRADING_DAYS ** 0.5,
        "sharpe": _sharpe(returns),
        "sharpe_oct23_dec24": _sharpe(returns[:"2024-12-31"]),
        "sharpe_jan25_end": _sharpe(returns["2025-01-01":]),
        "max_drawdown_pct": max_dd_pct,
        "max_drawdown_rupees": max_dd_rupees,
        "calmar": cagr / abs(max_dd_pct) if max_dd_pct else float("nan"),
        "total_trades": total_trades,
        "win_rate": len(wins) / total_trades if total_trades else float("nan"),
        "profit_factor": wins["pnl"].sum() / abs(gross_loss) if gross_loss else float("nan"),
        "total_pnl": closed["pnl"].sum() if total_trades else 0.0,
        "avg_pnl_per_trade": closed["pnl"].mean() if total_trades else float("nan"),
        "avg_win": wins["pnl"].mean() if len(wins) else float("nan"),
        "avg_loss": losses["pnl"].mean() if len(losses) else float("nan"),
        "max_win": closed["pnl"].max() if total_trades else float("nan"),
        "max_loss": closed["pnl"].min() if total_trades else float("nan"),
        "winners": len(wins),
        "losers": len(losses),
        "positive_months": int((monthly_returns > 0).sum()),
        "total_months": len(monthly_returns),
        "exit_counts": closed["exit_reason"].value_counts().to_dict() if total_trades else {},
        "rotation_positions": int((trade_log_df["sleeve"] == "rotation").sum()) if len(trade_log_df) else 0,
        "reversal_trades": int((trade_log_df["sleeve"] == "reversal").sum()) if len(trade_log_df) else 0,
        "reversal_win_rate": float((rev["pnl"] > 0).mean()) if len(rev) else float("nan"),
        "pct_days_reversal": float((equity_df["num_reversal"] > 0).mean()),
        "avg_holdings": equity_df["num_holdings"].mean(),
        "avg_exposure": equity_df["exposure"].mean(),
        "pct_days_full_invested": (equity_df["exposure"] >= 0.999).mean(),
        "pct_days_risk_on": equity_df["risk_on"].mean(),
        "total_fees_paid": 0.0,
    }


def compute_fees(orders_log_df: pd.DataFrame) -> float:
    return orders_log_df["fee"].sum() if not orders_log_df.empty else 0.0
