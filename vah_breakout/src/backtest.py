"""VAH breakout backtest engine.

Rules implemented (see VAH-Crypto Strategy Spec.pdf):
  - Static quarterly volume profile (POC/VAH/VAL) from prior-quarter 5-min bars, 40 bins,
    70% value area.
  - Entry: fresh hourly-close breakout above current-quarter VAH ("not-wide" quarter,
    width/POC <= 30% equity/commodity, <= 80% crypto). Signal detected using hourly bars;
    execution is next trading day's close (no same-bar look-ahead), 5bps cost.
  - Max 5 positions, 20% of current equity each. Excess candidates ranked by 100-day
    ETF/SPY relative strength; freed slots refill the same way.
  - Exit: daily close <= entry*0.85 (fixed initial stop, never trailed) OR 21 trading days
    held, whichever comes first. 5bps cost on exit too.
"""
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

import config
from . import data_loader, volume_profile

MAX_POSITIONS = config.MAX_POSITIONS
POSITION_PCT = config.POSITION_PCT
LEVERAGE = config.LEVERAGE
COST_BPS = config.COST_BPS
STOP_MULT = config.STOP_LOSS_MULT
TIME_EXIT_DAYS = config.TIME_EXIT_DAYS
RS_LOOKBACK = config.RS_LOOKBACK_DAYS
STARTING_CAPITAL = config.STARTING_CAPITAL


@dataclass
class SymbolData:
    symbol: str
    category: str
    ceiling: float
    daily: pd.DataFrame  # close indexed by date, plus signal, ceiling-pass width
    entry_dates: set  # dates on which this symbol is a fresh entry candidate (execution day)
    rs100: pd.Series  # trailing 100-trading-day relative strength vs SPY, indexed by date


