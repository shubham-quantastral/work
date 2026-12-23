"""
Comprehensive P&L analysis and charts for Strategy A.
Reads strategy_a_trades.csv from S3, writes all outputs directly back to S3.
Run after backtest.py.
"""

from pathlib import Path

import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.ticker as mticker
import matplotlib.dates as mdates
from matplotlib.gridspec import GridSpec
from dotenv import load_dotenv
import warnings
warnings.filterwarnings("ignore")

load_dotenv(Path(__file__).parent / ".env")

import config
import s3_utils

INITIAL_CAPITAL = config.INITIAL_CAPITAL
STYLE = {
    "win":  "#2ecc71",
    "loss": "#e74c3c",
    "skip": "#95a5a6",
    "line": "#2980b9",
    "bg":   "#f8f9fa",
}


# ─────────────────────────────────────────────────────────────────────────────
# Data prep
# ─────────────────────────────────────────────────────────────────────────────

def load_and_prepare() -> tuple[pd.DataFrame, pd.DataFrame]:
    raw = s3_utils.read_csv("strategy_a_trades.csv", parse_dates=["expiry"])
    raw["expiry"] = pd.to_datetime(raw["expiry"]).dt.date

    trades = raw[raw["traded"]].copy()
    trades["expiry_dt"]   = pd.to_datetime(trades["expiry"])
    trades["month"]       = trades["expiry_dt"].dt.to_period("M")
    trades["year"]        = trades["expiry_dt"].dt.year
    trades["win"]         = trades["pnl_pts"] > 0
    trades["cum_pnl_rs"]  = trades["pnl_rs"].cumsum()
    trades["equity"]      = INITIAL_CAPITAL + trades["cum_pnl_rs"]
    trades["peak"]        = trades["equity"].cummax()
    trades["drawdown_rs"] = trades["equity"] - trades["peak"]
    trades["drawdown_pct"]= trades["drawdown_rs"] / trades["peak"] * 100
    return raw, trades


# ─────────────────────────────────────────────────────────────────────────────
# Trade log (rich CSV → S3)
# ─────────────────────────────────────────────────────────────────────────────

def save_trade_log(trades: pd.DataFrame) -> None:
    log = trades[[
        "expiry", "spot_at_entry", "atm_strike",
        "opening_range", "atm_straddle", "gr",
        "short_put_K", "long_put_K", "short_call_K", "long_call_K",
        "credit_pts", "settle_val_pts", "cost_pts", "pnl_pts", "pnl_rs",
        "win", "equity",
    ]].copy()
    log.columns = [
        "Expiry", "Spot@09:45", "ATM_Strike",
        "Opening_Range", "ATM_Straddle", "GR_Ratio",
        "Short_Put", "Long_Put", "Short_Call", "Long_Call",
        "Credit_Pts", "Settle_Val_Pts", "Cost_Pts", "PnL_Pts", "PnL_Rs",
        "Win", "Equity_Rs",
    ]
    log["PnL_Pts"]    = log["PnL_Pts"].round(2)
    log["PnL_Rs"]     = log["PnL_Rs"].round(0).astype(int)
    log["Equity_Rs"]  = log["Equity_Rs"].round(0).astype(int)
    log["GR_Ratio"]   = log["GR_Ratio"].round(4)
    log["Credit_Pts"] = log["Credit_Pts"].round(2)
    log["Cost_Pts"]   = log["Cost_Pts"].round(2)
    s3_utils.write_csv(log, "strategy_a_tradelog.csv")


# ─────────────────────────────────────────────────────────────────────────────
# Metrics
# ─────────────────────────────────────────────────────────────────────────────

