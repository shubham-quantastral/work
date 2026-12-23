"""Builds backtest_report.pdf in memory (matplotlib PdfPages) and pushes the
bytes straight to S3 -- never touches local disk.

Eight sections, one per page:
  1. Backtest Summary (metrics table + run config footer)
  2. Equity Curve + Drawdown %
  3. Market Breadth Engine (MBE) Score + Target Exposure
  4. Monthly Returns Heatmap (%)
  5. Monthly Max Drawdown Heatmap (%)
  6. Year-by-Year Performance table
  7. PnL Distribution + Rolling Win Rate (20-trade)
  8. Cumulative PnL + Top / Bottom stocks by Total PnL
"""
import io
import logging

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages
import numpy as np
import pandas as pd

from strategy import config, s3_io

log = logging.getLogger("sentinel.strategy.report")

CCY = getattr(config, "CURRENCY_SYMBOL", "$")
TRADING_DAYS = 252

_HEADER_BG = "#2d3e50"
_HEADER_FG = "white"
_ROW_ALT = "#f2f4f6"
_POS = "#1a7f37"
_NEG = "#c1121f"


# --------------------------------------------------------------------------- #
# formatting helpers
# --------------------------------------------------------------------------- #
def _money(x, decimals=0):
    if x is None or not np.isfinite(x):
        return "-"
    sign = "-" if x < 0 else ""
    return f"{sign}{CCY}{abs(x):,.{decimals}f}"


def _money_short(x, _pos=None):
    """Axis-tick formatter: $1.2M / $840k / $500."""
    if not np.isfinite(x):
        return ""
    sign = "-" if x < 0 else ""
    a = abs(x)
    if a >= 1e6:
        return f"{sign}{CCY}{a / 1e6:.1f}M"
    if a >= 1e3:
        return f"{sign}{CCY}{a / 1e3:.0f}k"
    return f"{sign}{CCY}{a:.0f}"


def _pct(x, decimals=1):
    if x is None or not np.isfinite(x):
        return "-"
    return f"{x * 100:.{decimals}f}%"


# --------------------------------------------------------------------------- #
# derived series
# --------------------------------------------------------------------------- #
def _nav_series(equity_df):
    s = equity_df.set_index("date")["nav"].astype(float)
    s.index = pd.to_datetime(s.index)
    return s.sort_index()


def _drawdown(nav):
    return nav / nav.cummax() - 1.0


def _period_returns(nav, freq):
    """Compound return per calendar period, first period measured from the
    very first NAV point so no history is dropped."""
    last = nav.groupby(nav.index.to_period(freq)).last()
    base = last.shift(1)
    base.iloc[0] = nav.iloc[0]
    return last / base - 1.0


def _period_max_dd(nav, freq):
    """Deepest peak-to-trough (vs the all-time running peak) touched within
    each calendar period."""
    dd = _drawdown(nav)
    return dd.groupby(dd.index.to_period(freq)).min()


