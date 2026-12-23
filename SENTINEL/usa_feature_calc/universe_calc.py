"""Pass A (per-symbol fetch + features) / Pass B (universe stats) /
Pass C (z-score + score/close/turnover pivots) / Pass D (market breadth)
orchestration. Everything this module produces that `strategy/` depends on
is written to S3 under config.S3_FEATURE_PATH -- that's the entire contract
between the two pipelines.
"""
import gc
import logging
import os
import shutil
import tempfile
from concurrent.futures import ThreadPoolExecutor, as_completed

import numpy as np
import pandas as pd

from usa_feature_calc import config, s3_io
from usa_feature_calc.features import compute_symbol_features

log = logging.getLogger("sentinel.feature_calc.universe_calc")

STOCKWISE_COLUMNS = [
    "date", "close", "mom_12_1", "mom_6",
    "above_ma_20", "above_ma_50", "above_ma_200",
    "is_new_high", "is_new_low", "big_move_up", "big_move_down",
    "turnover_ma",
]

BREADTH_COLUMNS = [
    "date", "close", "above_ma_20", "above_ma_50", "above_ma_200",
    "is_new_high", "is_new_low", "big_move_up", "big_move_down",
]


def _price_eligible(close: pd.Series) -> pd.Series:
    """Per-date price filter: True where close falls in [MIN_CLOSE_PRICE,
    MAX_CLOSE_PRICE]. Rows outside the band are excluded from that day's
    universe stats / score / breadth, not dropped for the symbol's whole
    history.
    """
    return (close >= config.MIN_CLOSE_PRICE) & (close <= config.MAX_CLOSE_PRICE)


class StockwiseStore:
    """Where the ~15k per-symbol calculation files live for this run.

    S3 when SAVE_STOCKWISE_FILES_TO_S3 (durable, one network round trip per
    op). Otherwise a local temp dir -- much faster, caller must `cleanup()`
    when the run is done. Purely internal scratch space: strategy/ never
    reads these, only the combined pivots/breadth this module writes out.
    """

    def __init__(self):
        self.to_s3 = config.SAVE_STOCKWISE_FILES_TO_S3
        if self.to_s3:
            self.base = s3_io.join_key(config.S3_FEATURE_PATH, config.SAVE_CALCULATION_OF_EACH_STOCK_FOLDER)
        else:
            self.base = tempfile.mkdtemp(prefix="sentinel_stockwise_")

    def _path(self, symbol):
        if self.to_s3:
            bucket, key = s3_io.parse_s3_uri(config.S3_FEATURE_PATH)
            return f"s3://{bucket}/{s3_io.join_key(key, config.SAVE_CALCULATION_OF_EACH_STOCK_FOLDER, symbol)}.parquet"
        return os.path.join(self.base, f"{symbol}.parquet")

    def write(self, symbol, df):
        path = self._path(symbol)
        if self.to_s3:
            s3_io.save_parquet_to_s3(df, path)
        else:
            df.to_parquet(path, index=False)

    def read(self, symbol, usecols=None):
        path = self._path(symbol)
        if self.to_s3:
            return s3_io.read_parquet_from_s3(path, columns=usecols)
        return pd.read_parquet(path, columns=usecols)

    def symbols(self):
        if self.to_s3:
            raise NotImplementedError("caller must track its own symbol list for S3 stockwise store")
        return [f[:-8] for f in os.listdir(self.base) if f.endswith(".parquet")]

    def cleanup(self):
        if not self.to_s3 and os.path.isdir(self.base):
            shutil.rmtree(self.base, ignore_errors=True)


def load_universe_symbols():
    df = pd.read_csv(config.UNIVERSE_CSV)
    return df[config.UNIVERSE_SYMBOL_COL].dropna().astype(str).unique().tolist()


def _years_needed():
    start_year = pd.Timestamp(config.CALCULATION_START_DATE).year
    end_year = (
        pd.Timestamp(config.CALCULATION_END_DATE).year
        if config.CALCULATION_END_DATE
        else pd.Timestamp.now().year
    )
    return list(range(start_year, end_year + 1))