def compute_metrics(raw: pd.DataFrame, trades: pd.DataFrame) -> dict:
    wins  = trades[trades["win"]]
    loss  = trades[~trades["win"]]

    total_days = (pd.to_datetime(trades["expiry"].max()) -
                  pd.to_datetime(trades["expiry"].min())).days
    years = max(total_days / 365.25, 0.01)

    final_equity = INITIAL_CAPITAL + trades["pnl_rs"].sum()
    cagr  = (final_equity / INITIAL_CAPITAL) ** (1 / years) - 1

    weekly_ret = trades["pnl_rs"] / INITIAL_CAPITAL
    sharpe = (weekly_ret.mean() / weekly_ret.std() * np.sqrt(52)
              if weekly_ret.std() > 0 else 0)

    max_dd = trades["drawdown_pct"].min()
    calmar = (cagr * 100) / abs(max_dd) if max_dd != 0 else 0
    pf     = (wins["pnl_rs"].sum() / abs(loss["pnl_rs"].sum())
              if not loss.empty and loss["pnl_rs"].sum() != 0 else float("inf"))

    return {
        "expiries_evaluated": len(raw),
        "trades_executed":    len(trades),
        "skipped":            len(raw) - len(trades),
        "win_rate_pct":       len(wins) / len(trades) * 100,
        "profit_factor":      round(pf, 2),
        "expectancy_rs":      round(trades["pnl_rs"].mean(), 0),
        "total_pnl_rs":       round(trades["pnl_rs"].sum(), 0),
        "initial_capital_rs": INITIAL_CAPITAL,
        "final_equity_rs":    round(final_equity, 0),
        "cagr_pct":           round(cagr * 100, 2),
        "sharpe_weekly":      round(sharpe, 2),
        "max_drawdown_pct":   round(max_dd, 2),
        "calmar_ratio":       round(calmar, 2),
        "avg_credit_pts":     round(trades["credit_pts"].mean(), 2),
        "avg_cost_pts":       round(trades["cost_pts"].mean(), 2),
        "avg_pnl_pts":        round(trades["pnl_pts"].mean(), 2),
        "best_trade_rs":      round(trades["pnl_rs"].max(), 0),
        "worst_trade_rs":     round(trades["pnl_rs"].min(), 0),
        "avg_gr_on_traded":   round(trades["gr"].mean(), 4),
        "backtest_years":     round(years, 2),
    }


def print_metrics(m: dict) -> None:
    sep = "=" * 62
    print(f"\n{sep}")
    print("  STRATEGY A — QUIET-DAY HARVEST  |  BACKTEST SUMMARY")
    print(sep)
    print(f"  Period          : {m['backtest_years']:.1f} years")
    print(f"  Initial Capital : Rs {m['initial_capital_rs']:>12,.0f}")
    print(f"  Final Equity    : Rs {m['final_equity_rs']:>12,.0f}")
    print(f"  Total P&L       : Rs {m['total_pnl_rs']:>+12,.0f}")
    print(f"  CAGR            : {m['cagr_pct']:>+.2f}%")
    print(f"  Sharpe (weekly) : {m['sharpe_weekly']:.2f}")
    print(f"  Max Drawdown    : {m['max_drawdown_pct']:.2f}%")
    print(f"  Calmar Ratio    : {m['calmar_ratio']:.2f}")
    print(f"  ─────────────────────────────────────────────────────")
    print(f"  Expiries evald  : {m['expiries_evaluated']}")
    print(f"  Trades          : {m['trades_executed']}")
    print(f"  Skipped (gate)  : {m['skipped']}")
    print(f"  Win rate        : {m['win_rate_pct']:.1f}%")
    print(f"  Profit factor   : {m['profit_factor']:.2f}")
    print(f"  Expectancy      : Rs {m['expectancy_rs']:+,.0f} / trade")
    print(f"  Best trade      : Rs {m['best_trade_rs']:+,.0f}")
    print(f"  Worst trade     : Rs {m['worst_trade_rs']:+,.0f}")
    print(f"  Avg credit      : {m['avg_credit_pts']:.1f} pts")
    print(f"  Avg cost        : {m['avg_cost_pts']:.2f} pts")
    print(f"  Avg P&L/trade   : {m['avg_pnl_pts']:+.1f} pts")
    print(sep)


def save_metrics(m: dict) -> None:
    df = pd.DataFrame([{"Metric": k, "Value": v} for k, v in m.items()])
    s3_utils.write_csv(df, "strategy_a_metrics.csv")


