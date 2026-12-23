"""Daily high-volatility RSI screener on the NSE cash universe from symbol.csv.

1. Volatility score: for each window in VOL_WINDOWS, rolling std of daily log returns
   (annualised). Each window is percentile-ranked across symbols for that day, and the
   score is the average of those ranks (0-100, higher = more volatile).
2. Top TOP_N symbols by score are selected each day.
3. Of those, symbols with RSI(RSI_PERIOD) < RSI_THRESHOLD are flagged.

Usage:
    python main.py              # use cached parquet (downloads on first run)
    python main.py --refresh    # re-download latest data from S3
"""
import argparse
import os

import numpy as np
import pandas as pd

import config
from data_loader import load_price_data, load_universe


def wilder_rsi(close: pd.Series, period: int) -> pd.Series:
    delta = close.diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    rs = gain / loss
    rsi = 100 - 100 / (1 + rs)
    return rsi.where(loss != 0, 100.0)


def add_indicators(df: pd.DataFrame) -> pd.DataFrame:
    g = df.groupby("underlying", sort=False)["close"]
    log_ret = g.transform(lambda s: np.log(s).diff())
    for w in config.VOL_WINDOWS:
        df[f"vol_{w}"] = log_ret.groupby(df["underlying"]).transform(
            lambda s: s.rolling(w, min_periods=w).std() * np.sqrt(252) * 100
        )
    df[f"rsi_{config.RSI_PERIOD}"] = g.transform(lambda s: wilder_rsi(s, config.RSI_PERIOD))

    # A symbol is scored only on days where every window has a value.
    vol_cols = [f"vol_{w}" for w in config.VOL_WINDOWS]
    scored = df[vol_cols].notna().all(axis=1)
    for c in vol_cols:
        df.loc[scored, f"{c}_rank"] = df[scored].groupby("date")[c].rank(pct=True) * 100
    df["vol_score"] = df[[f"{c}_rank" for c in vol_cols]].mean(axis=1, skipna=False)
    df["vol_rank"] = df.groupby("date")["vol_score"].rank(ascending=False, method="first")
    return df


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--refresh", action="store_true", help="re-download data from S3")
    args = parser.parse_args()

    df = add_indicators(load_price_data(force_download=args.refresh))
    universe = load_universe()
    meta_cols = [c for c in ("Stock", "Sector", "Market Cap Bucket") if c in universe.columns]  # optional in symbol.csv
    meta = universe[["Symbol", *meta_cols]].rename(columns={"Symbol": "underlying"})
    os.makedirs(config.OUTPUT_DIR, exist_ok=True)

    rsi_col = f"rsi_{config.RSI_PERIOD}"
    vol_cols = [f"vol_{w}" for w in config.VOL_WINDOWS]
    num_cols = ["vol_score", *vol_cols, rsi_col, "close"]
    out_cols = ["date", "underlying", *meta_cols, "vol_rank", *num_cols]

    latest = df["date"].max()
    today = df[df["date"] == latest].dropna(subset=["vol_score"]).merge(meta, on="underlying", how="left")
    today = today.sort_values("vol_rank")[out_cols].round({c: 2 for c in num_cols})

    # Full universe sorted by volatility score, and the top-N cut.
    today.to_csv(os.path.join(config.OUTPUT_DIR, "volatility_ranking_all.csv"), index=False)
    top = today[today["vol_rank"] <= config.TOP_N]
    top.to_csv(os.path.join(config.OUTPUT_DIR, f"top{config.TOP_N}_volatility.csv"), index=False)

    signals = top[top[rsi_col] < config.RSI_THRESHOLD].sort_values(rsi_col)
    signals.to_csv(os.path.join(config.OUTPUT_DIR, f"rsi_below_{config.RSI_THRESHOLD}_{latest:%Y-%m-%d}.csv"), index=False)

    # Daily history: on each date, top-N volatile symbols with RSI below threshold.
    dates = sorted(df["date"].unique())[-config.HISTORY_DAYS:]
    hist = df[df["date"].isin(dates) & (df["vol_rank"] <= config.TOP_N) & (df[rsi_col] < config.RSI_THRESHOLD)]
    hist = hist.merge(meta, on="underlying", how="left").sort_values(["date", rsi_col])[out_cols].round({c: 2 for c in num_cols})
    hist.to_csv(os.path.join(config.OUTPUT_DIR, f"rsi_below_{config.RSI_THRESHOLD}_history.csv"), index=False)

    print(f"Date: {latest:%Y-%m-%d} | scored symbols: {len(today)} | top {config.TOP_N} selected")
    print(f"\nTop {config.TOP_N} volatile symbols with RSI{config.RSI_PERIOD} < {config.RSI_THRESHOLD}: {len(signals)}")
    if len(signals):
        print(signals[["underlying", "vol_rank", "vol_score", rsi_col, "close"]].to_string(index=False))
    print(f"\nCSVs written to {config.OUTPUT_DIR}")


if __name__ == "__main__":
    main()