def _run_pass_a(symbols, available_years, store: StockwiseStore):
    """Fetch + compute features for every symbol with data, write to `store`.
    Returns the list of symbols that were successfully processed.
    """
    wanted_years = set(_years_needed())
    fetch_pool = ThreadPoolExecutor(max_workers=config.PASS_A_YEAR_FETCH_WORKERS)
    processed = []
    log.info("Pass A: fetching + computing features for %d symbols (%d workers)...",
              len(symbols), config.PASS_A_MAX_WORKERS)

    def work(symbol):
        years = available_years.get(symbol, set()) & wanted_years
        if not years:
            return symbol, False
        raw = s3_io.load_symbol_history(
            symbol, years, fetch_pool, config.S3_SOURCE_FILE_PATH,
            config.USE_LOCAL_OHLC_CACHE, config.OHLC_CACHE_DIR,
        )
        if raw is None or raw.empty:
            return symbol, False
        feats = compute_symbol_features(raw)
        del raw
        store.write(symbol, feats[STOCKWISE_COLUMNS])
        del feats
        return symbol, True

    try:
        with ThreadPoolExecutor(max_workers=config.PASS_A_MAX_WORKERS) as pool:
            futures = [pool.submit(work, sym) for sym in symbols]
            for i, fut in enumerate(as_completed(futures), start=1):
                symbol, ok = fut.result()
                if ok:
                    processed.append(symbol)
                if i % config.GC_COLLECT_EVERY_N_SYMBOLS == 0:
                    log.info("Pass A: %d/%d symbols processed (%d succeeded so far)",
                              i, len(symbols), len(processed))
                    gc.collect()
    finally:
        fetch_pool.shutdown(wait=True)

    gc.collect()
    log.info("Pass A done: %d/%d symbols succeeded", len(processed), len(symbols))
    return processed


def _run_pass_b(symbols, store: StockwiseStore):
    """Cross-sectional mean/std of mom_12_1 and mom_6 per date, over symbols
    whose close is within [MIN_CLOSE_PRICE, MAX_CLOSE_PRICE] that day.
    """
    log.info("Pass B: accumulating universe stats for %d symbols...", len(symbols))
    chunks = []
    for i, symbol in enumerate(symbols, start=1):
        part = store.read(symbol, usecols=["date", "close", "mom_12_1", "mom_6"])
        part = part[_price_eligible(part["close"])].drop(columns="close")
        part = part.dropna(subset=["mom_12_1", "mom_6"], how="all")
        if not part.empty:
            chunks.append(part)
        if i % config.GC_COLLECT_EVERY_N_SYMBOLS == 0:
            log.info("Pass B: %d/%d symbols accumulated", i, len(symbols))
            gc.collect()

    long_df = pd.concat(chunks, ignore_index=True)
    del chunks
    stats = long_df.groupby("date").agg(
        n_stocks=("mom_12_1", "count"),
        mom_12_1_mean=("mom_12_1", "mean"),
        mom_12_1_std=("mom_12_1", "std"),
        mom_6_mean=("mom_6", "mean"),
        mom_6_std=("mom_6", "std"),
    ).reset_index().sort_values("date")
    del long_df
    gc.collect()
    log.info("Pass B done: universe stats computed for %d dates", len(stats))
    return stats


