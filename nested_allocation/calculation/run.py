"""
Main runner:
    Step 1 → stock_calculations.py → per-stock CSV files + intermediate files
    Step 2 → allocation_calculation.py → allocation_summary.csv + cap_allocation.csv

Usage:
    python run.py
"""

import time
import stock_calculations
import allocation_calculation


def main():
    start = time.time()

    print("=" * 60)
    print("STEP 1: Stock-level calculations")
    print("=" * 60)
    stock_calculations.main()

    print()
    print("=" * 60)
    print("STEP 2: Allocation calculations")
    print("=" * 60)
    allocation_calculation.main()

    elapsed = time.time() - start
    print()
    print(f"Total time: {elapsed:.1f} seconds")
    print("Done.")


if __name__ == "__main__":
    main()
