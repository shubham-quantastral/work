"""
Generate a multi-page PDF backtest report (similar to backtest_report.pdf style).
Reads strategy_a_trades.csv from S3, writes report directly to S3.
"""

import io
from pathlib import Path

import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.ticker as mticker
import matplotlib.dates as mdates
import matplotlib.colors as mcolors
from matplotlib.backends.backend_pdf import PdfPages
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / ".env")

import config
import s3_utils

INITIAL_CAPITAL = config.INITIAL_CAPITAL
S3_REPORT_FILE  = "strategy_a_report.pdf"

# ── Colour palette ─────────────────────────────────────────────────────────────
C_BLUE  = "#2196F3"
C_GREEN = "#4CAF50"
C_RED   = "#F44336"
C_DARK  = "#263238"
C_LIGHT = "#ECEFF1"
C_GRID  = "#CFD8DC"


# ── Data prep ──────────────────────────────────────────────────────────────────

def load_data() -> tuple[pd.DataFrame, pd.DataFrame]:
    raw = s3_utils.read_csv("strategy_a_trades.csv", parse_dates=["expiry"])
    raw["expiry"] = pd.to_datetime(raw["expiry"]).dt.date

    t = raw[raw["traded"]].copy()
    t["expiry_dt"]    = pd.to_datetime(t["expiry"])
    t["month"]        = t["expiry_dt"].dt.to_period("M")
    t["year"]         = t["expiry_dt"].dt.year
    t["win"]          = t["pnl_pts"] > 0
    t["cum_pnl_rs"]   = t["pnl_rs"].cumsum()
    t["equity"]       = INITIAL_CAPITAL + t["cum_pnl_rs"]
    t["peak"]         = t["equity"].cummax()
    t["drawdown_rs"]  = t["equity"] - t["peak"]
    t["drawdown_pct"] = t["drawdown_rs"] / t["peak"] * 100
    t = t.reset_index(drop=True)
    return raw, t


def compute_metrics(raw: pd.DataFrame, t: pd.DataFrame) -> dict:
    wins = t[t["win"]]
    loss = t[~t["win"]]

    days  = (pd.to_datetime(t["expiry"].max()) - pd.to_datetime(t["expiry"].min())).days
    years = max(days / 365.25, 0.01)
    final = INITIAL_CAPITAL + t["pnl_rs"].sum()
    cagr  = (final / INITIAL_CAPITAL) ** (1 / years) - 1

    wr    = t["pnl_rs"] / INITIAL_CAPITAL
    sharpe = wr.mean() / wr.std() * np.sqrt(52) if wr.std() > 0 else 0

    max_dd_pct = t["drawdown_pct"].min()
    max_dd_rs  = t["drawdown_rs"].min()
    calmar = (cagr * 100) / abs(max_dd_pct) if max_dd_pct != 0 else 0
    pf = (wins["pnl_rs"].sum() / abs(loss["pnl_rs"].sum())
          if not loss.empty and loss["pnl_rs"].sum() != 0 else float("inf"))

    monthly       = t.groupby("month")["pnl_rs"].sum()
    pos_months    = (monthly > 0).sum()
    total_months  = len(monthly)

    return {
        "Initial Capital":    f"₹{INITIAL_CAPITAL:,.0f}",
        "Final Equity":       f"₹{final:,.0f}",
        "Total Return":       f"{(final/INITIAL_CAPITAL - 1)*100:.2f}%",
        "CAGR":               f"{cagr*100:.2f}%",
        "Sharpe Ratio":       f"{sharpe:.2f}",
        "Calmar Ratio":       f"{calmar:.2f}",
        "Max Drawdown (%)":   f"{max_dd_pct:.2f}%",
        "Max Drawdown (₹)":   f"₹{abs(max_dd_rs):,.0f}",
        "Total Trades":       f"{len(t)}",
        "Win Rate":           f"{len(wins)/len(t)*100:.1f}%",
        "Profit Factor":      f"{pf:.2f}",
        "Total PnL":          f"₹{t['pnl_rs'].sum():,.0f}",
        "Avg PnL/Trade":      f"₹{t['pnl_rs'].mean():,.0f}",
        "Avg Win":            f"₹{wins['pnl_rs'].mean():,.0f}",
        "Avg Loss":           f"₹{loss['pnl_rs'].mean():,.0f}",
        "Max Win":            f"₹{t['pnl_rs'].max():,.0f}",
        "Max Loss":           f"₹{t['pnl_rs'].min():,.0f}",
        "Winners / Losers":   f"{len(wins)} / {len(loss)}",
        "Positive Months":    f"{pos_months}/{total_months}",
        "Skipped (GR gate)":  f"{len(raw) - len(t)}",
        "Expiries Evaluated": f"{len(raw)}",
        "Avg Credit":         f"{t['credit_pts'].mean():.1f} pts",
        "Avg Cost":           f"{t['cost_pts'].mean():.2f} pts",
    }


