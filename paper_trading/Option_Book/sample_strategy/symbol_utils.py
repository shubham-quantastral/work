"""
Utilities for building subscription lists from the Kite instruments universe.

All helpers return lists of (tradingsymbol, symbol_type) tuples that can be
passed directly to SampleStrategy.subscribe().
"""

from __future__ import annotations

from functools import lru_cache
from io import BytesIO
from typing import Iterable, Optional

import boto3
import pandas as pd

from sample_strategy import config_sample as cfg


Subscription = tuple[str, str]


def _normalize(value: object) -> str:
    if pd.isna(value):
        return ""
    return str(value).strip().upper()


def _find_column(df: pd.DataFrame, candidates: Iterable[str]) -> str:
    lookup = {column.lower(): column for column in df.columns}
    for candidate in candidates:
        found = lookup.get(candidate.lower())
        if found:
            return found
    raise ValueError(
        "Could not find expected column. Tried: "
        + ", ".join(candidates)
        + f". Available columns: {list(df.columns)}"
    )


def _optional_column(df: pd.DataFrame, candidates: Iterable[str]) -> Optional[str]:
    try:
        return _find_column(df, candidates)
    except ValueError:
        return None


def _parse_s3_uri(uri: str) -> tuple[str, str]:
    if not uri.startswith("s3://"):
        raise ValueError(f"Expected an s3:// URI, got: {uri}")
    without_scheme = uri[len("s3://") :]
    bucket, _, key = without_scheme.partition("/")
    if not bucket or not key:
        raise ValueError(f"Invalid S3 URI: {uri}")
    return bucket, key


@lru_cache(maxsize=1)
def load_instruments() -> pd.DataFrame:
    """
    Load the Kite instruments parquet from S3 and cache it for this process.

    The sample framework never stores or logs AWS credentials. S3 access uses
    the configured local AWS profile, defaulting to "shubham".
    """
    s3_uri = getattr(cfg, "INSTRUMENTS_S3_URI")
    profile_name = getattr(cfg, "AWS_PROFILE_NAME", "shubham")
    try:
        bucket, key = _parse_s3_uri(s3_uri)
        session = boto3.Session(profile_name=profile_name)
        s3 = session.client("s3")
        response = s3.get_object(Bucket=bucket, Key=key)
        raw = response["Body"].read()
        return pd.read_parquet(BytesIO(raw))
    except Exception as exc:
        raise RuntimeError(
            f"Unable to load instruments from {s3_uri} using AWS profile "
            f"{profile_name!r}: {exc}"
        ) from exc


def _validate_count(items: list[Subscription], max_symbols: int = cfg.MAX_SYMBOLS) -> list[Subscription]:
    if len(items) > max_symbols:
        raise ValueError(
            f"Subscription contains {len(items)} symbols, which exceeds MAX_SYMBOLS={max_symbols}."
        )
    return items


def _dedupe(items: Iterable[Subscription]) -> list[Subscription]:
    seen: set[Subscription] = set()
    result: list[Subscription] = []
    for symbol, symbol_type in items:
        item = (symbol.strip().upper(), symbol_type.strip().upper())
        if item not in seen:
            seen.add(item)
            result.append(item)
    return result


def get_stock_list(
    symbols: Iterable[str],
    exchange: str = "NSE",
    max_symbols: int = cfg.MAX_SYMBOLS,
) -> list[Subscription]:
    """
    Build subscriptions for a list of NSE/BSE equity symbols.

    Example:
        get_stock_list(["RELIANCE", "INFY"], exchange="NSE")
    """
    requested = [_normalize(symbol) for symbol in symbols if _normalize(symbol)]
    if not requested:
        return []

    df = load_instruments()
    trading_symbol_col = _find_column(df, ["tradingsymbol", "trading_symbol", "symbol"])
    exchange_col = _find_column(df, ["exchange"])
    instrument_type_col = _optional_column(df, ["instrument_type", "instrumenttype"])

    mask = df[trading_symbol_col].map(_normalize).isin(requested)
    mask &= df[exchange_col].map(_normalize).eq(exchange.upper())
    if instrument_type_col:
        mask &= df[instrument_type_col].map(_normalize).isin(["EQ", ""])

    found = _dedupe((symbol, "EQ") for symbol in df.loc[mask, trading_symbol_col].astype(str))
    found_symbols = {symbol for symbol, _ in found}
    missing = [symbol for symbol in requested if symbol not in found_symbols]
    if missing:
        raise ValueError(f"Could not find equity symbols on {exchange.upper()}: {missing}")

    return _validate_count(found, max_symbols=max_symbols)


def get_options_chain(
    underlying: str,
    expiry: str,
    strike_from: float,
    strike_to: float,
    option_type: Optional[str] = None,
    exchange: str = "NFO",
    max_symbols: int = cfg.MAX_SYMBOLS,
) -> list[Subscription]:
    """
    Get CE/PE option contracts for an underlying, expiry, and strike range.

    option_type can be "CE", "PE", or None for both.
    """
    underlying_key = _normalize(underlying)
    option_types = ["CE", "PE"] if option_type is None else [_normalize(option_type)]
    invalid = [item for item in option_types if item not in ("CE", "PE")]
    if invalid:
        raise ValueError(f"option_type must be CE, PE, or None. Got: {option_type}")

    low, high = sorted((float(strike_from), float(strike_to)))
    df = load_instruments()
    trading_symbol_col = _find_column(df, ["tradingsymbol", "trading_symbol", "symbol"])
    exchange_col = _find_column(df, ["exchange"])
    instrument_type_col = _find_column(df, ["instrument_type", "instrumenttype"])
    strike_col = _find_column(df, ["strike"])
    expiry_col = _find_column(df, ["expiry", "expiry_date"])
    name_col = _optional_column(df, ["name", "underlying", "underlying_symbol"])

    mask = df[exchange_col].map(_normalize).eq(exchange.upper())
    mask &= df[instrument_type_col].map(_normalize).isin(option_types)
    mask &= pd.to_numeric(df[strike_col], errors="coerce").between(low, high)
    mask &= pd.to_datetime(df[expiry_col], errors="coerce").dt.strftime("%Y-%m-%d").eq(
        pd.to_datetime(expiry).strftime("%Y-%m-%d")
    )

    if name_col:
        mask &= df[name_col].map(_normalize).eq(underlying_key)
    else:
        mask &= df[trading_symbol_col].map(_normalize).str.startswith(underlying_key)

    items = _dedupe(
        (row[trading_symbol_col], row[instrument_type_col])
        for _, row in df.loc[mask].iterrows()
    )
    if not items:
        raise ValueError(
            f"No options found for {underlying_key} expiry={expiry} strikes={low}-{high} "
            f"type={option_types} exchange={exchange.upper()}"
        )

    return _validate_count(items, max_symbols=max_symbols)