def _run_pass_c(symbols, stats: pd.DataFrame, store: StockwiseStore):
    """Z-score each symbol against `stats` and build the wide
    score/close/turnover pivots. Read-only over the stockwise store --
    nothing downstream reads a per-symbol `score` column, so this pass
    never writes back to it.
    """
    stats_idx = stats.set_index("date")
    log.info("Pass C: z-scoring %d symbols (%d workers)...", len(symbols), config.PASS_C_MAX_WORKERS)

    def work(symbol):
        df = store.read(symbol, usecols=["date", "mom_12_1", "mom_6", "close", "turnover_ma"])
        df = df.set_index("date").join(stats_idx, how="left")
        z_12_1 = (df["mom_12_1"] - df["mom_12_1_mean"]) / df["mom_12_1_std"]
        z_6 = (df["mom_6"] - df["mom_6_mean"]) / df["mom_6_std"]
        score = (0.5 * z_12_1 + 0.5 * z_6).astype("float32")
        score = score.where(_price_eligible(df["close"]))

        return symbol, score, df["close"].astype("float32"), df["turnover_ma"].astype("float32")

    score_cols = {}
    close_cols = {}
    turnover_cols = {}
    with ThreadPoolExecutor(max_workers=config.PASS_C_MAX_WORKERS) as pool:
        futures = [pool.submit(work, sym) for sym in symbols]
        for i, fut in enumerate(as_completed(futures), start=1):
            symbol, score, close, turnover = fut.result()
            score_cols[symbol] = score
            close_cols[symbol] = close
            turnover_cols[symbol] = turnover
            if i % config.GC_COLLECT_EVERY_N_SYMBOLS == 0:
                log.info("Pass C: %d/%d symbols scored", i, len(symbols))
                gc.collect()

    log.info("Pass C: building score/close/turnover pivots for %d symbols...", len(score_cols))
    score_pivot = pd.DataFrame(score_cols).T
    close_pivot = pd.DataFrame(close_cols).T
    turnover_pivot = pd.DataFrame(turnover_cols).T
    del score_cols, close_cols, turnover_cols
    gc.collect()
    score_pivot.index.name = "symbol"
    close_pivot.index.name = "symbol"
    turnover_pivot.index.name = "symbol"
    log.info("Pass C done: score_pivot shape=%s", score_pivot.shape)
    return score_pivot, close_pivot, turnover_pivot


def _run_pass_d(symbols, store: StockwiseStore):
    """Market-wide MBE-Z (Master Breadth EMA Z-score) regime signal.

    One streaming pass over the stockwise calc files: only per-date *counts*
    are accumulated (O(dates) memory), never a symbols x dates panel.
    """
    log.info("Pass D: accumulating breadth counts for %d symbols...", len(symbols))
    sums = None
    valid_counts = None
    for i, symbol in enumerate(symbols, start=1):
        part = store.read(symbol, usecols=BREADTH_COLUMNS).set_index("date")
        if part.empty:
            continue
        flags = part.drop(columns="close").where(_price_eligible(part["close"]))
        present = flags.notna()
        contrib = flags.fillna(0.0)
        sums = contrib if sums is None else sums.add(contrib, fill_value=0.0)
        valid_counts = present.astype(int) if valid_counts is None else valid_counts.add(present.astype(int), fill_value=0)
        if i % config.GC_COLLECT_EVERY_N_SYMBOLS == 0:
            log.info("Pass D: %d/%d symbols accumulated", i, len(symbols))
            gc.collect()

    sums = sums.sort_index()
    valid_counts = valid_counts.reindex(sums.index).fillna(0)
    # Each column has its own validity window (above_ma_20 needs 20 days,
    # above_ma_200 / is_new_high / is_new_low need 252) -- a stock that has
    # cleared the 20-day window but not the 200/252-day one must not count
    # toward those longer-window denominators, so every ratio below divides
    # by *its own* column's valid_counts, never a borrowed one.
    n_ma20 = valid_counts["above_ma_20"].replace(0, np.nan)
    n_ma50 = valid_counts["above_ma_50"].replace(0, np.nan)
    n_ma200 = valid_counts["above_ma_200"].replace(0, np.nan)
    n_hl = valid_counts["is_new_high"].replace(0, np.nan)
    n_thrust = valid_counts["big_move_up"].replace(0, np.nan)

    pct_above_20 = sums["above_ma_20"] / n_ma20
    pct_above_50 = sums["above_ma_50"] / n_ma50
    pct_above_200 = sums["above_ma_200"] / n_ma200
    net_new_hl = (sums["is_new_high"] - sums["is_new_low"]) / n_hl
    net_thrust = (sums["big_move_up"] - sums["big_move_down"]) / n_thrust
    # "master" = the 4.5R master ratio, 5-day mean, per the spec.
    master = net_thrust.rolling(config.MASTER_SMOOTH_DAYS, min_periods=1).mean()

    breadth = pd.DataFrame({
        "master": master,
        "pct_above_ma20": pct_above_20,
        "pct_above_ma50": pct_above_50,
        "pct_above_ma200": pct_above_200,
        "net_new_high_low": net_new_hl,
    })

    z_window = config.MBE_ZSCORE_WINDOW_DAYS
    roll_mean = breadth.rolling(z_window, min_periods=z_window).mean()
    roll_std = breadth.rolling(z_window, min_periods=z_window).std()
    component_z = (breadth - roll_mean) / roll_std

    # MBE-z = EMA(span 10) of the average of the rolling z-scores of
    # {master, a20, a50, a200, nnhl} -- z-score each raw component first
    # (so a20/a50/a200's near-full [0,1] range doesn't drown out the much
    # smaller-magnitude nnhl/master ratios), average those z-scores, then
    # smooth. Do not smooth first and z-score the smoothed series -- that's
    # a different signal with different lag.
    avg_z_score = component_z.mean(axis=1)
    mbe_z = avg_z_score.ewm(span=config.MBE_EMA_SPAN, adjust=False).mean()

    result = pd.DataFrame({
        "date": breadth.index,
        "avg_z_score": avg_z_score.values.astype("float32"),
        "mbe_z": mbe_z.values.astype("float32"),
    })
    result["regime"] = np.where(
        result["mbe_z"].isna(), "unknown",
        np.where(result["mbe_z"] < config.MBE_LOWER_BAND, "risk_off", "risk_on"),
    )

    regime_counts = result["regime"].value_counts().to_dict()
    log.info("Pass D done: %d dates, regime counts=%s", len(result), regime_counts)
    gc.collect()
    return result