# ── Page 1 — Summary table ─────────────────────────────────────────────────────

def page_summary(pdf: PdfPages, metrics: dict) -> None:
    fig = plt.figure(figsize=(11.7, 8.3))
    fig.patch.set_facecolor("white")

    # Single full-page axes — everything drawn manually as patches + text
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")

    # ── dark header banner ───────────────────────────────────────────────────
    banner_h = 0.13
    ax.add_patch(plt.Rectangle((0, 1 - banner_h), 1, banner_h,
                               facecolor=C_DARK, edgecolor="none", zorder=2))
    ax.text(0.5, 1 - banner_h * 0.38, "Strategy A — Quiet-Day Harvest",
            ha="center", va="center", fontsize=21, fontweight="bold",
            color="white", zorder=3)
    ax.text(0.5, 1 - banner_h * 0.78, "NIFTY 0-DTE Iron Condor  ·  Backtest Summary",
            ha="center", va="center", fontsize=11.5, color="#90CAF9", zorder=3)

    # ── table geometry ───────────────────────────────────────────────────────
    rows    = list(metrics.items())
    n       = len(rows)
    t_top   = 1 - banner_h - 0.02   # table starts just below banner
    t_bot   = 0.02
    t_h     = t_top - t_bot
    row_h   = t_h / (n + 1)         # +1 for column-header row

    col_x   = [0.04, 0.55]          # left edge of each column
    col_w   = [0.51, 0.41]          # width of each column

    # value colouring
    green_keys = {"CAGR", "Total Return", "Total PnL", "Final Equity",
                  "Profit Factor", "Sharpe Ratio", "Calmar Ratio",
                  "Win Rate", "Avg Win", "Max Win"}
    red_keys   = {"Max Drawdown (%)", "Max Drawdown (Rs)", "Avg Loss", "Max Loss"}
    bold_keys  = green_keys | red_keys | {"Initial Capital", "Total Trades",
                                           "Winners / Losers", "Positive Months"}

    def cell(x, y_top, w, h, bg, edge="#D8DEE4"):
        ax.add_patch(plt.Rectangle((x, y_top - h), w, h,
                                   facecolor=bg, edgecolor=edge,
                                   linewidth=0.4, zorder=1))

    def label_text(x, y_top, h, txt, bold=False, color=C_DARK, align="left"):
        xpos = x + 0.015 if align == "left" else x + col_w[1] - 0.015
        ax.text(xpos, y_top - h / 2, txt,
                va="center", ha=align, fontsize=10,
                fontweight="bold" if bold else "normal",
                color=color, zorder=4)

    # ── column header row ────────────────────────────────────────────────────
    y = t_top
    for x, w, lbl in zip(col_x, col_w, ["Metric", "Value"]):
        cell(x, y, w, row_h, bg="#37474F", edge="#37474F")
        ax.text(x + 0.015, y - row_h / 2, lbl,
                va="center", ha="left", fontsize=11,
                fontweight="bold", color="white", zorder=4)
    # thin accent line under header
    ax.add_patch(plt.Rectangle((col_x[0], y - row_h - 0.002),
                               col_x[-1] + col_w[-1] - col_x[0], 0.003,
                               facecolor=C_BLUE, edgecolor="none", zorder=5))
    y -= row_h

    # ── data rows ────────────────────────────────────────────────────────────
    for i, (key, val) in enumerate(rows):
        bg        = "white" if i % 2 == 0 else "#F4F6F8"
        val_color = (C_GREEN if key in green_keys
                     else C_RED if key in red_keys
                     else C_DARK)
        val_bold  = key in bold_keys

        # metric col
        cell(col_x[0], y, col_w[0], row_h, bg)
        label_text(col_x[0], y, row_h, key, color="#37474F")

        # value col
        cell(col_x[1], y, col_w[1], row_h, bg)
        label_text(col_x[1], y, row_h, val,
                   bold=val_bold, color=val_color, align="right")

        y -= row_h

    # outer border around whole table
    table_w = col_x[-1] + col_w[-1] - col_x[0]
    ax.add_patch(plt.Rectangle((col_x[0], y),
                               table_w, t_top - y,
                               facecolor="none", edgecolor="#B0BEC5",
                               linewidth=1.0, zorder=6))

    pdf.savefig(fig, dpi=150)
    plt.close(fig)


