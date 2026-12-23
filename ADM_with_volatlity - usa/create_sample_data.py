"""
Script to create sample data files for testing the backtest system
This helps you understand the expected data format
"""

import pandas as pd
import numpy as np
from datetime import datetime, timedelta
from pathlib import Path

def create_sample_stock_data(stock_name: str, start_date: str, end_date: str,
                             base_price: float = 100) -> pd.DataFrame:
    """Create sample OHLC data with rankings"""

    dates = pd.date_range(start=start_date, end=end_date, freq='B')  # Business days

    data = []
    current_price = base_price

    for date in dates:
        # Simulate random price movement
        change_pct = np.random.randn() * 0.02  # 2% daily volatility
        current_price *= (1 + change_pct)

        # Generate OHLC
        open_price = current_price * (1 + np.random.randn() * 0.005)
        high_price = max(open_price, current_price) * (1 + abs(np.random.randn()) * 0.01)
        low_price = min(open_price, current_price) * (1 - abs(np.random.randn()) * 0.01)
        close_price = current_price

        # Generate rankings (higher is better)
        final_ranking = np.random.uniform(50, 100)
        zscore_ranking = (final_ranking - 75) / 10  # Normalize to z-score

        data.append({
            'date': date,
            'open': round(open_price, 2),
            'high': round(high_price, 2),
            'low': round(low_price, 2),
            'close': round(close_price, 2),
            'final_ranking': round(final_ranking, 2),
            'zscore_final_ranking': round(zscore_ranking, 2)
        })

    return pd.DataFrame(data)


def create_sample_data_structure():
    """Create complete sample data structure"""

    print("Creating sample data structure...")

    # Create folder
    Path('eft').mkdir(exist_ok=True)

    # Date range
    start_date = '2024-01-01'
    end_date = '2024-12-31'

    # Create sample stock files
    stocks = ['ETF_TECH', 'ETF_FINANCE', 'ETF_HEALTHCARE', 'ETF_ENERGY', 'ETF_CONSUMER']

    print(f"Creating {len(stocks)} stock data files...")
    for i, stock in enumerate(stocks):
        df = create_sample_stock_data(stock, start_date, end_date, base_price=100 + i*10)
        df.to_excel(f'eft/{stock}.xlsx', index=False)
        print(f"  Created eft/{stock}.xlsx")

    print("\n" + "="*60)
    print("Sample data structure created successfully!")
    print("="*60)
    print(f"\nSummary:")
    print(f"  Stocks: {len(stocks)}")
    print(f"  Date range: {start_date} to {end_date}")
    print(f"\nFolder structure:")
    print(f"  eft/  - {len(stocks)} files")
    print(f"\nYou can now run the backtest with:")
    print(f"  python backtest.py")
    print("="*60)


if __name__ == "__main__":
    create_sample_data_structure()
