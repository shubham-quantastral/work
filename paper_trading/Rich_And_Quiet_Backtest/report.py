"""
PDF report generator for Rich & Quiet Strategy B.

Pages:
  1. Summary metrics table
  2. Cumulative P&L (equity curve)
  3. Monthly P&L heatmap
  4. P&L distribution + exit reason pie
  5. Signal quality (VRP, IV rank, bias distribution)
  6. Drawdown chart
  7. Rolling win rate
"""

import io
import warnings

import numpy as np
import pandas as pd
import config
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.ticker as mticker
from matplotlib.backends.backend_pdf import PdfPages

warnings.filterwarnings("ignore")

MONTH_LABELS = ["Jan","Feb","Mar","Apr","May","Jun",
                "Jul","Aug","Sep","Oct","Nov","Dec"]


# ── Public entry point ────────────────────────────────────────────────────────

def build_report(trade_log: pd.DataFrame, signals_df: pd.DataFrame) -> bytes:
    """Render all pages to PDF, return as bytes."""
    buf = io.BytesIO()
    with PdfPages(buf) as pdf:
        closed = _closed(trade_log)
        equity = _equity(closed)

        _page_summary(pdf, closed, signals_df, equity)
        _page_equity(pdf, equity)
        _page_monthly_heatmap(pdf, closed)
        _page_pnl_distribution(pdf, closed)
        _page_signal_stats(pdf, signals_df)
        _page_drawdown(pdf, equity)
        _page_rolling_winrate(pdf, closed)

    buf.seek(0)
    return buf.read()


# ── Data helpers ──────────────────────────────────────────────────────────────

def _closed(trade_log: pd.DataFrame) -> pd.DataFrame:
    if trade_log.empty:
        return pd.DataFrame()
    df = trade_log[trade_log["pnl_rs"].notna()].copy()
    df["exit_date"] = pd.to_datetime(df["exit_date"])
    return df.sort_values("exit_date")


def _equity(closed: pd.DataFrame) -> pd.Series:
    if closed.empty:
        return pd.Series(dtype=float)
    eq = config.INITIAL_CAPITAL + closed["pnl_rs"].cumsum()
    eq.index = closed["exit_date"].values
    return eq


def _max_dd(equity: pd.Series) -> float:
    if equity.empty:
        return 0.0
    return float((equity - equity.cummax()).min())


def _sharpe(closed: pd.DataFrame) -> float:
    if closed.empty or closed["pnl_rs"].std() == 0:
        return np.nan
    return float(closed["pnl_rs"].mean() / closed["pnl_rs"].std() * np.sqrt(52))


# ── Page 1: Summary table ─────────────────────────────────────────────────────

def _page_summary(pdf, closed, signals_df, equity):
    n      = len(closed)
    wins   = int((closed["pnl_rs"] > 0).sum()) if n else 0
    losses = n - wins
    wr     = wins / n * 100 if n else 0
    total  = closed["pnl_rs"].sum() if n else 0
    avg_w  = closed.loc[closed["pnl_rs"] > 0, "pnl_rs"].mean() if wins else 0
    avg_l  = closed.loc[closed["pnl_rs"] <= 0, "pnl_rs"].mean() if losses else 0
    pf     = abs(avg_w * wins / (avg_l * losses)) if losses and avg_l != 0 else np.inf
    exp_   = closed["pnl_rs"].mean() if n else 0
    mdd    = _max_dd(equity)
    sharpe = _sharpe(closed)

    sigs   = len(signals_df)
    q1_r   = signals_df["q1_pass"].mean() * 100 if sigs else 0
    q2_r   = signals_df["q2_pass"].mean() * 100 if sigs else 0
    trade_r = signals_df["trade_signal"].mean() * 100 if sigs else 0

    final_capital = config.INITIAL_CAPITAL + total
    rows = [
        ["Initial capital",        f"₹{config.INITIAL_CAPITAL:,.0f}"],
        ["Final capital",          f"₹{final_capital:,.0f}"],
        ["Lots per trade",         str(config.LOTS)],
        ["Lot size",               str(config.LOT_SIZE)],
        ["Total trades",           str(n)],
        ["Win / Loss",             f"{wins} / {losses}"],
        ["Win rate",               f"{wr:.1f}%"],
        ["Total P&L",              f"₹{total:,.0f}"],
        ["Return on capital",      f"{total / config.INITIAL_CAPITAL * 100:.2f}%"],
        ["Expectancy / trade",     f"₹{exp_:,.0f}"],
        ["Avg win",                f"₹{avg_w:,.0f}"],
        ["Avg loss",               f"₹{avg_l:,.0f}"],
        ["Profit factor",          f"{pf:.2f}" if np.isfinite(pf) else "∞"],
        ["Weekly Sharpe (approx)", f"{sharpe:.2f}" if not np.isnan(sharpe) else "—"],
        ["Max drawdown",           f"₹{mdd:,.0f}"],
        ["Signal days",            str(sigs)],
        ["Q1 pass rate",           f"{q1_r:.1f}%"],
        ["Q2 pass rate",           f"{q2_r:.1f}%"],
        ["Trade rate (both gates)",f"{trade_r:.1f}%"],
    ]

    fig, ax = plt.subplots(figsize=(10, 8))
    ax.axis("off")
    tbl = ax.table(cellText=rows, colLabels=["Metric", "Value"],
                   loc="center", cellLoc="center")
    tbl.auto_set_font_size(False)
    tbl.set_fontsize(11)
    tbl.scale(1.4, 2.0)
    for (r, c), cell in tbl.get_celld().items():
        if r == 0:
            cell.set_facecolor("#2c3e50")
            cell.set_text_props(color="white", fontweight="bold")
        elif r % 2 == 0:
            cell.set_facecolor("#ecf0f1")
    ax.set_title("Rich & Quiet Strategy B — Performance Summary",
                 fontsize=14, fontweight="bold", pad=20)
    pdf.savefig(fig, bbox_inches="tight")
    plt.close(fig)