# ── Page 2 — Equity curve + drawdown ──────────────────────────────────────────

def page_equity(pdf: PdfPages, t: pd.DataFrame, metrics: dict) -> None:
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(14, 9), sharex=True,
                                   gridspec_kw={"height_ratios": [3, 1]})
    fig.patch.set_facecolor("white")

    dates = t["expiry_dt"]

    # Equity
    ax1.plot(dates, t["equity"], color=C_BLUE, lw=1.5, zorder=3)
    ax1.fill_between(dates, INITIAL_CAPITAL, t["equity"],
                     where=t["equity"] >= INITIAL_CAPITAL,
                     alpha=0.15, color=C_BLUE)
    ax1.axhline(INITIAL_CAPITAL, color="gray", lw=1, ls="--", label="Initial Capital")
    ax1.yaxis.set_major_formatter(mticker.FuncFormatter(
        lambda x, _: f"₹{x/1e7:.2f}Cr" if x >= 1e7 else f"₹{x/1e5:.1f}L"))
    ax1.set_title("Equity Curve", fontsize=14, fontweight="bold", pad=10)
    ax1.set_ylabel("Equity (₹)", fontsize=11)
    ax1.legend(fontsize=9)
    ax1.grid(True, color=C_GRID, lw=0.5)
    ax1.set_facecolor("white")

    # Drawdown
    ax2.fill_between(dates, t["drawdown_pct"], 0, color=C_RED, alpha=0.55)
    ax2.plot(dates, t["drawdown_pct"], color=C_RED, lw=0.8)
    ax2.set_ylabel("Drawdown %", fontsize=10)
    ax2.set_title("Drawdown (%)", fontsize=11, fontweight="bold")
    ax2.grid(True, color=C_GRID, lw=0.5)
    ax2.set_facecolor("white")
    ax2.xaxis.set_major_formatter(mdates.DateFormatter("%Y-%m"))
    ax2.xaxis.set_major_locator(mdates.MonthLocator(interval=4))
    plt.setp(ax2.xaxis.get_majorticklabels(), rotation=0, ha="center")

    plt.tight_layout()
    pdf.savefig(fig, bbox_inches="tight")
    plt.close(fig)


# ── Page 3 — Monthly returns heatmap ──────────────────────────────────────────