# ─────────────────────────────────────────────────────────────────────────────
# Charts (all saved directly to S3 via BytesIO)
# ─────────────────────────────────────────────────────────────────────────────

def _fmt_rs(x, _):
    if abs(x) >= 1e7:  return f"₹{x/1e7:.1f}Cr"
    if abs(x) >= 1e5:  return f"₹{x/1e5:.1f}L"
    return f"₹{x:,.0f}"


def chart_equity_curve(trades: pd.DataFrame, m: dict) -> None:
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(14, 8), sharex=True,
                                   gridspec_kw={"height_ratios": [3, 1]})
    fig.patch.set_facecolor(STYLE["bg"])
    dates = trades["expiry_dt"]

    ax1.set_facecolor(STYLE["bg"])
    ax1.plot(dates, trades["equity"], color=STYLE["line"], lw=2, zorder=3)
    ax1.fill_between(dates, INITIAL_CAPITAL, trades["equity"],
                     where=trades["equity"] >= INITIAL_CAPITAL,
                     alpha=0.15, color=STYLE["win"])
    ax1.fill_between(dates, INITIAL_CAPITAL, trades["equity"],
                     where=trades["equity"] < INITIAL_CAPITAL,
                     alpha=0.15, color=STYLE["loss"])
    ax1.axhline(INITIAL_CAPITAL, color="gray", lw=1, ls="--", alpha=0.6)
    ax1.yaxis.set_major_formatter(mticker.FuncFormatter(_fmt_rs))
    ax1.set_title(
        f"Strategy A — Equity Curve  |  CAGR {m['cagr_pct']:+.1f}%  "
        f"Sharpe {m['sharpe_weekly']:.2f}  MaxDD {m['max_drawdown_pct']:.1f}%",
        fontsize=13, fontweight="bold", pad=12)
    ax1.set_ylabel("Portfolio Value", fontsize=11)
    ax1.grid(True, alpha=0.3)

    ax2.set_facecolor(STYLE["bg"])
    ax2.fill_between(dates, trades["drawdown_pct"], 0,
                     color=STYLE["loss"], alpha=0.6)
    ax2.plot(dates, trades["drawdown_pct"], color=STYLE["loss"], lw=1)
    ax2.set_ylabel("Drawdown %", fontsize=10)
    ax2.set_xlabel("Expiry Date", fontsize=11)
    ax2.grid(True, alpha=0.3)
    ax2.xaxis.set_major_formatter(mdates.DateFormatter("%b'%y"))
    ax2.xaxis.set_major_locator(mdates.MonthLocator(interval=3))
    plt.setp(ax2.xaxis.get_majorticklabels(), rotation=30, ha="right")
    plt.tight_layout()
    s3_utils.save_fig(fig, "charts/01_equity_curve.png")
    print("  Chart → charts/01_equity_curve.png")


def chart_monthly_pnl(trades: pd.DataFrame) -> None:
    monthly = trades.groupby("month")["pnl_rs"].sum().reset_index()
    monthly["month_dt"] = monthly["month"].dt.to_timestamp()
    monthly["color"]    = monthly["pnl_rs"].apply(
        lambda x: STYLE["win"] if x >= 0 else STYLE["loss"])

    fig, ax = plt.subplots(figsize=(14, 5))
    fig.patch.set_facecolor(STYLE["bg"])
    ax.set_facecolor(STYLE["bg"])
    bars = ax.bar(monthly["month_dt"], monthly["pnl_rs"] / 1000,
                  color=monthly["color"], width=20, alpha=0.85, edgecolor="white")
    ax.axhline(0, color="black", lw=0.8)
    for bar, val in zip(bars, monthly["pnl_rs"]):
        h = bar.get_height()
        ax.text(bar.get_x() + bar.get_width() / 2,
                h + (0.5 if h >= 0 else -0.5),
                f"₹{val/1000:.0f}K",
                ha="center", va="bottom" if h >= 0 else "top", fontsize=7)
    ax.set_title("Monthly P&L (Rs '000)", fontsize=13, fontweight="bold", pad=10)
    ax.set_ylabel("P&L (Rs '000)", fontsize=11)
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b'%y"))
    ax.xaxis.set_major_locator(mdates.MonthLocator(interval=2))
    plt.setp(ax.xaxis.get_majorticklabels(), rotation=30, ha="right")
    ax.grid(True, axis="y", alpha=0.3)
    plt.tight_layout()
    s3_utils.save_fig(fig, "charts/02_monthly_pnl.png")
    print("  Chart → charts/02_monthly_pnl.png")


