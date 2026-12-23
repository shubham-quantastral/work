import numpy as np
import pandas as pd
from matplotlib.backends.backend_pdf import PdfPages
import matplotlib.pyplot as plt

import config


def _compute_metrics(nav_df: pd.DataFrame, trade_log_df: pd.DataFrame) -> dict:
    nav = nav_df["nav"]
    total_return = nav.iloc[-1] / nav.iloc[0] - 1
    years = (nav.index[-1] - nav.index[0]).days / 365.25
    cagr = (nav.iloc[-1] / nav.iloc[0]) ** (1 / years) - 1 if years > 0 else float("nan")

    daily_returns = nav.pct_change().dropna()
    sharpe = (daily_returns.mean() / daily_returns.std()) * np.sqrt(252) if daily_returns.std() > 0 else float("nan")

    running_max = nav.cummax()
    drawdown = nav / running_max - 1
    max_drawdown = drawdown.min()

    num_trades = len(trade_log_df)
    total_charges = trade_log_df["charge"].sum() if not trade_log_df.empty else 0.0
    win_rate = (trade_log_df["pnl"] > 0).mean() * 100 if not trade_log_df.empty else float("nan")
    avg_pnl_pct = trade_log_df["pnl_pct"].mean() if not trade_log_df.empty else float("nan")

    return {
        "Start date": nav.index[0].date(),
        "End date": nav.index[-1].date(),
        "Initial capital": f"{config.INITIAL_CAPITAL:,.0f}",
        "Final NAV": f"{nav.iloc[-1]:,.0f}",
        "Total return": f"{total_return * 100:.2f}%",
        "CAGR": f"{cagr * 100:.2f}%",
        "Max drawdown": f"{max_drawdown * 100:.2f}%",
        "Sharpe (rf=0)": f"{sharpe:.2f}",
        "Number of closed trades": num_trades,
        "Win rate": f"{win_rate:.1f}%",
        "Avg P&L per trade": f"{avg_pnl_pct:.2f}%",
        "Total charges paid": f"{total_charges:,.0f}",
    }


def build_report(nav_df: pd.DataFrame, trade_log_df: pd.DataFrame, holdings_df: pd.DataFrame,
                  as_of_date, output_path: str) -> None:
    metrics = _compute_metrics(nav_df, trade_log_df)

    with PdfPages(output_path) as pdf:
        # Page 1: equity curve + drawdown
        fig, axes = plt.subplots(2, 1, figsize=(11, 8.5), gridspec_kw={"height_ratios": [3, 1]})
        nav = nav_df["nav"]
        axes[0].plot(nav.index, nav.values, color="#1f77b4", linewidth=1.2)
        axes[0].set_title("Equity Curve")
        axes[0].set_ylabel("NAV (Rs.)")
        axes[0].grid(alpha=0.3)

        drawdown = nav / nav.cummax() - 1
        axes[1].fill_between(drawdown.index, drawdown.values * 100, 0, color="#d62728", alpha=0.4)
        axes[1].set_title("Drawdown (%)")
        axes[1].grid(alpha=0.3)
        fig.tight_layout()
        pdf.savefig(fig)
        plt.close(fig)

        # Page 2: metrics table
        fig, ax = plt.subplots(figsize=(11, 8.5))
        ax.axis("off")
        ax.set_title(f"Strategy Report - as of {as_of_date.date()}", fontsize=14, loc="left")
        rows = [[k, str(v)] for k, v in metrics.items()]
        table = ax.table(cellText=rows, colLabels=["Metric", "Value"], loc="center", cellLoc="left")
        table.auto_set_font_size(False)
        table.set_fontsize(10)
        table.scale(1, 1.6)
        pdf.savefig(fig)
        plt.close(fig)

        # Page 3: current holdings
        fig, ax = plt.subplots(figsize=(11, 8.5))
        ax.axis("off")
        ax.set_title("Current Holdings", fontsize=14, loc="left")
        if holdings_df.empty:
            ax.text(0.05, 0.9, "No open positions.", fontsize=11)
        else:
            display_df = holdings_df.copy()
            display_df["shares"] = display_df["shares"].round(2)
            display_df["last_price"] = display_df["last_price"].round(2)
            display_df["market_value"] = display_df["market_value"].round(0)
            display_df["weight_pct"] = display_df["weight_pct"].round(2)
            table = ax.table(cellText=display_df.values.tolist(), colLabels=display_df.columns.tolist(),
                              loc="center", cellLoc="center")
            table.auto_set_font_size(False)
            table.set_fontsize(8)
            table.scale(1, 1.3)
        pdf.savefig(fig)
        plt.close(fig)

        # Page 4+: trade log tail (most recent 40 closed trades)
        fig, ax = plt.subplots(figsize=(11, 8.5))
        ax.axis("off")
        ax.set_title("Recent Closed Trades", fontsize=14, loc="left")
        if trade_log_df.empty:
            ax.text(0.05, 0.9, "No trades executed.", fontsize=11)
        else:
            tail = trade_log_df.tail(40).copy()
            tail["entry_date"] = pd.to_datetime(tail["entry_date"]).dt.date
            tail["exit_date"] = pd.to_datetime(tail["exit_date"]).dt.date
            tail["entry_price"] = tail["entry_price"].round(2)
            tail["exit_price"] = tail["exit_price"].round(2)
            tail["shares"] = tail["shares"].round(2)
            tail["pnl"] = tail["pnl"].round(0)
            tail["pnl_pct"] = tail["pnl_pct"].round(2)
            display_cols = ["symbol", "entry_date", "exit_date", "entry_price", "exit_price",
                             "shares", "exit_reason", "pnl", "pnl_pct"]
            tail = tail[display_cols]
            table = ax.table(cellText=tail.values.tolist(), colLabels=tail.columns.tolist(),
                              loc="center", cellLoc="center")
            table.auto_set_font_size(False)
            table.set_fontsize(7)
            table.scale(1, 1.2)
        pdf.savefig(fig)
        plt.close(fig)