# --------------------------------------------------------------------------- #
# summary stats
# --------------------------------------------------------------------------- #
def _summary_stats(equity_df, trades_df, holdings_df):
    nav = _nav_series(equity_df)
    daily_ret = nav.pct_change().dropna()
    n_years = max((nav.index[-1] - nav.index[0]).days / 365.25, 1e-9)

    total_return = nav.iloc[-1] / nav.iloc[0] - 1.0
    cagr = (nav.iloc[-1] / nav.iloc[0]) ** (1 / n_years) - 1.0
    vol = daily_ret.std() * np.sqrt(TRADING_DAYS)
    sharpe = (daily_ret.mean() * TRADING_DAYS) / vol if vol else np.nan

    dd = _drawdown(nav)
    max_dd_pct = dd.min()
    max_dd_ccy = (nav.cummax() - nav).max()

    monthly = _period_returns(nav, "M")
    pos_months = int((monthly > 0).sum())

    exposure = equity_df["gross_exposure"].astype(float)
    n_hold = equity_df["n_holdings"].astype(float)
    fully_invested = (n_hold >= config.TOP_N_HOLDINGS).mean() if len(n_hold) else np.nan

    t = trades_df if trades_df is not None else pd.DataFrame()
    has_trades = not t.empty
    wins = t[t["pnl"] > 0] if has_trades else t
    losses = t[t["pnl"] <= 0] if has_trades else t
    gross_win = wins["pnl"].sum() if len(wins) else 0.0
    gross_loss = -losses["pnl"].sum() if len(losses) else 0.0
    profit_factor = gross_win / gross_loss if gross_loss > 0 else np.nan

    open_positions = 0 if holdings_df is None else len(holdings_df)

    rows = [
        ("Initial Capital", _money(nav.iloc[0])),
        ("Final Equity", _money(nav.iloc[-1])),
        ("Total Return", _pct(total_return, 2)),
        ("CAGR", _pct(cagr, 2)),
        ("Sharpe Ratio", f"{sharpe:.2f}" if np.isfinite(sharpe) else "-"),
        ("Ann. Volatility", _pct(vol, 1)),
        ("Max Drawdown (%)", _pct(max_dd_pct, 2)),
        (f"Max Drawdown ({CCY})", _money(max_dd_ccy)),
        ("Total Trades", f"{len(t):,}"),
        ("Win Rate", _pct(len(wins) / len(t), 1) if has_trades else "-"),
        ("Profit Factor", f"{profit_factor:.2f}" if np.isfinite(profit_factor) else "-"),
        ("Total PnL", _money(t["pnl"].sum()) if has_trades else "-"),
        ("Avg PnL/Trade", _money(t["pnl"].mean()) if has_trades else "-"),
        ("Avg Win", _money(wins["pnl"].mean()) if len(wins) else "-"),
        ("Avg Loss", _money(losses["pnl"].mean()) if len(losses) else "-"),
        ("Max Win", _money(t["pnl"].max()) if has_trades else "-"),
        ("Max Loss", _money(t["pnl"].min()) if has_trades else "-"),
        ("Winners / Losers", f"{len(wins)} / {len(losses)}" if has_trades else "-"),
        ("Positive Months", f"{pos_months}/{len(monthly)}"),
        ("Rebalance Exits / Still Open", f"{len(t)} / {open_positions}"),
        ("Avg Exposure", _pct(exposure.mean(), 1) if len(exposure) else "-"),
        ("Days Fully Invested", _pct(fully_invested, 1) if np.isfinite(fully_invested) else "-"),
    ]
    return rows, nav, dd


# --------------------------------------------------------------------------- #
# table rendering
# --------------------------------------------------------------------------- #
def _styled_table(ax, cell_text, col_labels, col_widths, cell_colours=None,
                  text_colours=None, font_size=11):
    ax.axis("off")
    tbl = ax.table(
        cellText=cell_text,
        colLabels=col_labels,
        colWidths=col_widths,
        cellLoc="center",
        loc="center",
    )
    tbl.auto_set_font_size(False)
    tbl.set_fontsize(font_size)
    tbl.scale(1, 1.9)

    n_rows = len(cell_text)
    for (r, c), cell in tbl.get_celld().items():
        cell.set_edgecolor("#d0d5da")
        if r == 0:  # header
            cell.set_facecolor(_HEADER_BG)
            cell.set_text_props(color=_HEADER_FG, fontweight="bold")
            continue
        body_r = r - 1
        cell.set_facecolor(_ROW_ALT if body_r % 2 else "white")
        if cell_colours is not None and cell_colours[body_r][c] is not None:
            cell.set_facecolor(cell_colours[body_r][c])
        if text_colours is not None and text_colours[body_r][c] is not None:
            cell.set_text_props(color=text_colours[body_r][c], fontweight="bold")
    return tbl


# --------------------------------------------------------------------------- #
# heatmap rendering
# --------------------------------------------------------------------------- #
_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
           "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def _period_grid(period_series):
    years = sorted({p.year for p in period_series.index})
    grid = np.full((len(years), 12), np.nan)
    for p, v in period_series.items():
        grid[years.index(p.year), p.month - 1] = v * 100
    return years, grid


