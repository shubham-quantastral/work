import os
import re

import numpy as np
import pandas as pd

import config
from data_loader import (load_constituent_ohlc, load_index_ohlc, load_price_band_excluded,
                         load_universe_symbols)
from ranker import (compute_daily_returns, compute_rs, compute_vol63, cross_sectional_rank,
                    rank_with_missing_as_worst, rolling_avg_rank)
from rs_score import build_close_pivot, build_volume_pivot
from s3_utils import export_to_s3_csv, get_s3_client, split_s3_uri


def universe_tag() -> str:
    """Output-filename tag derived from the universe CSV name + strategy variant."""
    base = os.path.splitext(os.path.basename(config.UNIVERSE_CSV))[0]
    slug = re.sub(r"[^a-z0-9]+", "_", base.lower()).strip("_")
    return f"{slug}_70_30_band"


class Dataset:
    def __init__(self, symbols, close_pivot, index_close, liquidity_mask, entry_mask, vol63, rs, mom_rank,
                 vol_rank, mom_rank_avg, missing_symbols, raw_universe_size):
        self.symbols = symbols
        self.close_pivot = close_pivot
        self.index_close = index_close    # NIFTY close on the same calendar (benchmark + hedge leg)
        self.liquidity_mask = liquidity_mask  # date x symbol bool: in the top-750 liquid universe
        self.entry_mask = entry_mask      # date x symbol bool: may be bought as a NEW entry
        self.vol63 = vol63                # daily (not annualised)
        self.rs = rs
        self.mom_rank = mom_rank          # 1 = highest RS, NaN = no signal
        self.vol_rank = vol_rank          # 1 = lowest vol63, NaN = no signal
        self.mom_rank_avg = mom_rank_avg  # 5d-avg momentum rank (missing counted as worst)
        self.missing_symbols = missing_symbols
        self.raw_universe_size = raw_universe_size


def _clean_closes(close_pivot: pd.DataFrame) -> pd.DataFrame:
    """Non-positive prints are bad data, not prices -- treat them as missing."""
    return close_pivot.where(close_pivot > 0)


def _rebalance_signal_dates(dates: pd.DatetimeIndex) -> pd.DatetimeIndex:
    """The close BEFORE each rebalance day. The backtest rebalances on every
    REBALANCE_EVERY_N_DAYS-th trading day from BACKTEST_START_DATE and acts on yesterday's
    signals, so these are the dates whose data a rebalance actually sees. The same grid is
    extended back before the backtest start so the MBE warm-up has a universe too."""
    first_rebalance = dates.searchsorted(pd.Timestamp(config.BACKTEST_START_DATE))
    positions = np.arange(len(dates))
    on_grid = (positions - (first_rebalance - 1)) % config.REBALANCE_EVERY_N_DAYS == 0
    return dates[on_grid]


def _build_liquidity_mask(close_pivot: pd.DataFrame, volume_pivot: pd.DataFrame,
                          vol63: pd.DataFrame, band_excluded: set[str]) -> pd.DataFrame:
    """Point-in-time liquid universe (date x symbol bool), per NSE Momentum final-strategy PDF
    Section 1, with a price-band filter and a volatility pre-filter: first drop the names in
    `band_excluded` (NSE price band in PRICE_BAND_EXCLUDE), then keep the
    VOLATILITY_PREFILTER_SIZE names with the highest vol63, then among those the top
    LIQUID_UNIVERSE_SIZE by
    turnover_i = close_i x mean(volume_i over LIQUIDITY_LOOKBACK_DAYS); re-picked on every
    rebalance (from the close before the rebalance day) and held fixed until the next one.

    Only trailing data is used (a stock needs full trailing vol and volume windows to qualify), so
    membership reflects what was knowable on each reconstitution date."""
    band_ok = ~vol63.columns.isin(list(band_excluded))
    vol_rank = (vol63.loc[:, band_ok].rank(axis=1, ascending=False, method="first")
                .reindex(columns=vol63.columns))
    high_vol = vol_rank <= config.VOLATILITY_PREFILTER_SIZE

    rolling_avg_volume = volume_pivot.rolling(
        window=config.LIQUIDITY_LOOKBACK_DAYS, min_periods=config.LIQUIDITY_LOOKBACK_DAYS
    ).mean()
    turnover = (close_pivot * rolling_avg_volume).where(high_vol)
    rank = turnover.rank(axis=1, ascending=False, method="first")
    daily_top = rank <= config.LIQUID_UNIVERSE_SIZE

    reconstitution_dates = _rebalance_signal_dates(daily_top.index)
    mask = daily_top.loc[reconstitution_dates].reindex(daily_top.index, method="ffill")
    mask = mask.fillna(False).astype(bool)

    avg_liquid = mask.sum(axis=1).replace(0, pd.NA).mean()
    print(f"[dataset] Liquid universe: top {config.LIQUID_UNIVERSE_SIZE} by close x mean "
          f"{config.LIQUIDITY_LOOKBACK_DAYS}d volume, out of the {config.VOLATILITY_PREFILTER_SIZE} highest-vol63 "
          f"of {close_pivot.shape[1]} symbols, re-picked every rebalance "
          f"({config.REBALANCE_EVERY_N_DAYS} trading days; avg {avg_liquid:.0f} members/day once warmed up)")
    return mask


