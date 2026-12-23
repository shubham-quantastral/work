"""Monthly-return heatmaps for the leverage runs (1x / 1.3x / 1.5x), net of trading cost + MTF interest.
Reads result/backtest/leverage_<L>x_equity_curve.csv (written by run_leverage.py), prints the tables and saves
result/backtest/monthly_returns_heatmap.png + monthly_returns_<L>x.csv.

    python3 run_leverage.py && python3 monthly_heatmap.py
"""
import html
import os

import matplotlib
import numpy as np
import pandas as pd

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import LinearSegmentedColormap, TwoSlopeNorm, to_hex

import config

LEVELS = ["1", "1.3", "1.5"]
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
CMAP = LinearSegmentedColormap.from_list("div", ["#ec4647", "#efefef", "#257de0"])   # loss red | 0 gray | gain blue
INK, MUTED = "#1f1f1f", "#6b6b6b"


def monthly_table(path):
    v = pd.read_csv(path, parse_dates=["date"]).set_index("date")["portfolio_value"]
    v = pd.concat([pd.Series([config.CAPITAL], [v.index[0] - pd.Timedelta(days=1)]), v])   # start = capital
    m = v.resample("ME").last().pct_change().dropna() * 100
    t = pd.DataFrame({"year": m.index.year, "month": m.index.month, "ret": m.values})
    t = t.pivot(index="year", columns="month", values="ret").reindex(columns=range(1, 13))
    t.columns = MONTHS
    t["Year"] = ((1 + t[MONTHS] / 100).prod(axis=1, min_count=1) - 1) * 100   # compounded months
    return t


def write_html(path, tables, norm, lim):
    """Standalone HTML heatmap (no internet needed): one table per leverage, hover tooltip on every cell."""
    summary = {}
    comp = os.path.join(config.BACKTEST_OUTPUT_FOLDER, "leverage_comparison.csv")
    if os.path.exists(comp):
        for _, r in pd.read_csv(comp).iterrows():
            summary[r["leverage"]] = r
    parts = []
    for L, t in tables.items():
        lev = float(L)
        s = summary.get(f"{lev:g}x")
        stats = ""
        if s is not None:
            stats = (f"<div class='stats'><span>CAGR <b>{s['cagr_pct']:.1f}%</b></span>"
                     f"<span>Max drawdown <b>{s['max_dd_pct']:.1f}%</b></span>"
                     f"<span>Sharpe <b>{s['sharpe']:.2f}</b></span>"
                     f"<span>Final value <b>Rs{s['final_value'] / 1e5:,.2f}L</b></span>"
                     f"<span>Trading cost <b>Rs{s['trading_cost']:,.0f}</b></span>"
                     f"<span>MTF interest <b>Rs{s['mtf_interest']:,.0f}</b></span></div>")
        rows = []
        for year, r in t.iterrows():
            cells = [f"<th>{year}</th>"]
            for col in MONTHS + ["Year"]:
                v = r[col]
                if pd.isna(v):
                    cells.append("<td class='empty'></td>")
                    continue
                tip = html.escape(f"{lev:g}x · {col} {year}: {v:+.2f}%" if col != "Year"
                                  else f"{lev:g}x · {year} total: {v:+.2f}%")
                if col == "Year":
                    cells.append(f"<td class='year' title='{tip}'>{v:+.1f}%</td>")
                else:
                    bg = to_hex(CMAP(norm(v)))
                    fg = "#ffffff" if abs(v) > 0.6 * lim else INK
                    cells.append(f"<td style='background:{bg};color:{fg}' title='{tip}'>{v:+.1f}%</td>")
            rows.append("<tr>" + "".join(cells) + "</tr>")
        head = "<tr><th></th>" + "".join(f"<th>{m}</th>" for m in MONTHS) + "<th>Year</th></tr>"
        parts.append(f"<section><h2>{lev:g}x leverage <small>Rs10L account &rarr; Rs{lev * 10:g}L position</small></h2>"
                     f"{stats}<table><thead>{head}</thead><tbody>{''.join(rows)}</tbody></table></section>")
    legend = "".join(f"<span style='background:{to_hex(CMAP(norm(v)))}'></span>"
                     for v in np.linspace(-lim, lim, 11))
    doc = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Supertrend version - monthly returns by leverage</title>
