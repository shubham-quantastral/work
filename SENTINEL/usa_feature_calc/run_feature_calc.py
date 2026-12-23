"""CLI entrypoint: fetch OHLC, compute per-symbol features (momentum, MA
flags, new-high/low, big-move, turnover), score the universe, and compute
market breadth (MBE-Z) -- Pass A -> B -> C -> D.

Every deliverable lands on S3 under usa_feature_calc.config.S3_FEATURE_PATH;
nothing is written to local disk except (optionally) the OHLC input cache
and, when SAVE_STOCKWISE_FILES_TO_S3 is False, the scratch per-symbol calc
files, which are removed before this process exits.

This is the entire contract with strategy/: it reads these S3 outputs and
never talks to the raw OHLC source or the per-symbol scratch files itself.
"""
import logging
import os
import sys
import time

# Allow `python3 run_feature_calc.py` to work when run directly from inside
# usa_feature_calc/ -- put its parent on sys.path so the package resolves
# regardless of invocation style (`python3 run_feature_calc.py` or
# `python3 -m usa_feature_calc.run_feature_calc`).
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from usa_feature_calc import config
from usa_feature_calc.universe_calc import run_feature_calc

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s [%(name)s] %(message)s")
log = logging.getLogger("sentinel.feature_calc.run")


def main():
    t0 = time.time()
    log.info("Feature calc: Pass A/B/C/D starting, output -> %s", config.S3_FEATURE_PATH)
    processed_symbols = run_feature_calc()
    log.info("Feature calc done: %d symbols processed (%.1fs)", len(processed_symbols), time.time() - t0)


if __name__ == "__main__":
    main()