def _draw_heatmap(ax, years, grid, cmap, vmin, vmax, title, cbar_label):
    im = ax.imshow(grid, aspect="auto", cmap=cmap, vmin=vmin, vmax=vmax)
    ax.set_xticks(range(12), _MONTHS)
    ax.set_yticks(range(len(years)), years)
    ax.set_title(title, fontweight="bold", pad=12)
    for i in range(len(years)):
        for j in range(12):
            v = grid[i, j]
            if not np.isfinite(v):
                continue
            r, g, b, _ = im.cmap(im.norm(v))
            luminance = 0.299 * r + 0.587 * g + 0.114 * b
            ax.text(j, i, f"{v:.1f}%", ha="center", va="center",
                    fontsize=8, fontweight="bold",
                    color="white" if luminance < 0.45 else "#1a1a1a")
    cbar = ax.figure.colorbar(im, ax=ax, fraction=0.025, pad=0.02)
    cbar.set_label(cbar_label)


# --------------------------------------------------------------------------- #
# pages
# --------------------------------------------------------------------------- #
def _page_summary(pdf, rows, nav):
    fig, ax = plt.subplots(figsize=(8.5, 11))
    fig.suptitle("Backtest Summary (Long Only)", fontsize=20, fontweight="bold", y=0.965)
    _styled_table(
        ax,
        cell_text=[[k, v] for k, v in rows],
        col_labels=["Metric", "Value"],
        col_widths=[0.62, 0.38],
        font_size=11,
    )
    footer = (
        f"Universe: usa_symbols.csv (top {config.TOP_N_UNIVERSE} by 20MA turnover)   "
        f"Period: {nav.index[0].date()} -> {nav.index[-1].date()}\n"
        f"Book: top {config.TOP_N_HOLDINGS} equal-weight   "
        f"Rebalance: every {config.REBALANCE_EVERY_N_DAYS} days   "
        f"Cost: {config.COST_BPS}bps flat   "
        f"MBE risk-off band: {config.MBE_LOWER_BAND}"
    )
    fig.text(0.5, 0.045, footer, ha="center", va="center", fontsize=8, color="#5a6472")
    pdf.savefig(fig)
    plt.close(fig)


def _risk_off_spans(equity_df):
    """Yield (start, end) timestamp pairs of contiguous risk_off stretches."""
    df = equity_df[["date", "regime"]].copy()
    df["date"] = pd.to_datetime(df["date"])
    off = df["regime"].eq("risk_off").to_numpy()
    dates = df["date"].to_numpy()
    i = 0
    n = len(off)
    while i < n:
        if off[i]:
            j = i
            while j + 1 < n and off[j + 1]:
                j += 1
            yield dates[i], dates[j]
            i = j + 1
        else:
            i += 1


def _page_equity(pdf, equity_df, nav, dd):
    fig, axes = plt.subplots(2, 1, figsize=(13.5, 8.5), sharex=True,
                             gridspec_kw={"height_ratios": [3, 1]})

    axes[0].plot(nav.index, nav.values, color="#1f5fa8", lw=1.3)
    axes[0].fill_between(nav.index, nav.values, nav.iloc[0], color="#1f5fa8", alpha=0.12)
    axes[0].axhline(nav.iloc[0], color="#888", ls="--", lw=1, label="Initial Capital")
    for s, e in _risk_off_spans(equity_df):
        axes[0].axvspan(s, e, color="#c1121f", alpha=0.06)
    axes[0].set_title("Equity Curve", fontweight="bold")
    axes[0].set_ylabel(f"Equity ({CCY})")
    axes[0].yaxis.set_major_formatter(_money_short)
    axes[0].legend(loc="upper left")

    axes[1].fill_between(dd.index, dd.values * 100, 0, color="#c1121f", alpha=0.45)
    axes[1].plot(dd.index, dd.values * 100, color="#c1121f", lw=0.8)
    axes[1].set_title("Drawdown (%)", fontweight="bold")
    axes[1].set_ylabel("Drawdown %")

    fig.tight_layout()
    pdf.savefig(fig)
    plt.close(fig)