def _build_hourly_with_profile(symbol: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    df_5min = data_loader.load_raw_5min(symbol)
    hourly = data_loader.load_hourly(symbol)

    profiles = volume_profile.build_quarterly_profiles(df_5min)
    live = volume_profile.build_live_profile_series(profiles)

    hourly = hourly.copy()
    hourly["quarter"] = hourly.index.to_period("Q")
    hourly = hourly.join(live, on="quarter")
    return hourly, profiles


def compute_signals(symbol: str, ceiling: float) -> pd.DataFrame:
    """Return a daily DataFrame with columns: close, signal (fresh breakout & not-wide)."""
    hourly, _ = _build_hourly_with_profile(symbol)
    hourly = hourly.dropna(subset=["vah", "width"])
    if hourly.empty:
        daily = data_loader.load_daily(symbol)
        out = pd.DataFrame(index=daily.index)
        out["close"] = daily["close"]
        out["signal"] = False
        return out

    prev_close = hourly["close"].shift(1)
    breakout = (prev_close <= hourly["vah"]) & (hourly["close"] > hourly["vah"])
    not_wide = hourly["width"] <= ceiling
    hourly["valid_signal"] = breakout & not_wide

    daily_signal = hourly.groupby(hourly.index.date)["valid_signal"].any()
    daily_signal.index = pd.to_datetime(daily_signal.index)

    daily = data_loader.load_daily(symbol)
    out = pd.DataFrame(index=daily.index)
    out["close"] = daily["close"]
    out["signal"] = daily_signal.reindex(out.index, fill_value=False)
    return out


def compute_rs100(symbol_close: pd.Series, spy_close: pd.Series) -> pd.Series:
    aligned = pd.concat({"sym": symbol_close, "spy": spy_close}, axis=1, join="inner").sort_index()
    ratio = aligned["sym"] / aligned["spy"]
    rs = ratio / ratio.shift(RS_LOOKBACK) - 1.0
    return rs


def load_symbol_universe(symbols_df: pd.DataFrame) -> dict[str, SymbolData]:
    spy_daily = data_loader.load_daily("SPY")["close"]

    universe = {}
    total = len(symbols_df)
    for i, (_, row) in enumerate(symbols_df.iterrows(), start=1):
        symbol = row["symbol"]
        print(f"  [{i}/{total}] {symbol}")
        ceiling = (
            config.NOT_WIDE_CEILING_CRYPTO
            if "crypto" in str(row["category"]).lower()
            else config.NOT_WIDE_CEILING_DEFAULT
        )
        daily = compute_signals(symbol, ceiling)
        rs100 = compute_rs100(daily["close"], spy_daily)

        # Entry executes on the next trading day (this symbol's own calendar) after a signal day.
        dates = daily.index.to_list()
        entry_dates = set()
        for i, d in enumerate(dates[:-1]):
            if daily["signal"].iloc[i]:
                entry_dates.add(dates[i + 1])

        universe[symbol] = SymbolData(
            symbol=symbol,
            category=row["category"],
            ceiling=ceiling,
            daily=daily,
            entry_dates=entry_dates,
            rs100=rs100,
        )
    return universe


@dataclass
class Position:
    symbol: str
    entry_date: pd.Timestamp
    entry_price: float
    shares: float
    stop_price: float
    days_held: int = 0


def run_backtest(symbols_df: pd.DataFrame):
    universe = load_symbol_universe(symbols_df)

    all_dates = sorted(set().union(*[set(u.daily.index) for u in universe.values()]))
    all_dates = pd.DatetimeIndex(all_dates)
    if config.CALCULATION_DATE is not None:
        all_dates = all_dates[all_dates >= pd.Timestamp(config.CALCULATION_DATE)]

    cash = STARTING_CAPITAL
    positions: dict[str, Position] = {}
    trade_log = []
    equity_rows = []

    for d in all_dates:
        # 1) Process exits at today's close for open positions with data today.
        for symbol in list(positions.keys()):
            sd = universe[symbol]
            if d not in sd.daily.index:
                continue
            pos = positions[symbol]
            close = sd.daily.loc[d, "close"]
            pos.days_held += 1

            exit_reason = None
            if close <= pos.stop_price:
                exit_reason = "stop_loss"
            elif pos.days_held >= TIME_EXIT_DAYS:
                exit_reason = "time_exit"

            if exit_reason:
                fill_price = close * (1 - COST_BPS)
                proceeds = pos.shares * fill_price
                cash += proceeds
                pnl = proceeds - pos.shares * pos.entry_price
                trade_log.append(
                    {
                        "symbol": symbol,
                        "entry_date": pos.entry_date.date(),
                        "entry_price": pos.entry_price,
                        "exit_date": d.date(),
                        "exit_price": fill_price,
                        "shares": pos.shares,
                        "holding_days": pos.days_held,
                        "exit_reason": exit_reason,
                        "pnl": pnl,
                        "return_pct": pnl / (pos.shares * pos.entry_price) * 100,
                        "trade_result": "win" if pnl > 0 else "loss",
                    }
                )
                del positions[symbol]

        # 2) Mark remaining positions to market (or last known price) for equity + sizing.
        def mark_value(symbol, pos):
            sd = universe[symbol]
            if d in sd.daily.index:
                return pos.shares * sd.daily.loc[d, "close"]
            idx = sd.daily.index[sd.daily.index <= d]
            px = sd.daily.loc[idx[-1], "close"] if len(idx) else pos.entry_price
            return pos.shares * px

        positions_value = sum(mark_value(s, p) for s, p in positions.items())
        equity = cash + positions_value

        # 3) Determine entry candidates for today, rank, and fill open slots.
        open_slots = MAX_POSITIONS - len(positions)
        if open_slots > 0:
            candidates = [
                s
                for s, sd in universe.items()
                if s not in positions and d in sd.entry_dates and d in sd.daily.index
            ]
            if candidates:
                def rs_key(s):
                    rs = universe[s].rs100
                    val = rs.get(d, np.nan)
                    return val if pd.notna(val) else -np.inf

                candidates.sort(key=rs_key, reverse=True)
                chosen = candidates[:open_slots]

                for symbol in chosen:
                    sd = universe[symbol]
                    close = sd.daily.loc[d, "close"]
                    fill_price = close * (1 + COST_BPS)
                    notional = POSITION_PCT * equity * LEVERAGE
                    buying_power = cash * LEVERAGE
                    if notional > buying_power:
                        notional = max(buying_power, 0.0)
                    if notional <= 0:
                        continue
                    shares = notional / fill_price
                    cash -= shares * fill_price
                    positions[symbol] = Position(
                        symbol=symbol,
                        entry_date=d,
                        entry_price=fill_price,
                        shares=shares,
                        stop_price=fill_price * STOP_MULT,
                        days_held=0,
                    )

        positions_value = sum(mark_value(s, p) for s, p in positions.items())
        equity = cash + positions_value
        equity_rows.append({"date": d, "cash": cash, "positions_value": positions_value, "equity": equity, "n_positions": len(positions)})

    equity_curve = pd.DataFrame(equity_rows).set_index("date")
    trade_log_df = pd.DataFrame(trade_log)

    holdings_rows = []
    last_date = all_dates[-1] if len(all_dates) else None
    for symbol, pos in positions.items():
        sd = universe[symbol]
        idx = sd.daily.index[sd.daily.index <= last_date]
        last_close = sd.daily.loc[idx[-1], "close"] if len(idx) else pos.entry_price
        mv = pos.shares * last_close
        holdings_rows.append(
            {
                "symbol": symbol,
                "entry_date": pos.entry_date.date(),
                "entry_price": pos.entry_price,
                "shares": pos.shares,
                "last_close": last_close,
                "market_value": mv,
                "unrealized_pnl": mv - pos.shares * pos.entry_price,
                "unrealized_return_pct": (last_close / pos.entry_price - 1) * 100,
                "stop_price": pos.stop_price,
                "days_held": pos.days_held,
            }
        )
    holdings_columns = [
        "symbol", "entry_date", "entry_price", "shares", "last_close",
        "market_value", "unrealized_pnl", "unrealized_return_pct", "stop_price", "days_held",
    ]
    holdings_df = pd.DataFrame(holdings_rows, columns=holdings_columns)

    return equity_curve, trade_log_df, holdings_df, universe