def get_future(
    underlying: str,
    expiry: str,
    exchange: str = "NFO",
    max_symbols: int = cfg.MAX_SYMBOLS,
) -> list[Subscription]:
    """
    Get the future contract for an underlying and expiry.
    """
    underlying_key = _normalize(underlying)
    df = load_instruments()
    trading_symbol_col = _find_column(df, ["tradingsymbol", "trading_symbol", "symbol"])
    exchange_col = _find_column(df, ["exchange"])
    instrument_type_col = _find_column(df, ["instrument_type", "instrumenttype"])
    expiry_col = _find_column(df, ["expiry", "expiry_date"])
    name_col = _optional_column(df, ["name", "underlying", "underlying_symbol"])

    mask = df[exchange_col].map(_normalize).eq(exchange.upper())
    mask &= df[instrument_type_col].map(_normalize).eq("FUT")
    mask &= pd.to_datetime(df[expiry_col], errors="coerce").dt.strftime("%Y-%m-%d").eq(
        pd.to_datetime(expiry).strftime("%Y-%m-%d")
    )

    if name_col:
        mask &= df[name_col].map(_normalize).eq(underlying_key)
    else:
        mask &= df[trading_symbol_col].map(_normalize).str.startswith(underlying_key)

    items = _dedupe((symbol, "FUT") for symbol in df.loc[mask, trading_symbol_col].astype(str))
    if not items:
        raise ValueError(f"No future found for {underlying_key} expiry={expiry} exchange={exchange.upper()}")

    return _validate_count(items, max_symbols=max_symbols)


def get_latest_future(
    underlying: str,
    exchange: str = "NFO",
    max_symbols: int = cfg.MAX_SYMBOLS,
) -> list[Subscription]:
    """
    Get the nearest non-expired future for an underlying.

    For commodities, call with exchange="MCX".
    """
    underlying_key = _normalize(underlying)
    df = load_instruments()
    trading_symbol_col = _find_column(df, ["tradingsymbol", "trading_symbol", "symbol"])
    exchange_col = _find_column(df, ["exchange"])
    instrument_type_col = _find_column(df, ["instrument_type", "instrumenttype"])
    expiry_col = _find_column(df, ["expiry", "expiry_date"])
    name_col = _optional_column(df, ["name", "underlying", "underlying_symbol"])

    expiry_dates = pd.to_datetime(df[expiry_col], errors="coerce")
    today = pd.Timestamp.today().normalize()

    mask = df[exchange_col].map(_normalize).eq(exchange.upper())
    mask &= df[instrument_type_col].map(_normalize).eq("FUT")
    mask &= expiry_dates.notna()
    mask &= expiry_dates.dt.normalize().ge(today)

    if name_col:
        mask &= df[name_col].map(_normalize).eq(underlying_key)
    else:
        mask &= df[trading_symbol_col].map(_normalize).str.startswith(underlying_key)

    matches = df.loc[mask].copy()
    if matches.empty:
        raise ValueError(f"No active future found for {underlying_key} on {exchange.upper()}")

    matches["_parsed_expiry"] = pd.to_datetime(matches[expiry_col], errors="coerce")
    latest = matches.sort_values(["_parsed_expiry", trading_symbol_col]).iloc[0]
    return _validate_count(
        [(str(latest[trading_symbol_col]).strip().upper(), "FUT")],
        max_symbols=max_symbols,
    )


def get_all_futures(
    underlying: str,
    exchange: str = "NFO",
    max_symbols: int = cfg.MAX_SYMBOLS,
) -> list[Subscription]:
    """
    Get all future expiries for an underlying.
    """
    underlying_key = _normalize(underlying)
    df = load_instruments()
    trading_symbol_col = _find_column(df, ["tradingsymbol", "trading_symbol", "symbol"])
    exchange_col = _find_column(df, ["exchange"])
    instrument_type_col = _find_column(df, ["instrument_type", "instrumenttype"])
    name_col = _optional_column(df, ["name", "underlying", "underlying_symbol"])

    mask = df[exchange_col].map(_normalize).eq(exchange.upper())
    mask &= df[instrument_type_col].map(_normalize).eq("FUT")

    if name_col:
        mask &= df[name_col].map(_normalize).eq(underlying_key)
    else:
        mask &= df[trading_symbol_col].map(_normalize).str.startswith(underlying_key)

    items = _dedupe((symbol, "FUT") for symbol in df.loc[mask, trading_symbol_col].astype(str))
    if not items:
        raise ValueError(f"No futures found for {underlying_key} on {exchange.upper()}")

    return _validate_count(items, max_symbols=max_symbols)