def page_heatmap(pdf: PdfPages, t: pd.DataFrame) -> None:
    monthly_ret = (
        t.groupby("month")["pnl_rs"].sum() / INITIAL_CAPITAL * 100
    ).reset_index()
    monthly_ret["year"]  = monthly_ret["month"].dt.year
    monthly_ret["month_num"] = monthly_ret["month"].dt.month

    pivot = monthly_ret.pivot(index="year", columns="month_num", values="pnl_rs")
    month_names = ["Jan","Feb","Mar","Apr","May","Jun",
                   "Jul","Aug","Sep","Oct","Nov","Dec"]

    fig, ax = plt.subplots(figsize=(14, max(4, len(pivot) * 1.2)))
    fig.patch.set_facecolor("white")

    vmax = max(abs(monthly_ret["pnl_rs"].max()), abs(monthly_ret["pnl_rs"].min()))
    cmap = mcolors.LinearSegmentedColormap.from_list(
        "rg", [C_RED, "#FFFFF0", C_GREEN])

    im = ax.imshow(pivot.values, cmap=cmap, vmin=-vmax, vmax=vmax, aspect="auto")

    ax.set_xticks(range(12))
    ax.set_xticklabels(month_names, fontsize=11)
    ax.set_yticks(range(len(pivot)))
    ax.set_yticklabels(pivot.index.astype(str), fontsize=11)

    for r, year in enumerate(pivot.index):
        for c, month in enumerate(range(1, 13)):
            val = pivot.loc[year, month] if month in pivot.columns else np.nan
            if not np.isnan(val):
                ax.text(c, r, f"{val:.1f}%", ha="center", va="center",
                        fontsize=10, fontweight="bold",
                        color="white" if abs(val) > vmax * 0.6 else C_DARK)

    fig.colorbar(im, ax=ax, label="Return %", shrink=0.8)
    ax.set_title("Monthly Returns Heatmap (%)", fontsize=14, fontweight="bold", pad=12)
    plt.tight_layout()
    pdf.savefig(fig, bbox_inches="tight")
    plt.close(fig)


# ── Page 4 — PnL distribution + rolling win rate ──────────────────────────────

def page_distribution(pdf: PdfPages, t: pd.DataFrame) -> None:
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(14, 6))
    fig.patch.set_facecolor("white")
    for ax in (ax1, ax2):
        ax.set_facecolor("white")
        ax.grid(True, color=C_GRID, lw=0.5)

    # PnL distribution
    ax1.hist(t["pnl_rs"], bins=60, color=C_BLUE, alpha=0.75, edgecolor="white")
    ax1.axvline(t["pnl_rs"].mean(), color=C_GREEN, lw=2, ls="--",
                label=f"Mean: ₹{t['pnl_rs'].mean():,.0f}")
    ax1.axvline(0, color=C_RED, lw=1, ls=":")
    ax1.set_title("PnL Distribution (All Trades)", fontsize=13, fontweight="bold")
    ax1.set_xlabel("PnL (₹)", fontsize=11)
    ax1.set_ylabel("Count", fontsize=11)
    ax1.xaxis.set_major_formatter(mticker.FuncFormatter(
        lambda x, _: f"₹{x/1e5:.1f}L" if abs(x) >= 1e5 else f"₹{x:,.0f}"))
    ax1.legend(fontsize=10)

    # Rolling win rate (20-trade)
    window = 20
    roll_wr = t["win"].rolling(window).mean() * 100
    ax2.plot(t["expiry_dt"], roll_wr, color="orange", lw=1.5)
    ax2.fill_between(t["expiry_dt"], 50, roll_wr,
                     where=roll_wr >= 50, alpha=0.25, color=C_GREEN)
    ax2.fill_between(t["expiry_dt"], 50, roll_wr,
                     where=roll_wr < 50,  alpha=0.25, color=C_RED)
    ax2.axhline(50, color="gray", lw=1, ls="--", alpha=0.7)
    ax2.set_ylim(0, 105)
    ax2.set_title(f"Rolling Win Rate ({window}-trade)", fontsize=13, fontweight="bold")
    ax2.set_xlabel("Date", fontsize=11)
    ax2.set_ylabel("Win Rate %", fontsize=11)
    ax2.xaxis.set_major_formatter(mdates.DateFormatter("%Y-%m"))
    ax2.xaxis.set_major_locator(mdates.MonthLocator(interval=6))
    plt.setp(ax2.xaxis.get_majorticklabels(), rotation=30, ha="right")

    plt.tight_layout()
    pdf.savefig(fig, bbox_inches="tight")
    plt.close(fig)