<style>
  body {{ font-family: -apple-system, Segoe UI, Roboto, sans-serif; color: {INK}; background: #fff; margin: 32px; }}
  h1 {{ font-size: 20px; margin: 0 0 4px; }}
  .sub {{ color: {MUTED}; font-size: 13px; margin-bottom: 16px; }}
  .legend {{ display: flex; align-items: center; gap: 8px; font-size: 12px; color: {MUTED}; margin-bottom: 24px; }}
  .legend .bar {{ display: flex; }} .legend .bar span {{ width: 22px; height: 12px; }}
  section {{ margin-bottom: 36px; }}
  h2 {{ font-size: 16px; margin: 0 0 6px; }} h2 small {{ font-weight: normal; color: {MUTED}; font-size: 13px; }}
  .stats {{ display: flex; flex-wrap: wrap; gap: 18px; font-size: 13px; color: {MUTED}; margin-bottom: 10px; }}
  .stats b {{ color: {INK}; }}
  table {{ border-collapse: separate; border-spacing: 2px; font-variant-numeric: tabular-nums; }}
  th {{ font-weight: normal; color: {MUTED}; font-size: 12px; padding: 4px 8px; }}
  tbody th {{ text-align: right; }}
  td {{ width: 68px; height: 34px; text-align: center; font-size: 13px; border-radius: 4px; cursor: default; }}
  td:not(.empty):hover {{ outline: 2px solid {INK}; outline-offset: -2px; }}
  td.year {{ background: #f7f7f7; font-weight: 600; }}
  .note {{ color: {MUTED}; font-size: 12px; }}
</style></head><body>
<h1>Supertrend version &mdash; monthly returns by leverage</h1>
<div class="sub">Net of trading cost (Rs260 per Rs10L round trip = 1.3 bps per side) and MTF interest
(Rs40 per lakh borrowed per calendar day). Hover a cell for the exact value.</div>
<div class="legend">loss {-lim:.0f}%<div class="bar">{legend}</div>gain +{lim:.0f}%
&nbsp;&middot;&nbsp; same colour scale in all tables</div>
{''.join(parts)}
<p class="note">2022 starts 1 Apr 2022; the latest month is partial. Year = months compounded.
Not modelled: MTF pledge fees, margin calls, broker MTF eligibility limits.</p>
</body></html>"""
    with open(path, "w") as f:
        f.write(doc)


def main():
    out = config.BACKTEST_OUTPUT_FOLDER
    tables = {L: monthly_table(os.path.join(out, f"leverage_{L}x_equity_curve.csv")) for L in LEVELS}
    lim = max(np.nanmax(np.abs(t[MONTHS].values)) for t in tables.values())
    norm = TwoSlopeNorm(vmin=-lim, vcenter=0, vmax=lim)          # one shared scale for all three panels

    fig, axes = plt.subplots(len(LEVELS), 1, figsize=(13, 4.2 * len(LEVELS)))
    for ax, L in zip(axes, LEVELS):
        t = tables[L]
        t.round(2).to_csv(os.path.join(out, f"monthly_returns_{L}x.csv"))
        data = t.values.astype(float)
        mdata = np.where(np.arange(13) == 12, np.nan, data)       # colour months only; Year column stays neutral
        ax.imshow(np.ma.masked_invalid(mdata), cmap=CMAP, norm=norm, aspect="auto")
        for r in range(data.shape[0]):
            ax.add_patch(plt.Rectangle((11.5, r - 0.5), 1, 1, color="#f7f7f7", zorder=0))
            for c in range(13):
                val = data[r, c]
                if np.isnan(val):
                    continue
                dark = c < 12 and abs(val) > 0.6 * lim
                ax.text(c, r, f"{val:+.1f}%", ha="center", va="center", fontsize=10,
                        color="white" if dark else INK, fontweight="bold" if c == 12 else "normal")
        ax.set_xticks(range(13), MONTHS + ["Year"])
        ax.set_yticks(range(len(t)), [str(i) for i in t.index])
        ax.tick_params(length=0, colors=MUTED)
        for c in range(14):
            ax.axvline(c - 0.5, color="white", lw=2)
        for r in range(len(t) + 1):
            ax.axhline(r - 0.5, color="white", lw=2)
        for s in ax.spines.values():
            s.set_visible(False)
        lev = float(L)
        ax.set_title(f"{lev:g}x leverage  (Rs10L account -> Rs{lev * 10:g}L position)", loc="left",
                     fontsize=12, color=INK, pad=8)
    fig.suptitle("Supertrend version - monthly returns (%), net of trading cost (Rs260 per Rs10L round trip) "
                 "and MTF interest (Rs40/lakh/day)", fontsize=13, color=INK, x=0.01, ha="left")
    fig.text(0.01, 0.005, "Blue = gain, red = loss, same colour scale in all panels. 2022 starts 1 Apr; "
             "latest month is partial.", fontsize=9, color=MUTED)
    fig.tight_layout(rect=(0, 0.015, 1, 0.97))
    png = os.path.join(out, "monthly_returns_heatmap.png")
    fig.savefig(png, dpi=150)

    with pd.option_context("display.width", 200, "display.float_format", "{:+.1f}".format):
        for L, t in tables.items():
            print(f"\n=== {float(L):g}x leverage - monthly returns % (net of all charges) ===")
            print(t.to_string(na_rep=""))
    page = os.path.join(out, "monthly_returns_heatmap.html")
    write_html(page, tables, norm, lim)
    print(f"\nSaved: {png}")
    print(f"Saved: {page}")


if __name__ == "__main__":
    main()
