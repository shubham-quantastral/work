"""Standalone utility -- NOT part of the feature_calc pipeline, nothing
under `usa_feature_calc/` imports or calls this.

Scans every symbol that exists under config.S3_SOURCE_FILE_PATH (not just
the symbols in UNIVERSE_CSV), fetches each one's full history, and writes a
local CSV of the symbols whose close price was > `--floor` (default 1.0) on
every single day of its available history.

Usage:
    python3 find_symbols_above_price_floor.py
    python3 find_symbols_above_price_floor.py --floor 1.0 --output symbols_above_1.csv
    python3 find_symbols_above_price_floor.py --limit 200   # smoke-test on the first 200 symbols found
"""
import argparse
import csv
import gc
import logging
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from usa_feature_calc import config, s3_io

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s [%(name)s] %(message)s")
log = logging.getLogger("sentinel.find_symbols_above_price_floor")

DEFAULT_PRICE_FLOOR = 0.5
DEFAULT_OUTPUT_CSV = os.path.join(os.path.dirname(os.path.abspath(__file__)), "symbols_above_price_floor.csv")

# Same key convention as s3_io.list_available_symbol_years: "{symbol}.{year}.parquet.gz"
_KEY_RE = re.compile(r"([^/]+)\.(\d{4})\.parquet\.gz$")
_LEADING_CHARS = list("abcdefghijklmnopqrstuvwxyz0123456789")


def discover_all_symbols(source_path, listing_workers):
    """Return {symbol: set(years)} for *every* symbol found under
    `source_path`, with no pre-known symbol list (unlike
    s3_io.list_available_symbol_years, which only looks for symbols you
    already know about). Partitions the listing by leading character so it
    can run across `listing_workers` threads, same trick as that function.
    """
    bucket, base_key = s3_io.parse_s3_uri(source_path)
    log.info("Listing every object under %s across %d leading-character groups (%d workers)...",
              source_path, len(_LEADING_CHARS), listing_workers)

    def list_group(chars):
        client = s3_io.get_client()
        local = {}
        paginator = client.get_paginator("list_objects_v2")
        for ch in chars:
            for page in paginator.paginate(Bucket=bucket, Prefix=s3_io.join_key(base_key, ch)):
                for obj in page.get("Contents", []):
                    m = _KEY_RE.search(obj["Key"])
                    if not m:
                        continue
                    sym, year = m.group(1), int(m.group(2))
                    local.setdefault(sym, set()).add(year)
        return local

    n_workers = max(1, min(listing_workers, len(_LEADING_CHARS)))
    groups = [_LEADING_CHARS[i::n_workers] for i in range(n_workers)]
    found = {}
    with ThreadPoolExecutor(max_workers=n_workers) as pool:
        futures = [pool.submit(list_group, g) for g in groups if g]
        for i, fut in enumerate(as_completed(futures), start=1):
            for sym, years in fut.result().items():
                found.setdefault(sym, set()).update(years)
            log.info("Listing: %d/%d worker groups done", i, len(futures))

    log.info("Listing done: %d distinct symbols found under %s", len(found), source_path)
    return found


def _symbol_always_above_floor(symbol, years, fetch_pool, floor):
    """True/False/None (None = no usable close data at all)."""
    df = s3_io.load_symbol_history(symbol, years, fetch_pool, config.S3_SOURCE_FILE_PATH)
    if df is None or df.empty or "close" not in df.columns:
        return symbol, None
    close = df["close"].astype("float64").dropna()
    if close.empty:
        return symbol, None
    return symbol, bool((close > floor).all())


def find_symbols(floor, limit=None):
    symbol_years = discover_all_symbols(config.S3_SOURCE_FILE_PATH, config.LISTING_WORKERS)
    symbols = sorted(symbol_years)
    if limit:
        symbols = symbols[:limit]
    log.info("Checking %d symbols for close > %.4f on every day of their history...", len(symbols), floor)

    passed, no_data, checked = [], 0, 0
    fetch_pool = ThreadPoolExecutor(max_workers=config.PASS_A_YEAR_FETCH_WORKERS)
    try:
        with ThreadPoolExecutor(max_workers=config.PASS_A_MAX_WORKERS) as pool:
            futures = {
                pool.submit(_symbol_always_above_floor, sym, symbol_years[sym], fetch_pool, floor): sym
                for sym in symbols
            }
            for i, fut in enumerate(as_completed(futures), start=1):
                sym, ok = fut.result()
                checked += 1
                if ok is None:
                    no_data += 1
                elif ok:
                    passed.append(sym)
                if i % config.GC_COLLECT_EVERY_N_SYMBOLS == 0:
                    log.info("%d/%d symbols checked (%d passing, %d with no usable data so far)",
                              i, len(symbols), len(passed), no_data)
                    gc.collect()
    finally:
        fetch_pool.shutdown(wait=True)

    passed.sort()
    log.info("Checked %d symbols: %d always closed > %.4f, %d had no usable close data",
              checked, len(passed), floor, no_data)
    return passed


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--floor", type=float, default=DEFAULT_PRICE_FLOOR,
                         help=f"minimum close price required on every day (default {DEFAULT_PRICE_FLOOR})")
    parser.add_argument("--output", default=DEFAULT_OUTPUT_CSV, help="path to write the output CSV")
    parser.add_argument("--limit", type=int, default=None,
                         help="only check the first N symbols found -- for a quick smoke test")
    args = parser.parse_args()

    t0 = time.time()
    passed = find_symbols(args.floor, args.limit)

    with open(args.output, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow([config.UNIVERSE_SYMBOL_COL])
        for sym in passed:
            writer.writerow([sym])

    log.info("Done in %.1fs: wrote %d symbols to %s", time.time() - t0, len(passed), args.output)


if __name__ == "__main__":
    main()
