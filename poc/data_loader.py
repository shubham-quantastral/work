"""Load the universe CSV and every symbol's daily OHLCV into aligned panels."""
from concurrent.futures import ThreadPoolExecutor

import pandas as pd

import config
from s3_io import read_symbol_ohlcv


def load_universe_symbols():
    df = pd.read_csv(config.UNIVERSE_CSV)
    df.columns = [c.strip() for c in df.columns]
    syms = df[config.UNIVERSE_SYMBOL_COL].dropna().astype(str).str.strip().str.upper().unique().tolist()
    print(f"[data] {len(syms)} universe symbols from {config.UNIVERSE_CSV}")
    return syms


def _load_one(symbol):
    df = read_symbol_ohlcv(symbol, config.S3_SOURCE_FILE_PATH)
    return symbol, df


def load_ohlcv(symbols):
    """Return {symbol: DataFrame(date, open, high, low, close, volume)} clipped
    to [CALCULATION_START_DATE, BACKTEST_END_DATE], plus the list of symbols
    that had no data at all.
    """
    start = pd.Timestamp(config.CALCULATION_START_DATE)
    end = pd.Timestamp(config.BACKTEST_END_DATE) if config.BACKTEST_END_DATE else None

    out, missing = {}, []
    with ThreadPoolExecutor(max_workers=16) as pool:
        for symbol, df in pool.map(_load_one, symbols):
            if df is None or df.empty:
                missing.append(symbol)
                continue
            df = df[df["date"] >= start]
            if end is not None:
                df = df[df["date"] <= end]
            if df.empty:
                missing.append(symbol)
                continue
            out[symbol] = df.reset_index(drop=True)

    print(f"[data] loaded {len(out)}/{len(symbols)} symbols"
          + (f"; missing: {missing}" if missing else ""))
    return out, missing


def build_panels(ohlcv: dict):
    """Wide, date-indexed panels (union of all trading dates, forward-filled
    prices for mark-to-market; volume left as-is / NaN before listing)."""
    frames = {}
    for field in ("open", "high", "low", "close", "volume"):
        wide = pd.DataFrame({s: df.set_index("date")[field] for s, df in ohlcv.items()})
        wide = wide.sort_index()
        frames[field] = wide

    all_dates = frames["close"].index
    return frames, all_dates
