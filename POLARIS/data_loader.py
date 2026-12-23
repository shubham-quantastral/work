import posixpath
from datetime import datetime

import pandas as pd

import config
from s3_utils import get_s3_client, read_table_from_s3, split_s3_uri


def base_symbol(symbol: str) -> str:
    """Company-level symbol: strips an NSE series suffix (-BE / -EQ / -BZ)."""
    for suffix in config.SERIES_SUFFIXES:
        if symbol.endswith(suffix):
            return symbol[: -len(suffix)]
    return symbol


def load_universe_symbols() -> list[str]:
    """Symbol column of the local universe CSV (config.UNIVERSE_CSV), INCLUDING series variants
    (-BE/-EQ/-BZ) -- they are spliced into one line per company in load_constituent_ohlc."""
    df = pd.read_csv(config.UNIVERSE_CSV)
    df.columns = [c.strip() for c in df.columns]

    symbols = df[config.UNIVERSE_SYMBOL_COL].dropna().astype(str).str.strip().unique().tolist()
    if config.EXCLUDE_SME:
        n_before = len(symbols)
        symbols = [s for s in symbols if not s.endswith(config.SME_SUFFIXES)]
        print(f"[data_loader] Dropped {n_before - len(symbols)} SME symbols {config.SME_SUFFIXES}")
    companies = {base_symbol(s) for s in symbols}

    print(f"[data_loader] {len(symbols)} symbols loaded from {config.UNIVERSE_CSV} "
          f"({len(companies)} companies after collapsing {config.SERIES_SUFFIXES} series)")
    return symbols


def load_constituent_ohlc(symbols: list[str]) -> tuple[pd.DataFrame, list[str]]:
    """Daily close+volume per COMPANY from S3_SOURCE_BACK_UP_FILE_PATH, from START_DATE onward.

    NSE series duplicates are collapsed: every variant is mapped to its base symbol and, on any
    date where more than one series printed, the plain symbol's row wins (else the first variant
    by name). So a name that spent time in the T2T (-BE) segment keeps one continuous history
    instead of appearing twice. Returns (ohlc_df, missing_symbols)."""
    df = pd.read_parquet(
        config.S3_SOURCE_BACK_UP_FILE_PATH,
        engine="pyarrow",
        filters=[("underlying", "in", symbols), ("exchange", "==", "NSE")],
    )
    df.columns = df.columns.str.lower()
    df = df.rename(columns={"underlying": "raw_symbol"})
    df["date"] = pd.to_datetime(df["date"]).dt.tz_localize(None)
    df = df[df["date"] >= pd.Timestamp(config.START_DATE)]

    found_symbols = set(df["raw_symbol"].unique())
    missing_symbols = sorted(set(symbols) - found_symbols)

    df = df.sort_values(["raw_symbol", "date"], kind="stable").drop_duplicates(
        subset=["raw_symbol", "date"], keep="last")
    df["symbol"] = df["raw_symbol"].map(base_symbol)
    df["is_variant"] = df["symbol"] != df["raw_symbol"]
    df = (df.sort_values(["symbol", "date", "is_variant", "raw_symbol"])
            .drop_duplicates(subset=["symbol", "date"], keep="first"))

    print(f"[data_loader] Loaded constituent OHLC: {df['raw_symbol'].nunique()} series -> "
          f"{df['symbol'].nunique()} companies, {len(df)} rows")
    if missing_symbols:
        print(f"[data_loader] {len(missing_symbols)} symbol(s) not found in backup source")

    return df[["date", "symbol", "close", "volume"]], missing_symbols


def load_price_band_excluded() -> set[str]:
    """Company symbols whose NSE price band is in PRICE_BAND_EXCLUDE, from the newest daily band
    file under PRICE_BAND_S3_PREFIX. "Newest" is the date in the filename (PRICE_BAND_FILENAME_FORMAT),
    not the S3 upload time -- files can be uploaded in bulk / out of order."""
    if not config.PRICE_BAND_FILTER_ENABLED:
        return set()

    client = get_s3_client()
    bucket, prefix = split_s3_uri(config.PRICE_BAND_S3_PREFIX)
    latest_key, latest_date = None, None
    for page in client.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
        for obj in page.get("Contents", []):
            try:
                file_date = datetime.strptime(posixpath.basename(obj["Key"]), config.PRICE_BAND_FILENAME_FORMAT)
            except ValueError:
                continue  # logs / anything not matching the daily file name
            if latest_date is None or file_date > latest_date:
                latest_key, latest_date = obj["Key"], file_date
    if latest_key is None:
        raise FileNotFoundError(f"No price-band file matching {config.PRICE_BAND_FILENAME_FORMAT!r} "
                                f"under {config.PRICE_BAND_S3_PREFIX}")

    df = read_table_from_s3(client, bucket, latest_key)
    df.columns = [c.strip() for c in df.columns]
    band = pd.to_numeric(df[config.PRICE_BAND_COL], errors="coerce")  # "No Band" -> NaN, never excluded
    symbols = df.loc[band.isin(config.PRICE_BAND_EXCLUDE), config.PRICE_BAND_SYMBOL_COL]
    excluded = {base_symbol(s) for s in symbols.dropna().astype(str).str.strip()}

    print(f"[data_loader] Price-band file s3://{bucket}/{latest_key}: {len(excluded)} companies in "
          f"band {config.PRICE_BAND_EXCLUDE} excluded from the rebalance universe")
    return excluded


def load_index_ohlc() -> pd.DataFrame:
    """Daily close for INDEX_NAME_IN_IDX from S3_SOURCE_FILE_PATH, from START_DATE onward."""
    df = pd.read_parquet(
        config.S3_SOURCE_FILE_PATH,
        engine="pyarrow",
        filters=[("SYMBOL", "==", config.INDEX_NAME_IN_IDX)],
    )
    df.columns = df.columns.str.lower()
    df = df.rename(columns={"date_yymmdd": "date"})
    df["date"] = pd.to_datetime(df["date"], utc=True).dt.tz_localize(None)
    df = df[df["date"] >= pd.Timestamp(config.START_DATE)]

    df = df.sort_values("date").drop_duplicates(subset=["date"], keep="last")
    print(f"[data_loader] Loaded index OHLC for '{config.INDEX_NAME_IN_IDX}': {len(df)} rows")
    return df[["date", "close"]]