def _save_missing_symbols_report(missing_symbols: list[str]) -> None:
    if not missing_symbols:
        return
    df = pd.DataFrame({"symbol": missing_symbols})

    if config.SAVE_FILE_LOCALLY:
        os.makedirs(config.LOCAL_OUTPUT_FOLDER, exist_ok=True)
        local_path = os.path.join(config.LOCAL_OUTPUT_FOLDER, config.MISSING_SYMBOLS_FILENAME)
        df.to_csv(local_path, index=False)
        print(f"[dataset] Saved locally: {local_path}")

    s3_client = get_s3_client()
    bucket, prefix = split_s3_uri(config.S3_PATH_TO_SAVE)
    key = f"{prefix.rstrip('/')}/{config.MISSING_SYMBOLS_FILENAME}"
    export_to_s3_csv(s3_client, bucket, df, key)


def load_dataset() -> Dataset:
    """Single pipeline shared by the RS export and the backtest:
    universe -> close pivot -> vol63 -> drop price band 2/5 -> top-1500 by vol63
    -> top-750 by turnover (liquid universe) -> RS / ranks (within the liquid universe)."""
    print("[dataset] Loading universe symbols ...")
    symbols = load_universe_symbols()

    print("[dataset] Loading index OHLC (trading calendar, benchmark, hedge leg) ...")
    index_ohlc = load_index_ohlc()
    index_dates = pd.DatetimeIndex(sorted(index_ohlc["date"].unique()))
    index_close = index_ohlc.set_index("date")["close"].reindex(index_dates).ffill()

    print("[dataset] Loading constituent OHLC ...")
    constituent_ohlc, missing_symbols = load_constituent_ohlc(symbols)
    _save_missing_symbols_report(missing_symbols)

    print("[dataset] Building close/volume pivots (date x symbol) ...")
    close_pivot = _clean_closes(build_close_pivot(constituent_ohlc, index_dates))
    volume_pivot = build_volume_pivot(constituent_ohlc, index_dates)

    print("[dataset] Computing vol63 ...")
    daily_returns = compute_daily_returns(close_pivot)
    vol63 = compute_vol63(daily_returns)

    print("[dataset] Building point-in-time liquid universe ...")
    band_excluded = load_price_band_excluded()
    liquidity_mask = _build_liquidity_mask(close_pivot, volume_pivot, vol63, band_excluded)

    print("[dataset] Computing RS, momentum / low-vol ranks ...")
    # Signals exist only inside the liquid universe: a name outside it gets no rank, so it can't be
    # bought, and a held name that drops out decays out through the hold-band as "missing = worst".
    rs = compute_rs(close_pivot, vol63).where(liquidity_mask)
    vol63 = vol63.where(rs.notna())  # rank both factors on the same set of names
    mom_rank = cross_sectional_rank(rs, ascending=False)
    vol_rank = cross_sectional_rank(vol63, ascending=True)
    mom_rank_avg = rolling_avg_rank(rank_with_missing_as_worst(mom_rank))

    entry_mask = rs.notna()

    return Dataset(symbols=list(close_pivot.columns), close_pivot=close_pivot, index_close=index_close,
                   liquidity_mask=liquidity_mask, entry_mask=entry_mask, vol63=vol63, rs=rs,
                   mom_rank=mom_rank, vol_rank=vol_rank, mom_rank_avg=mom_rank_avg,
                   missing_symbols=missing_symbols, raw_universe_size=len(symbols))