def chart_yearly_pnl(trades: pd.DataFrame) -> None:
    yearly = trades.groupby("year").agg(
        pnl_rs=("pnl_rs", "sum"),
        trades=("pnl_rs", "count"),
        wins=("win", "sum"),
    ).reset_index()
    yearly["win_rate"] = yearly["wins"] / yearly["trades"] * 100
    yearly["color"]    = yearly["pnl_rs"].apply(
        lambda x: STYLE["win"] if x >= 0 else STYLE["loss"])

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(14, 5))
    fig.patch.set_facecolor(STYLE["bg"])
    for ax in (ax1, ax2):
        ax.set_facecolor(STYLE["bg"])

    bars = ax1.bar(yearly["year"].astype(str), yearly["pnl_rs"] / 1e5,
                   color=yearly["color"], alpha=0.85, edgecolor="white", width=0.5)
    for bar, val in zip(bars, yearly["pnl_rs"]):
        h = bar.get_height()
        ax1.text(bar.get_x() + bar.get_width() / 2,
                 h + (0.1 if h >= 0 else -0.1),
                 f"₹{val/1e5:.1f}L", ha="center",
                 va="bottom" if h >= 0 else "top", fontsize=9, fontweight="bold")
    ax1.axhline(0, color="black", lw=0.8)
    ax1.set_title("Yearly P&L (Rs Lakhs)", fontsize=12, fontweight="bold")
    ax1.set_ylabel("P&L (Rs Lakhs)", fontsize=11)
    ax1.grid(True, axis="y", alpha=0.3)

    ax2.bar(yearly["year"].astype(str), yearly["win_rate"],
            color=STYLE["line"], alpha=0.75, edgecolor="white", width=0.5)
    for i, (_, row) in enumerate(yearly.iterrows()):
        ax2.text(i, row["win_rate"] + 1,
                 f"{row['win_rate']:.0f}%\n({int(row['wins'])}/{int(row['trades'])})",
                 ha="center", va="bottom", fontsize=9)
    ax2.axhline(50, color="gray", lw=1, ls="--", alpha=0.6)
    ax2.set_ylim(0, 115)
    ax2.set_title("Yearly Win Rate", fontsize=12, fontweight="bold")
    ax2.set_ylabel("Win Rate %", fontsize=11)
    ax2.grid(True, axis="y", alpha=0.3)
    plt.tight_layout()
    s3_utils.save_fig(fig, "charts/03_yearly_pnl.png")
    print("  Chart → charts/03_yearly_pnl.png")


def chart_pnl_distribution(trades: pd.DataFrame) -> None:
    wins = trades[trades["win"]]["pnl_rs"]
    loss = trades[~trades["win"]]["pnl_rs"]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(14, 5))
    fig.patch.set_facecolor(STYLE["bg"])
    for ax in (ax1, ax2):
        ax.set_facecolor(STYLE["bg"])

    ax1.hist(wins / 1000, bins=25, color=STYLE["win"], alpha=0.7, label="Win")
    ax1.hist(loss / 1000, bins=15, color=STYLE["loss"], alpha=0.7, label="Loss")
    ax1.axvline(trades["pnl_rs"].mean() / 1000, color="black", lw=2, ls="--",
                label=f"Mean ₹{trades['pnl_rs'].mean():,.0f}")
    ax1.set_title("P&L Distribution (Rs '000)", fontsize=12, fontweight="bold")
    ax1.set_xlabel("P&L per trade (Rs '000)")
    ax1.set_ylabel("Frequency")
    ax1.legend()
    ax1.grid(True, alpha=0.3)

    ax2.bar(["Wins", "Losses"], [len(wins), len(loss)],
            color=[STYLE["win"], STYLE["loss"]], alpha=0.85, edgecolor="white", width=0.4)
    ax2.text(0, len(wins) + 0.3,
             f"{len(wins)/len(trades)*100:.1f}%\nAvg ₹{wins.mean():,.0f}",
             ha="center", va="bottom", fontsize=10)
    ax2.text(1, len(loss) + 0.3,
             f"{len(loss)/len(trades)*100:.1f}%\nAvg ₹{loss.mean():,.0f}",
             ha="center", va="bottom", fontsize=10)
    ax2.set_title("Win / Loss Count", fontsize=12, fontweight="bold")
    ax2.set_ylabel("Number of Trades")
    ax2.grid(True, axis="y", alpha=0.3)
    plt.tight_layout()
    s3_utils.save_fig(fig, "charts/04_pnl_distribution.png")
    print("  Chart → charts/04_pnl_distribution.png")