def _page_mbe(pdf, equity_df):
    df = equity_df.copy()
    df["date"] = pd.to_datetime(df["date"])
    fig, axes = plt.subplots(2, 1, figsize=(13.5, 8.5), sharex=True,
                             gridspec_kw={"height_ratios": [2, 1]})

    axes[0].plot(df["date"], df["mbe_z"], color="#1f5fa8", lw=1.1)
    axes[0].axhline(config.MBE_LOWER_BAND, color="#c1121f", ls="--", lw=1,
                    label=f"Risk-off band ({config.MBE_LOWER_BAND})")
    axes[0].axhline(0, color="#aaa", lw=0.6)
    axes[0].set_title("Market Breadth Engine (MBE) Score", fontweight="bold")
    axes[0].set_ylabel("MBE score")
    axes[0].legend(loc="upper left")

    axes[1].fill_between(df["date"], df["gross_exposure"] * 100, 0,
                        step="pre", color="#1a7f37", alpha=0.30)
    axes[1].plot(df["date"], df["gross_exposure"] * 100, drawstyle="steps-pre",
                 color="#1a7f37", lw=1.0)
    axes[1].set_ylim(-3, 108)
    axes[1].set_title("Gross Exposure (MBE regime gate)", fontweight="bold")
    axes[1].set_ylabel("Exposure %")

    fig.tight_layout()
    pdf.savefig(fig)
    plt.close(fig)


def _page_monthly_returns(pdf, nav):
    monthly = _period_returns(nav, "M")
    years, grid = _period_grid(monthly)
    lim = np.nanmax(np.abs(grid)) if np.isfinite(grid).any() else 1.0
    fig, ax = plt.subplots(figsize=(15, 0.9 * len(years) + 2.5))
    _draw_heatmap(ax, years, grid, cmap="RdYlGn", vmin=-lim, vmax=lim,
                  title="Monthly Returns Heatmap (%)", cbar_label="Return %")
    fig.tight_layout()
    pdf.savefig(fig)
    plt.close(fig)


def _page_monthly_dd(pdf, nav):
    monthly_dd = _period_max_dd(nav, "M")
    years, grid = _period_grid(monthly_dd)
    worst = np.nanmin(grid) if np.isfinite(grid).any() else -1.0
    fig, ax = plt.subplots(figsize=(15, 0.9 * len(years) + 2.5))
    _draw_heatmap(ax, years, grid, cmap="Reds_r", vmin=worst, vmax=0,
                  title="Monthly Max Drawdown Heatmap (%)", cbar_label="Max Drawdown %")
    fig.tight_layout()
    pdf.savefig(fig)
    plt.close(fig)


def _page_year_by_year(pdf, nav):
    yearly_ret = _period_returns(nav, "Y")
    yearly_dd = _period_max_dd(nav, "Y")
    cell_text, text_colours = [], []
    for p in yearly_ret.index:
        r = yearly_ret.loc[p]
        d = yearly_dd.get(p, np.nan)
        cell_text.append([str(p.year), f"{r * 100:+.1f}%", f"{d * 100:.1f}%"])
        text_colours.append([None, _POS if r >= 0 else _NEG, _NEG])

    fig, ax = plt.subplots(figsize=(8.5, 11))
    fig.suptitle("Year-by-Year Performance", fontsize=20, fontweight="bold", y=0.94)
    tbl = _styled_table(
        ax,
        cell_text=cell_text,
        col_labels=["Year", "Return", "Max Drawdown"],
        col_widths=[0.3, 0.35, 0.35],
        text_colours=text_colours,
        font_size=13,
    )
    tbl.scale(1, 2.8)
    pdf.savefig(fig)
    plt.close(fig)


