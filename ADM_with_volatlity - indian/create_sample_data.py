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

    # Create folders
    Path('eft').mkdir(exist_ok=True)
    Path('eq').mkdir(exist_ok=True)

    # Date range
    start_date = '2024-01-01'
    end_date = '2024-12-31'

    # Create sample ETF files
    etf_stocks = ['ETF_TECH', 'ETF_FINANCE', 'ETF_HEALTHCARE', 'ETF_ENERGY', 'ETF_CONSUMER']

    print(f"Creating {len(etf_stocks)} ETF data files...")
    for i, etf in enumerate(etf_stocks):
        df = create_sample_stock_data(etf, start_date, end_date, base_price=100 + i*10)
        df.to_excel(f'eft/{etf}.xlsx', index=False)
        print(f"  Created eft/{etf}.xlsx")

    # Create sample EQ files
    eq_stocks = {
        'ETF_TECH': ['TECH_STOCK_A', 'TECH_STOCK_B', 'TECH_STOCK_C', 'TECH_STOCK_D', 'TECH_STOCK_E'],
        'ETF_FINANCE': ['FIN_STOCK_A', 'FIN_STOCK_B', 'FIN_STOCK_C', 'FIN_STOCK_D', 'FIN_STOCK_E'],
        'ETF_HEALTHCARE': ['HEALTH_STOCK_A', 'HEALTH_STOCK_B', 'HEALTH_STOCK_C', 'HEALTH_STOCK_D'],
        'ETF_ENERGY': ['ENERGY_STOCK_A', 'ENERGY_STOCK_B', 'ENERGY_STOCK_C', 'ENERGY_STOCK_D'],
        'ETF_CONSUMER': ['CONSUMER_STOCK_A', 'CONSUMER_STOCK_B', 'CONSUMER_STOCK_C']
    }

    all_eq_stocks = []
    for stocks in eq_stocks.values():
        all_eq_stocks.extend(stocks)

    print(f"Creating {len(all_eq_stocks)} EQ data files...")
    for i, eq in enumerate(all_eq_stocks):
        df = create_sample_stock_data(eq, start_date, end_date, base_price=50 + i*5)
        df.to_excel(f'eq/{eq}.xlsx', index=False)
        print(f"  Created eq/{eq}.xlsx")

    # Create mapping file
    print("Creating ETF-EQ mapping file...")
    mapping_data = []
    for etf, eq_list in eq_stocks.items():
        for eq in eq_list:
            mapping_data.append({
                'etf_name': etf,
                'eq_name': eq
            })

    mapping_df = pd.DataFrame(mapping_data)
    mapping_df.to_excel('etf_eq_mapping.xlsx', index=False)
    print("  Created etf_eq_mapping.xlsx")

    print("\n" + "="*60)
    print("Sample data structure created successfully!")
    print("="*60)
    print(f"\nSummary:")
    print(f"  ETF stocks: {len(etf_stocks)}")
    print(f"  EQ stocks: {len(all_eq_stocks)}")
    print(f"  Date range: {start_date} to {end_date}")
    print(f"\nFolder structure:")
    print(f"  eft/  - {len(etf_stocks)} files")
    print(f"  eq/   - {len(all_eq_stocks)} files")
    print(f"  etf_eq_mapping.xlsx - mapping file")
    print(f"\nYou can now run the backtest with:")
    print(f"  python backtest.py")
    print("="*60)


if __name__ == "__main__":
    create_sample_data_structure()