def chart_gr_analysis(raw: pd.DataFrame, trades: pd.DataFrame) -> None:
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(14, 5))
    fig.patch.set_facecolor(STYLE["bg"])
    for ax in (ax1, ax2):
        ax.set_facecolor(STYLE["bg"])

    traded_gr = trades["gr"]
    skipped_gr = raw[~raw["traded"]]["gr"].dropna()
    skipped_gr = skipped_gr[skipped_gr < 5]

    ax1.hist(traded_gr, bins=20, color=STYLE["win"], alpha=0.7, label="Traded (gr≤0.55)")
    ax1.hist(skipped_gr, bins=20, color=STYLE["skip"], alpha=0.6, label="Skipped (gr>0.55)")
    ax1.axvline(config.GR_THRESHOLD, color="red", lw=2, ls="--",
                label=f"Gate = {config.GR_THRESHOLD}")
    ax1.set_title("Gamma Ratio Distribution", fontsize=12, fontweight="bold")
    ax1.set_xlabel("GR = Opening Range / ATM Straddle")
    ax1.set_ylabel("Frequency")
    ax1.legend()
    ax1.grid(True, alpha=0.3)

    sc = ax2.scatter(trades["gr"], trades["pnl_rs"] / 1000,
                     c=trades["pnl_rs"], cmap="RdYlGn",
                     alpha=0.7, s=50, edgecolors="white", lw=0.3)
    ax2.axhline(0, color="black", lw=0.8, ls="--")
    ax2.axvline(config.GR_THRESHOLD, color="red", lw=1.5, ls="--", alpha=0.5, label="Gate")
    ax2.set_title("GR vs Trade P&L", fontsize=12, fontweight="bold")
    ax2.set_xlabel("Gamma Ratio (GR)")
    ax2.set_ylabel("P&L (Rs '000)")
    fig.colorbar(sc, ax=ax2, label="P&L (Rs)")
    ax2.legend()
    ax2.grid(True, alpha=0.3)
    plt.tight_layout()
    s3_utils.save_fig(fig, "charts/05_gr_analysis.png")
    print("  Chart → charts/05_gr_analysis.png")