# ── Page 2: Equity curve ──────────────────────────────────────────────────────

def _page_equity(pdf, equity):
    if equity.empty:
        return
    fig, ax = plt.subplots(figsize=(13, 5))
    ax.plot(equity.index, equity.values, linewidth=1.5, color="#2980b9")
    ax.fill_between(equity.index, equity.values, alpha=0.12, color="#2980b9")
    ax.axhline(0, color="black", linewidth=0.6)
    ax.yaxis.set_major_formatter(mticker.FuncFormatter(lambda x, _: f"₹{x:,.0f}"))
    ax.set_title("Cumulative P&L — Equity Curve", fontweight="bold")
    ax.set_xlabel("Date")
    ax.grid(alpha=0.3)
    pdf.savefig(fig, bbox_inches="tight")
    plt.close(fig)


# ── Page 3: Monthly heatmap ───────────────────────────────────────────────────

def _page_monthly_heatmap(pdf, closed):
    if closed.empty:
        return
    closed = closed.copy()
    closed["year"]  = closed["exit_date"].dt.year
    closed["month"] = closed["exit_date"].dt.month
    pivot = closed.pivot_table(values="pnl_rs", index="year",
                               columns="month", aggfunc="sum")
    pivot.columns = [MONTH_LABELS[m - 1] for m in pivot.columns]

    nrows = len(pivot)
    fig, ax = plt.subplots(figsize=(14, max(2.5, nrows * 1.4)))
    im = ax.imshow(pivot.values, cmap="RdYlGn", aspect="auto",
                   vmin=-abs(pivot.values[~np.isnan(pivot.values)]).max(),
                   vmax= abs(pivot.values[~np.isnan(pivot.values)]).max())
    ax.set_xticks(range(len(pivot.columns)))
    ax.set_xticklabels(pivot.columns)
    ax.set_yticks(range(nrows))
    ax.set_yticklabels(pivot.index)
    for i in range(nrows):
        for j in range(len(pivot.columns)):
            val = pivot.values[i, j]
            if not np.isnan(val):
                ax.text(j, i, f"₹{val:,.0f}", ha="center", va="center",
                        fontsize=7.5, color="black")
    plt.colorbar(im, ax=ax, label="P&L (Rs)")
    ax.set_title("Monthly P&L Heatmap", fontweight="bold")
    pdf.savefig(fig, bbox_inches="tight")
    plt.close(fig)


# ── Page 4: P&L distribution + exit reasons ───────────────────────────────────