def _page_pnl_distribution(pdf, trades_df):
    fig, axes = plt.subplots(1, 2, figsize=(15, 6))

    if trades_df is not None and not trades_df.empty:
        pnl = trades_df["pnl"].to_numpy()
        axes[0].hist(pnl, bins=40, color="#1f5fa8", alpha=0.85)
        mean = float(np.mean(pnl))
        axes[0].axvline(mean, color=_POS, ls="--", lw=1.5, label=f"Mean: {_money(mean)}")
        axes[0].legend()
        axes[0].xaxis.set_major_formatter(_money_short)

        t = trades_df.sort_values("exit_date")
        roll = (t["pnl"] > 0).rolling(20).mean() * 100
        axes[1].plot(pd.to_datetime(t["exit_date"]), roll, color="#e08e0b", lw=1.0)
        axes[1].fill_between(pd.to_datetime(t["exit_date"]), roll, 50,
                            where=roll.ge(50), color=_POS, alpha=0.25)
        axes[1].fill_between(pd.to_datetime(t["exit_date"]), roll, 50,
                            where=roll.lt(50), color=_NEG, alpha=0.25)
        axes[1].axhline(50, color="#888", ls="--", lw=1)
        axes[1].set_ylim(0, 100)

    axes[0].set_title("PnL Distribution (All Trades)", fontweight="bold")
    axes[0].set_xlabel(f"PnL ({CCY})")
    axes[0].set_ylabel("Count")
    axes[1].set_title("Rolling Win Rate (20-trade)", fontweight="bold")
    axes[1].set_ylabel("Win Rate %")

    fig.tight_layout()
    pdf.savefig(fig)
    plt.close(fig)


def _page_cumulative_pnl(pdf, trades_df):
    fig, axes = plt.subplots(1, 2, figsize=(15, 6))

    if trades_df is not None and not trades_df.empty:
        t = trades_df.sort_values("exit_date").reset_index(drop=True)
        cum = t["pnl"].cumsum()
        axes[0].plot(range(1, len(t) + 1), cum, color="#1f5fa8", lw=1.2)
        axes[0].fill_between(range(1, len(t) + 1), cum, 0, color="#1a7f37", alpha=0.12)
        axes[0].axhline(0, color="#888", lw=0.8)
        axes[0].yaxis.set_major_formatter(_money_short)

        by_sym = trades_df.groupby("symbol")["pnl"].sum().sort_values()
        picks = pd.concat([by_sym.head(5), by_sym.tail(5)])
        picks = picks[~picks.index.duplicated()]
        colours = [_NEG if v < 0 else _POS for v in picks.values]
        axes[1].barh(range(len(picks)), picks.values, color=colours)
        axes[1].set_yticks(range(len(picks)), picks.index)
        axes[1].axvline(0, color="#888", lw=0.8)
        axes[1].xaxis.set_major_formatter(_money_short)
        axes[1].margins(x=0.18)
        for i, v in enumerate(picks.values):
            axes[1].text(v, i, f" {_money_short(v)} ", va="center",
                         ha="left" if v >= 0 else "right", fontsize=8)

    axes[0].set_title("Cumulative PnL", fontweight="bold")
    axes[0].set_xlabel("Trade #")
    axes[0].set_ylabel(f"Cumulative PnL ({CCY})")
    axes[1].set_title("Top / Bottom Stocks by Total PnL", fontweight="bold")
    axes[1].set_xlabel(f"Total PnL ({CCY})")

    fig.tight_layout()
    pdf.savefig(fig)
    plt.close(fig)


# --------------------------------------------------------------------------- #
# entry point
# --------------------------------------------------------------------------- #
def build_report(equity_df: pd.DataFrame, trades_df: pd.DataFrame, holdings_df: pd.DataFrame):
    log.info("Building report: %d equity rows, %d closed trades, %d open positions",
              len(equity_df), len(trades_df), len(holdings_df))

    rows, nav, dd = _summary_stats(equity_df, trades_df, holdings_df)

    buf = io.BytesIO()
    with PdfPages(buf) as pdf:
        _page_summary(pdf, rows, nav)
        _page_equity(pdf, equity_df, nav, dd)
        _page_mbe(pdf, equity_df)
        _page_monthly_returns(pdf, nav)
        _page_monthly_dd(pdf, nav)
        _page_year_by_year(pdf, nav)
        _page_pnl_distribution(pdf, trades_df)
        _page_cumulative_pnl(pdf, trades_df)

    out_uri = s3_io.join_key(config.S3_PATH_TO_SAVE, config.BACKTEST_OUTPUT_FOLDER, config.REPORT_FILENAME)
    s3_io.save_bytes_to_s3(buf.getvalue(), out_uri)
    return out_uri