def chart_rolling_metrics(trades: pd.DataFrame) -> None:
    window = 13  # ~quarterly
    dates  = trades["expiry_dt"]

    fig, axes = plt.subplots(3, 1, figsize=(14, 10), sharex=True)
    fig.patch.set_facecolor(STYLE["bg"])
    for ax in axes:
        ax.set_facecolor(STYLE["bg"])

    roll_wr = trades["win"].rolling(window).mean() * 100
    axes[0].plot(dates, roll_wr, color=STYLE["line"], lw=2)
    axes[0].axhline(50, color="gray", lw=1, ls="--", alpha=0.6)
    axes[0].fill_between(dates, 50, roll_wr, where=roll_wr >= 50,
                         alpha=0.2, color=STYLE["win"])
    axes[0].fill_between(dates, 50, roll_wr, where=roll_wr < 50,
                         alpha=0.2, color=STYLE["loss"])
    axes[0].set_ylabel("Win Rate %", fontsize=10)
    axes[0].set_title(f"Rolling {window}-Trade Metrics", fontsize=12, fontweight="bold")
    axes[0].set_ylim(0, 105)
    axes[0].grid(True, alpha=0.3)

    roll_pnl = trades["pnl_rs"].rolling(window).mean()
    axes[1].plot(dates, roll_pnl / 1000, color=STYLE["line"], lw=2)
    axes[1].axhline(0, color="black", lw=0.8, ls="--")
    axes[1].fill_between(dates, 0, roll_pnl / 1000,
                         where=roll_pnl >= 0, alpha=0.2, color=STYLE["win"])
    axes[1].fill_between(dates, 0, roll_pnl / 1000,
                         where=roll_pnl < 0, alpha=0.2, color=STYLE["loss"])
    axes[1].set_ylabel("Avg P&L (Rs '000)", fontsize=10)
    axes[1].grid(True, alpha=0.3)

    roll_ret    = trades["pnl_rs"] / INITIAL_CAPITAL
    roll_sharpe = (roll_ret.rolling(window).mean() /
                   roll_ret.rolling(window).std() * np.sqrt(52))
    axes[2].plot(dates, roll_sharpe, color="#8e44ad", lw=2)
    axes[2].axhline(0, color="black", lw=0.8, ls="--")
    axes[2].axhline(1, color="green", lw=1, ls=":", alpha=0.7, label="Sharpe=1")
    axes[2].set_ylabel("Rolling Sharpe", fontsize=10)
    axes[2].set_xlabel("Expiry Date", fontsize=11)
    axes[2].legend(fontsize=9)
    axes[2].grid(True, alpha=0.3)
    axes[2].xaxis.set_major_formatter(mdates.DateFormatter("%b'%y"))
    axes[2].xaxis.set_major_locator(mdates.MonthLocator(interval=3))
    plt.setp(axes[2].xaxis.get_majorticklabels(), rotation=30, ha="right")
    plt.tight_layout()
    s3_utils.save_fig(fig, "charts/06_rolling_metrics.png")
    print("  Chart → charts/06_rolling_metrics.png")


def chart_credit_and_cumpts(trades: pd.DataFrame) -> None:
    fig, axes = plt.subplots(1, 2, figsize=(14, 5))
    fig.patch.set_facecolor(STYLE["bg"])
    for ax in axes:
        ax.set_facecolor(STYLE["bg"])

    axes[0].hist(trades["credit_pts"], bins=25, color=STYLE["line"], alpha=0.8)
    axes[0].axvline(trades["credit_pts"].mean(), color="red", lw=2, ls="--",
                    label=f"Mean {trades['credit_pts'].mean():.1f} pts")
    axes[0].set_title("Credit Collected Distribution", fontsize=12, fontweight="bold")
    axes[0].set_xlabel("Credit (pts)")
    axes[0].set_ylabel("Frequency")
    axes[0].legend()
    axes[0].grid(True, alpha=0.3)

    cum_pts = trades["pnl_pts"].cumsum()
    axes[1].plot(trades["expiry_dt"], cum_pts, color=STYLE["line"], lw=2)
    axes[1].fill_between(trades["expiry_dt"], 0, cum_pts, alpha=0.15, color=STYLE["line"])
    axes[1].axhline(0, color="black", lw=0.8, ls="--")
    axes[1].set_title("Cumulative P&L in Points", fontsize=12, fontweight="bold")
    axes[1].set_xlabel("Expiry Date")
    axes[1].set_ylabel("Cumulative P&L (pts)")
    axes[1].xaxis.set_major_formatter(mdates.DateFormatter("%b'%y"))
    axes[1].xaxis.set_major_locator(mdates.MonthLocator(interval=3))
    plt.setp(axes[1].xaxis.get_majorticklabels(), rotation=30, ha="right")
    axes[1].grid(True, alpha=0.3)
    plt.tight_layout()
    s3_utils.save_fig(fig, "charts/07_credit_and_cumpts.png")
    print("  Chart → charts/07_credit_and_cumpts.png")