def run_feature_calc():
    """Pass A -> B -> C -> D. Writes every strategy-facing deliverable to
    S3 under config.S3_FEATURE_PATH and returns nothing -- this pipeline
    has no downstream in-memory consumer, strategy/ reads it back from S3.
    """
    symbols = load_universe_symbols()
    log.info("Loaded %d symbols from %s", len(symbols), config.UNIVERSE_CSV)
    available_years = s3_io.list_available_symbol_years(symbols, config.S3_SOURCE_FILE_PATH, config.LISTING_WORKERS)

    missing = [s for s in symbols if not available_years.get(s)]
    if missing:
        log.warning("%d/%d universe symbols have no data under %s",
                     len(missing), len(symbols), config.S3_SOURCE_FILE_PATH)
    missing_df = pd.DataFrame({config.UNIVERSE_SYMBOL_COL: missing})
    s3_io.save_parquet_to_s3(
        missing_df,
        s3_io.join_key(config.S3_FEATURE_PATH, config.SAVE_COMBINED_CALCULATION_FOLDER, config.MISSING_SYMBOLS_FILENAME),
    )

    store = StockwiseStore()
    try:
        processed = _run_pass_a(symbols, available_years, store)
        gc.collect()

        stats = _run_pass_b(processed, store)
        s3_io.save_parquet_to_s3(
            stats,
            s3_io.join_key(config.S3_FEATURE_PATH, config.SAVE_COMBINED_CALCULATION_FOLDER, config.UNIVERSE_STATS_FILENAME),
        )

        score_pivot, close_pivot, turnover_pivot = _run_pass_c(processed, stats, store)
        s3_io.save_parquet_to_s3(
            score_pivot,
            s3_io.join_key(config.S3_FEATURE_PATH, config.SAVE_COMBINED_CALCULATION_FOLDER, config.SCORE_PIVOT_FILENAME),
            index=True,
        )
        s3_io.save_parquet_to_s3(
            close_pivot,
            s3_io.join_key(config.S3_FEATURE_PATH, config.SAVE_COMBINED_CALCULATION_FOLDER, config.CLOSE_PIVOT_FILENAME),
            index=True,
        )
        s3_io.save_parquet_to_s3(
            turnover_pivot,
            s3_io.join_key(config.S3_FEATURE_PATH, config.SAVE_COMBINED_CALCULATION_FOLDER, config.TURNOVER_PIVOT_FILENAME),
            index=True,
        )

        mbe_breadth = _run_pass_d(processed, store)
        s3_io.save_parquet_to_s3(
            mbe_breadth,
            s3_io.join_key(config.S3_FEATURE_PATH, config.SAVE_COMBINED_CALCULATION_FOLDER, config.MBE_BREADTH_FILENAME),
        )
    finally:
        store.cleanup()

    return processed
