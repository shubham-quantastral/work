"""
Persisted daily-bar history (date, open, high, low, close, atm_iv) that
backs every Q1/Q2/Q3 calculation.

bootstrap_history.py seeds this file once from historical S3 data before the
bot goes live (see BOOTSTRAP_LOOKBACK_DAYS in config.py). From then on, every
live trading day's run appends exactly one new row at EOD_TIME (see
strategy_rich_and_quiet.py) -- open/high/low/close come from the front-month
future's ticks that day (the same live spot proxy Option_Quiet_Day_Harvest
uses), and atm_iv comes from bs_iv.atm_iv_from_quotes() on the live CE/PE
LTPs at the nearest strike to the close.

Never delete/replace this file once seeded -- RV_20, the 50-DMA trend
filter, IV rank, and the weekly CPR all read off its full history.
"""

import os

import numpy as np
import pandas as pd

import config
import cpr as cpr_mod
import vol_features as vf


def _history_path() -> str:
    return os.path.join(config.LOG_DIR, config.DAILY_HISTORY_FILE)


def history_exists() -> bool:
    path = _history_path()
    return os.path.isfile(path) and os.path.getsize(path) > 0


def load_daily_history() -> pd.DataFrame:
    """
    Load the persisted daily bar history, indexed by date.

    Raises if the file doesn't exist yet -- run bootstrap_history.py first;
    there is no safe way to compute RV_20/IV-rank/CPR from a cold start.
    """
    path = _history_path()
    if not history_exists():
        raise FileNotFoundError(
            f"{path} not found. Run bootstrap_history.py once before starting "
            "the live strategy -- Q1/Q2/Q3 all need trailing daily history "
            "that a single day's ticks can't provide."
        )
    df = pd.read_csv(path, parse_dates=["date"]).set_index("date").sort_index()
    for col in ("open", "high", "low", "close", "atm_iv"):
        if col not in df.columns:
            raise ValueError(f"{path} is missing expected column '{col}'")
    return df


def save_daily_history(df: pd.DataFrame) -> None:
    os.makedirs(config.LOG_DIR, exist_ok=True)
    out = df.copy()
    out.index.name = "date"
    out.to_csv(_history_path())


def append_daily_bar(
    df: pd.DataFrame, bar_date, open_: float, high: float, low: float, close: float, atm_iv,
) -> pd.DataFrame:
    """
    Append (or overwrite, if a run is re-executed same-day) one day's bar and
    persist. Returns the updated DataFrame.
    """
    ts = pd.Timestamp(bar_date).normalize()
    df = df.copy()
    df.loc[ts, ["open", "high", "low", "close", "atm_iv"]] = [open_, high, low, close, atm_iv]
    df = df.sort_index()
    save_daily_history(df)
    return df


class DailyFeatures:
    """Rolling Q1/Q2/Q3 inputs derived from the full daily_history DataFrame."""

    def __init__(self, daily_df: pd.DataFrame):
        self.daily_df = daily_df
        self.rv20 = vf.compute_rv(daily_df["close"], config.RV_LONG)
        self.rv5 = vf.compute_rv(daily_df["close"], config.RV_SHORT)
        self.ma50 = daily_df["close"].rolling(config.TREND_MA).mean()
        self.ma50_diff = self.ma50.diff(5)
        self.weekly_df = cpr_mod.weekly_ohlc(daily_df)

    def rv20_at(self, ts) -> float:
        return float(self.rv20.get(pd.Timestamp(ts), np.nan))

    def rv5_at(self, ts) -> float:
        return float(self.rv5.get(pd.Timestamp(ts), np.nan))

    def ma50_at(self, ts) -> float:
        return float(self.ma50.get(pd.Timestamp(ts), np.nan))

    def ma50_slope_at(self, ts) -> float:
        return float(self.ma50_diff.get(pd.Timestamp(ts), np.nan))

    def prior_week_bar(self, ts):
        """Most recent completed weekly OHLC bar strictly before ts, or None."""
        ts = pd.Timestamp(ts)
        prior = self.weekly_df[self.weekly_df.index < ts]
        if prior.empty:
            return None
        return prior.iloc[-1]

    def iv_history_through(self, ts) -> pd.Series:
        """
        ATM IV series up to and including ts (matches the backtest's
        `atm_iv_history.loc[:sig_date].dropna()` -- today's own IV point IS
        included; iv_rank()'s strict '<' comparison makes that a no-op
        against itself, so this is safe and keeps live/backtest identical).
        """
        ts = pd.Timestamp(ts)
        return self.daily_df.loc[self.daily_df.index <= ts, "atm_iv"].dropna()