# ── Page 5 — Cumulative PnL + best/worst expiries ─────────────────────────────

def page_cumulative(pdf: PdfPages, t: pd.DataFrame) -> None:
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(14, 6))
    fig.patch.set_facecolor("white")
    for ax in (ax1, ax2):
        ax.set_facecolor("white")
        ax.grid(True, color=C_GRID, lw=0.5)

    # Cumulative PnL
    ax1.plot(range(len(t)), t["cum_pnl_rs"], color=C_BLUE, lw=1.5)
    ax1.fill_between(range(len(t)), 0, t["cum_pnl_rs"],
                     where=t["cum_pnl_rs"] >= 0, alpha=0.15, color=C_BLUE)
    ax1.axhline(0, color="gray", lw=1, ls="--")
    ax1.yaxis.set_major_formatter(mticker.FuncFormatter(
        lambda x, _: f"₹{x/1e5:.0f}L"))
    ax1.set_title("Cumulative PnL", fontsize=13, fontweight="bold")
    ax1.set_xlabel("Trade #", fontsize=11)
    ax1.set_ylabel("Cumulative PnL (₹)", fontsize=11)

    # Best / worst expiries
    top_n = 10
    top  = t.nlargest(top_n // 2, "pnl_rs")[["expiry", "pnl_rs"]].copy()
    bot  = t.nsmallest(top_n // 2, "pnl_rs")[["expiry", "pnl_rs"]].copy()
    combined = pd.concat([top, bot]).sort_values("pnl_rs")
    combined["label"]  = combined["expiry"].astype(str)
    combined["color"]  = combined["pnl_rs"].apply(lambda x: C_GREEN if x >= 0 else C_RED)

    ax2.barh(combined["label"], combined["pnl_rs"] / 1e5,
             color=combined["color"], alpha=0.85, edgecolor="white")
    for _, row in combined.iterrows():
        x = row["pnl_rs"] / 1e5
        ax2.text(x + (0.02 if x >= 0 else -0.02),
                 row["label"],
                 f"₹{row['pnl_rs']/1e5:.2f}L",
                 va="center", ha="left" if x >= 0 else "right", fontsize=8)
    ax2.axvline(0, color="black", lw=0.8)
    ax2.set_title("Best & Worst Expiry Days", fontsize=13, fontweight="bold")
    ax2.set_xlabel("PnL (₹ Lakhs)", fontsize=11)

    plt.tight_layout()
    pdf.savefig(fig, bbox_inches="tight")
    plt.close(fig)


# ── Page 6 — Yearly P&L bar + GR analysis ─────────────────────────────────────

def page_yearly_and_gr(pdf: PdfPages, raw: pd.DataFrame, t: pd.DataFrame) -> None:
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(14, 6))
    fig.patch.set_facecolor("white")
    for ax in (ax1, ax2):
        ax.set_facecolor("white")
        ax.grid(True, color=C_GRID, lw=0.5)

    # Yearly P&L
    yearly = t.groupby("year").agg(pnl=("pnl_rs", "sum"),
                                    trades=("pnl_rs", "count"),
                                    wins=("win", "sum")).reset_index()
    yearly["wr"] = yearly["wins"] / yearly["trades"] * 100
    colors = [C_GREEN if v >= 0 else C_RED for v in yearly["pnl"]]
    bars = ax1.bar(yearly["year"].astype(str), yearly["pnl"] / 1e5,
                   color=colors, alpha=0.85, edgecolor="white", width=0.5)
    for bar, (_, row) in zip(bars, yearly.iterrows()):
        h = bar.get_height()
        ax1.text(bar.get_x() + bar.get_width() / 2,
                 h + (0.1 if h >= 0 else -0.1),
                 f"₹{row['pnl']/1e5:.1f}L\n{row['wr']:.0f}%wr",
                 ha="center", va="bottom" if h >= 0 else "top",
                 fontsize=9, fontweight="bold")
    ax1.axhline(0, color="black", lw=0.8)
    ax1.set_title("Yearly P&L (₹ Lakhs)", fontsize=13, fontweight="bold")
    ax1.set_ylabel("P&L (₹ Lakhs)", fontsize=11)

    # GR distribution
    traded_gr  = t["gr"]
    skipped_gr = raw[~raw["traded"]]["gr"].dropna()
    skipped_gr = skipped_gr[skipped_gr < 5]
    ax2.hist(traded_gr,  bins=20, color=C_GREEN, alpha=0.7, label=f"Traded (gr≤{config.GR_THRESHOLD})")
    ax2.hist(skipped_gr, bins=20, color="#90A4AE", alpha=0.6, label="Skipped")
    ax2.axvline(config.GR_THRESHOLD, color=C_RED, lw=2, ls="--",
                label=f"Gate = {config.GR_THRESHOLD}")
    ax2.set_title("Gamma Ratio (GR) Distribution", fontsize=13, fontweight="bold")
    ax2.set_xlabel("GR = Opening Range / ATM Straddle", fontsize=11)
    ax2.set_ylabel("Frequency", fontsize=11)
    ax2.legend(fontsize=9)

    plt.tight_layout()
    pdf.savefig(fig, bbox_inches="tight")
    plt.close(fig)


# ── Main ───────────────────────────────────────────────────────────────────────

def generate_report() -> None:
    print("Loading trade data from S3...")
    raw, t = load_data()
    print(f"  {len(t)} trades from {len(raw)} expiries\n")

    metrics = compute_metrics(raw, t)

    print("Building PDF report...")
    buf = io.BytesIO()
    with PdfPages(buf) as pdf:
        # PDF metadata
        d = pdf.infodict()
        d["Title"]   = "Strategy A — Quiet-Day Harvest Backtest Report"
        d["Author"]  = "Option QDH Backtester"
        d["Subject"] = "NIFTY 0-DTE Iron Condor"

        page_summary(pdf, metrics)
        print("  Page 1/6 — Summary table")

        page_equity(pdf, t, metrics)
        print("  Page 2/6 — Equity curve & drawdown")

        page_heatmap(pdf, t)
        print("  Page 3/6 — Monthly returns heatmap")

        page_distribution(pdf, t)
        print("  Page 4/6 — PnL distribution & rolling win rate")

        page_cumulative(pdf, t)
        print("  Page 5/6 — Cumulative PnL & best/worst expiries")

        page_yearly_and_gr(pdf, raw, t)
        print("  Page 6/6 — Yearly P&L & GR analysis")

    buf.seek(0)
    import os, boto3
    client = boto3.client(
        "s3",
        aws_access_key_id=os.environ["AWS_ACCESS_KEY_ID"],
        aws_secret_access_key=os.environ["AWS_SECRET_ACCESS_KEY"],
        region_name=os.environ.get("AWS_REGION", "ap-south-1"),
    )
    key = f"{config.S3_PATH_PREFIX}/{S3_REPORT_FILE}"
    client.put_object(
        Bucket="your-s3-bucket",
        Key=key,
        Body=buf,
        ContentType="application/pdf",
    )
    print(f"\nReport saved → s3://your-s3-bucket/{key}")


if __name__ == "__main__":
    generate_report()
