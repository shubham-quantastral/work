import csv
import lzma
import struct
import sys
import time
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta

import requests

SYMBOL = "XAUUSD"
PRICE_SCALE = 1000.0  # confirmed empirically against known gold price levels
RECORD_FMT = "!IIIIIf"  # time_offset_sec, open_raw, close_raw, low_raw, high_raw, volume(millions)
RECORD_SIZE = struct.calcsize(RECORD_FMT)
URL_TEMPLATE = "http://datafeed.dukascopy.com/datafeed/{symbol}/{year}/{month:02d}/{day:02d}/BID_candles_min_1.bi5"

END = date.today() - timedelta(days=1)
START = END - timedelta(days=4 * 365)
OUT_PATH = "/home/shubham/quant_work/own/us_gold/XAUUSD_1min_4y.csv"
LOG_PATH = "/home/shubham/quant_work/own/us_gold/fetch_xauusd_1min.log"

MAX_WORKERS = 4
MAX_RETRIES = 6
BASE_BACKOFF = 5.0

_log_lock = threading.Lock()


def log(msg):
    line = f"{datetime.now().isoformat(timespec='seconds')} {msg}"
    with _log_lock:
        print(line, flush=True)
        with open(LOG_PATH, "a") as f:
            f.write(line + "\n")


def daterange(start, end):
    d = start
    while d <= end:
        if d.weekday() != 5:  # skip Saturday, no market data
            yield d
        d += timedelta(days=1)


def fetch_day(session, day):
    url = URL_TEMPLATE.format(symbol=SYMBOL, year=day.year, month=day.month - 1, day=day.day)
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            r = session.get(url, timeout=20)
        except requests.RequestException as e:
            wait = BASE_BACKOFF * attempt
            log(f"{day} network error {e}, retry {attempt}/{MAX_RETRIES} in {wait:.0f}s")
            time.sleep(wait)
            continue

        if r.status_code == 200:
            if len(r.content) == 0:
                return []
            try:
                raw = lzma.decompress(r.content)
            except lzma.LZMAError:
                return []
            rows = []
            day_start = datetime(day.year, day.month, day.day)
            n = len(raw) // RECORD_SIZE
            for i in range(n):
                off = i * RECORD_SIZE
                t_off, o_raw, c_raw, l_raw, h_raw, vol_m = struct.unpack_from(RECORD_FMT, raw, off)
                ts = day_start + timedelta(seconds=t_off)
                rows.append((
                    ts,
                    o_raw / PRICE_SCALE,
                    h_raw / PRICE_SCALE,
                    l_raw / PRICE_SCALE,
                    c_raw / PRICE_SCALE,
                    round(vol_m * 1_000_000),
                ))
            return rows

        if r.status_code == 429:
            wait = BASE_BACKOFF * attempt
            log(f"{day} rate limited (429), retry {attempt}/{MAX_RETRIES} in {wait:.0f}s")
            time.sleep(wait)
            continue

        if r.status_code == 404:
            return []

        wait = BASE_BACKOFF * attempt
        log(f"{day} HTTP {r.status_code}, retry {attempt}/{MAX_RETRIES} in {wait:.0f}s")
        time.sleep(wait)

    log(f"{day} FAILED after {MAX_RETRIES} attempts, skipping")
    return []


def main():
    days = list(daterange(START, END))
    total = len(days)
    log(f"Fetching {SYMBOL} 1m candles for {START} .. {END} ({total} days)")

    results = {}
    done = 0
    session = requests.Session()

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as ex:
        futures = {ex.submit(fetch_day, session, d): d for d in days}
        for fut in as_completed(futures):
            d = futures[fut]
            try:
                results[d] = fut.result()
            except Exception as e:
                log(f"{d} unexpected error: {e}")
                results[d] = []
            done += 1
            if done % 50 == 0 or done == total:
                log(f"Progress: {done}/{total} days fetched")

    row_count = 0
    with open(OUT_PATH, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["time", "open", "high", "low", "close", "volume"])
        for d in sorted(results.keys()):
            for ts, o, h, l, c, v in results[d]:
                w.writerow([ts.strftime("%Y-%m-%d %H:%M:%S"), f"{o:.3f}", f"{h:.3f}", f"{l:.3f}", f"{c:.3f}", v])
                row_count += 1

    log(f"Done. Wrote {row_count} rows to {OUT_PATH}")


if __name__ == "__main__":
    main()