def chart_dashboard(trades: pd.DataFrame, m: dict) -> None:
    fig = plt.figure(figsize=(18, 11))
    fig.patch.set_facecolor("#1a1a2e")
    gs = GridSpec(3, 3, figure=fig, hspace=0.45, wspace=0.35)

    txt = "#e0e0e0"
    good, bad = "#2ecc71", "#e74c3c"

    kpis = [
        ("CAGR",     f"{m['cagr_pct']:+.1f}%",          good if m["cagr_pct"] > 0 else bad),
        ("Win Rate", f"{m['win_rate_pct']:.1f}%",        good if m["win_rate_pct"] > 50 else bad),
        ("Sharpe",   f"{m['sharpe_weekly']:.2f}",        good if m["sharpe_weekly"] > 1 else bad),
        ("Max DD",   f"{m['max_drawdown_pct']:.1f}%",    bad),
        ("Calmar",   f"{m['calmar_ratio']:.2f}",         good if m["calmar_ratio"] > 1 else bad),
        ("PF",       f"{m['profit_factor']:.2f}",        good if m["profit_factor"] > 1 else bad),
    ]

    for col, (label, val, col_color) in enumerate(kpis[:3]):
        ax = fig.add_subplot(gs[0, col])
        ax.set_facecolor("#16213e")
        ax.text(0.5, 0.65, val, transform=ax.transAxes,
                ha="center", va="center", fontsize=28, fontweight="bold", color=col_color)
        ax.text(0.5, 0.2, label, transform=ax.transAxes,
                ha="center", va="center", fontsize=12, color=txt)
        ax.set_xticks([]); ax.set_yticks([])
        for s in ax.spines.values(): s.set_edgecolor("#2a2a4a")

    ax_eq = fig.add_subplot(gs[1, :2])
    ax_eq.set_facecolor("#16213e")
    ax_eq.plot(trades["expiry_dt"], trades["equity"] / 1e5, color="#3498db", lw=2)
    ax_eq.fill_between(trades["expiry_dt"], INITIAL_CAPITAL / 1e5,
                       trades["equity"] / 1e5,
                       where=trades["equity"] >= INITIAL_CAPITAL, alpha=0.2, color=good)
    ax_eq.axhline(INITIAL_CAPITAL / 1e5, color="gray", lw=0.8, ls="--")
    ax_eq.set_title("Equity Curve (Rs Lakhs)", color=txt, fontsize=11)
    ax_eq.yaxis.set_major_formatter(mticker.FuncFormatter(lambda x, _: f"₹{x:.0f}L"))
    ax_eq.tick_params(colors=txt)
    ax_eq.xaxis.set_major_formatter(mdates.DateFormatter("%b'%y"))
    ax_eq.xaxis.set_major_locator(mdates.MonthLocator(interval=4))
    plt.setp(ax_eq.xaxis.get_majorticklabels(), rotation=25, ha="right", color=txt)
    ax_eq.grid(True, alpha=0.2, color="gray")
    for s in ax_eq.spines.values(): s.set_edgecolor("#2a2a4a")

    monthly = trades.groupby("month")["pnl_rs"].sum()
    ax_mn = fig.add_subplot(gs[1, 2])
    ax_mn.set_facecolor("#16213e")
    ax_mn.barh([str(p) for p in monthly.index], monthly.values / 1000,
               color=[good if v >= 0 else bad for v in monthly.values], alpha=0.8)
    ax_mn.axvline(0, color="white", lw=0.5)
    ax_mn.set_title("Monthly P&L (Rs K)", color=txt, fontsize=10)
    ax_mn.tick_params(colors=txt, labelsize=7)
    ax_mn.grid(True, axis="x", alpha=0.2, color="gray")
    for s in ax_mn.spines.values(): s.set_edgecolor("#2a2a4a")

    wins_rs = trades[trades["win"]]["pnl_rs"]
    loss_rs = trades[~trades["win"]]["pnl_rs"]
    ax_dist = fig.add_subplot(gs[2, 0])
    ax_dist.set_facecolor("#16213e")
    ax_dist.hist(wins_rs / 1000, bins=20, color=good, alpha=0.7, label="Win")
    ax_dist.hist(loss_rs / 1000, bins=10, color=bad,  alpha=0.7, label="Loss")
    ax_dist.set_title("P&L Distribution", color=txt, fontsize=10)
    ax_dist.tick_params(colors=txt)
    ax_dist.legend(fontsize=8, labelcolor=txt, framealpha=0.3)
    ax_dist.grid(True, alpha=0.2, color="gray")
    for s in ax_dist.spines.values(): s.set_edgecolor("#2a2a4a")

    ax_dd = fig.add_subplot(gs[2, 1])
    ax_dd.set_facecolor("#16213e")
    ax_dd.fill_between(trades["expiry_dt"], trades["drawdown_pct"], 0,
                       color=bad, alpha=0.6)
    ax_dd.set_title("Drawdown %", color=txt, fontsize=10)
    ax_dd.tick_params(colors=txt)
    ax_dd.xaxis.set_major_formatter(mdates.DateFormatter("%b'%y"))
    ax_dd.xaxis.set_major_locator(mdates.MonthLocator(interval=6))
    plt.setp(ax_dd.xaxis.get_majorticklabels(), rotation=25, ha="right", color=txt)
    ax_dd.grid(True, alpha=0.2, color="gray")
    for s in ax_dd.spines.values(): s.set_edgecolor("#2a2a4a")

    ax_txt = fig.add_subplot(gs[2, 2])
    ax_txt.set_facecolor("#16213e")
    ax_txt.axis("off")
    info = (
        f"Period       : {m['backtest_years']:.1f} yrs\n"
        f"Capital      : ₹{m['initial_capital_rs']/1e7:.0f} Cr\n"
        f"Final Equity : ₹{m['final_equity_rs']/1e5:.1f} L\n"
        f"Total P&L    : ₹{m['total_pnl_rs']/1e5:+.1f} L\n"
        f"Expiries     : {m['expiries_evaluated']}\n"
        f"Trades       : {m['trades_executed']}\n"
        f"Skipped      : {m['skipped']}\n"
        f"Expectancy   : ₹{m['expectancy_rs']:+,.0f}\n"
        f"Best trade   : ₹{m['best_trade_rs']:+,.0f}\n"
        f"Worst trade  : ₹{m['worst_trade_rs']:+,.0f}\n"
        f"Avg Credit   : {m['avg_credit_pts']:.1f} pts\n"
        f"Avg Cost     : {m['avg_cost_pts']:.2f} pts"
    )
    ax_txt.text(0.05, 0.95, info, transform=ax_txt.transAxes,
                va="top", fontsize=9.5, color=txt, fontfamily="monospace", linespacing=1.7)
    for s in ax_txt.spines.values(): s.set_edgecolor("#2a2a4a")

    fig.suptitle("STRATEGY A — QUIET-DAY HARVEST  |  NIFTY 0-DTE Iron Condor",
                 fontsize=15, fontweight="bold", color=txt, y=0.98)

    s3_utils.save_fig(fig, "charts/00_dashboard.png")
    print("  Chart → charts/00_dashboard.png")


# ─────────────────────────────────────────────────────────────────────────────
# Main
# ─────────────────────────────────────────────────────────────────────────────

def main() -> None:
    print("\nLoading trade data from S3...")
    raw, trades = load_and_prepare()
    print(f"  {len(trades)} trades from {len(raw)} expiries\n")

    m = compute_metrics(raw, trades)
    print_metrics(m)

    print("\nSaving CSVs to S3...")
    save_trade_log(trades)
    save_metrics(m)

    print("\nGenerating charts → S3...")
    chart_equity_curve(trades, m)
    chart_monthly_pnl(trades)
    chart_yearly_pnl(trades)
    chart_pnl_distribution(trades)
    chart_gr_analysis(raw, trades)
    chart_rolling_metrics(trades)
    chart_credit_and_cumpts(trades)
    chart_dashboard(trades, m)

    base = f"s3://your-s3-bucket/{config.S3_PATH_PREFIX}"
    print(f"\nAll outputs saved to {base}/")


if __name__ == "__main__":
    main()
