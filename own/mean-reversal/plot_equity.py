"""
Plot the equity curve from output/equity_curve.csv against an equal-weight
buy-and-hold of the same universe, plus drawdown and position count.

Run: python plot_equity.py   (after python backtest.py)
"""
import os

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.ticker as mticker
import pandas as pd

import backtest
import config
import data_loader

SURFACE, INK, INK_2, GRID = "#fcfcfb", "#0b0b0b", "#52514e", "#e6e5e0"
STRAT, BENCH = "#2a78d6", "#eb6834"


def universe_benchmark(dates: pd.DatetimeIndex) -> pd.Series:
    """Equal-weight buy-and-hold of every universe stock trading on the first day."""
    df = data_loader.load_price_data()
    close = df.pivot(index="date", columns="underlying", values="close")
    close = close.loc[dates[0]:dates[-1]].reindex(dates).ffill()
    close = close.loc[:, close.iloc[0].notna() & (close.iloc[0] >= config.MIN_PRICE)]
    return (close / close.iloc[0]).mean(axis=1) * config.INITIAL_CAPITAL


def main():
    eq = pd.read_csv(os.path.join(config.OUTPUT_DIR, "equity_curve.csv"), parse_dates=["date"], index_col="date")
    trades = pd.read_csv(os.path.join(config.OUTPUT_DIR, "trades.csv"), parse_dates=["date"])
    stats = backtest.summarize(eq, trades)
    bench = universe_benchmark(eq.index)
    drawdown = eq["equity"] / eq["equity"].cummax() - 1

    plt.rcParams.update({"font.size": 10, "text.color": INK, "axes.labelcolor": INK_2,
                         "xtick.color": INK_2, "ytick.color": INK_2})
    fig, (ax1, ax2, ax3) = plt.subplots(3, 1, figsize=(12, 8.5), sharex=True,
                                        gridspec_kw={"height_ratios": [3, 1.2, 0.9]}, facecolor=SURFACE)
    for ax in (ax1, ax2, ax3):
        ax.set_facecolor(SURFACE)
        ax.grid(axis="y", color=GRID, linewidth=0.8)
        ax.spines[["top", "right", "left"]].set_visible(False)
        ax.spines["bottom"].set_color(GRID)
        ax.tick_params(length=0)

    ax1.plot(eq.index, eq["equity"], color=STRAT, lw=2, label="Strategy")
    ax1.plot(bench.index, bench, color=BENCH, lw=2, label="Universe equal-weight buy & hold")
    ax1.axhline(config.INITIAL_CAPITAL, color=INK_2, lw=0.8, ls="--")
    for s, c in ((eq["equity"], STRAT), (bench, BENCH)):
        ax1.annotate(f"₹{s.iloc[-1] / 1e5:.1f}L", (s.index[-1], s.iloc[-1]), xytext=(6, 0),
                     textcoords="offset points", va="center", color=INK, fontsize=9)
    ax1.yaxis.set_major_formatter(mticker.FuncFormatter(lambda v, _: f"₹{v / 1e5:.0f}L"))
    ax1.legend(loc="upper left", frameon=False)
    ax1.set_title(
        f"MA {config.FAST_MA_PERIOD}/{config.SLOW_MA_PERIOD} crossover, NSE, {eq.index[0]:%b %Y} – {eq.index[-1]:%b %Y}\n"
        f"CAGR {stats['cagr_pct']:.1f}%  ·  Max DD {stats['max_drawdown_pct']:.1f}%  ·  Sharpe {stats['sharpe_ratio']:.2f}  ·  "
        f"{stats['num_round_trip_trades']} trades, {stats['win_rate_pct']:.0f}% win",
        loc="left", fontsize=11, color=INK)

    ax2.fill_between(drawdown.index, drawdown * 100, 0, color=STRAT, alpha=0.25, lw=0)
    ax2.plot(drawdown.index, drawdown * 100, color=STRAT, lw=1.2)
    ax2.set_ylabel("Drawdown %")

    ax3.step(eq.index, eq["num_positions"], color=INK_2, lw=1.2, where="post")
    ax3.set_ylabel("Positions")
    ax3.set_ylim(0, config.MAX_POSITIONS + 1)

    fig.tight_layout()
    path = os.path.join(config.OUTPUT_DIR, "equity_curve.png")
    fig.savefig(path, dpi=130, facecolor=SURFACE)
    print(f"Saved {path}")
    print(f"Benchmark final: {bench.iloc[-1]:,.0f} ({(bench.iloc[-1] / config.INITIAL_CAPITAL - 1) * 100:.1f}%)")


if __name__ == "__main__":
    main()