def _page_pnl_distribution(pdf, closed):
    if closed.empty:
        return
    fig, axes = plt.subplots(1, 2, figsize=(14, 5))

    axes[0].hist(closed["pnl_rs"], bins=30, color="#3498db",
                 edgecolor="white", alpha=0.85)
    axes[0].axvline(0, color="red", linewidth=1.2, linestyle="--", label="Break-even")
    axes[0].xaxis.set_major_formatter(mticker.FuncFormatter(lambda x, _: f"₹{x:,.0f}"))
    axes[0].set_title("P&L Distribution per Trade", fontweight="bold")
    axes[0].set_xlabel("P&L (Rs)")
    axes[0].set_ylabel("Frequency")
    axes[0].legend()

    exit_counts = closed["exit_reason"].value_counts()
    colors = ["#27ae60", "#e74c3c", "#f39c12", "#8e44ad", "#95a5a6"]
    axes[1].pie(exit_counts.values, labels=exit_counts.index,
                autopct="%1.1f%%", startangle=90,
                colors=colors[:len(exit_counts)])
    axes[1].set_title("Exit Reason Breakdown", fontweight="bold")

    pdf.savefig(fig, bbox_inches="tight")
    plt.close(fig)


# ── Page 5: Signal quality ────────────────────────────────────────────────────

def _page_signal_stats(pdf, signals_df):
    if signals_df.empty:
        return
    fig, axes = plt.subplots(1, 3, figsize=(15, 5))

    vrp = signals_df["vrp_pct"].dropna()
    axes[0].hist(vrp, bins=30, color="#e67e22", edgecolor="white", alpha=0.85)
    axes[0].axvline(0, color="red", linewidth=1.2, linestyle="--", label="VRP=0")
    axes[0].set_title("VRP Distribution (%)", fontweight="bold")
    axes[0].set_xlabel("VRP (%)")
    axes[0].legend()

    rank = signals_df["iv_rank"].dropna()
    axes[1].hist(rank, bins=20, color="#27ae60", edgecolor="white", alpha=0.85)
    axes[1].axvline(50, color="red", linewidth=1.2, linestyle="--", label="Threshold=50")
    axes[1].set_title("IV Rank Distribution", fontweight="bold")
    axes[1].set_xlabel("IV Rank (percentile)")
    axes[1].legend()

    bias_counts = signals_df["bias"].dropna().value_counts()
    bar_colors  = {"bullish": "#27ae60", "bearish": "#e74c3c", "neutral": "#95a5a6"}
    axes[2].bar(bias_counts.index,
                bias_counts.values,
                color=[bar_colors.get(b, "#aaa") for b in bias_counts.index])
    axes[2].set_title("CPR Directional Bias", fontweight="bold")
    axes[2].set_ylabel("Count")

    fig.suptitle("Signal Quality — Q1, Q2, Q3", fontweight="bold", fontsize=13)
    pdf.savefig(fig, bbox_inches="tight")
    plt.close(fig)


# ── Page 6: Drawdown ──────────────────────────────────────────────────────────

def _page_drawdown(pdf, equity):
    if equity.empty:
        return
    dd = equity - equity.cummax()
    fig, ax = plt.subplots(figsize=(13, 4))
    ax.fill_between(dd.index, dd.values, 0, alpha=0.65, color="#c0392b")
    ax.set_title("Drawdown from Peak (Rs)", fontweight="bold")
    ax.set_xlabel("Date")
    ax.yaxis.set_major_formatter(mticker.FuncFormatter(lambda x, _: f"₹{x:,.0f}"))
    ax.grid(alpha=0.3)
    pdf.savefig(fig, bbox_inches="tight")
    plt.close(fig)


# ── Page 7: Rolling win rate ──────────────────────────────────────────────────

def _page_rolling_winrate(pdf, closed):
    if len(closed) < 10:
        return
    window = min(20, len(closed) // 3)
    roll_wr = (closed["pnl_rs"] > 0).rolling(window).mean() * 100
    roll_wr.index = closed["exit_date"].values

    fig, ax = plt.subplots(figsize=(13, 4))
    ax.plot(roll_wr.index, roll_wr.values, linewidth=1.5, color="#8e44ad")
    ax.axhline(50, color="gray", linewidth=0.8, linestyle="--", label="50%")
    overall_wr = (closed["pnl_rs"] > 0).mean() * 100
    ax.axhline(overall_wr, color="green", linewidth=0.8, linestyle="--",
               label=f"Overall {overall_wr:.1f}%")
    ax.set_ylim(0, 100)
    ax.set_title(f"Rolling {window}-Trade Win Rate (%)", fontweight="bold")
    ax.set_xlabel("Date")
    ax.set_ylabel("Win rate (%)")
    ax.legend()
    ax.grid(alpha=0.3)
    pdf.savefig(fig, bbox_inches="tight")
    plt.close(fig)
