"""
Test different trailing stop configurations to minimize drawdown
"""
import json
import subprocess
import pandas as pd
from pathlib import Path

# Test configurations
test_configs = [
    {
        "name": "baseline_no_trailing",
        "use_trailing_stop": False,
        "stop_loss_pct": 0.10,
    },
    {
        "name": "tight_trailing_8pct",
        "use_trailing_stop": True,
        "trailing_stop_pct": 0.08,
        "stop_loss_pct": 0.10,
    },
    {
        "name": "medium_trailing_12pct",
        "use_trailing_stop": True,
        "trailing_stop_pct": 0.12,
        "stop_loss_pct": 0.10,
    },
    {
        "name": "wide_trailing_15pct",
        "use_trailing_stop": True,
        "trailing_stop_pct": 0.15,
        "stop_loss_pct": 0.10,
    },
    {
        "name": "both_tight",
        "use_trailing_stop": True,
        "trailing_stop_pct": 0.10,
        "stop_loss_pct": 0.08,
    },
]

# Load base config
with open('config.json', 'r') as f:
    base_config = json.load(f)

results = []

for test in test_configs:
    print(f"\n{'='*60}")
    print(f"Testing: {test['name']}")
    print(f"{'='*60}")

    # Create test config
    test_config = base_config.copy()
    test_config.update({k: v for k, v in test.items() if k != 'name'})

    # Save to temp config
    with open('config_temp.json', 'w') as f:
        json.dump(test_config, f, indent=2)

    # Run backtest
    subprocess.run(['python', 'run_backtest.py', '--config', 'config_temp.json'])

    # Read results
    pnl = pd.read_csv('daily_pnl.csv')

    # Calculate drawdown metrics
    pnl['peak'] = pnl['portfolio_value'].cummax()
    pnl['drawdown'] = (pnl['portfolio_value'] - pnl['peak']) / pnl['peak'] * 100

    max_drawdown = pnl['drawdown'].min()
    final_return = pnl.iloc[-1]['return_pct']
    sharpe = pnl['return_pct'].mean() / pnl['return_pct'].std() if pnl['return_pct'].std() > 0 else 0

    results.append({
        'config': test['name'],
        'final_return_%': final_return,
        'max_drawdown_%': max_drawdown,
        'sharpe_ratio': sharpe,
        'trailing_stop': test.get('trailing_stop_pct', 'N/A'),
        'fixed_stop': test.get('stop_loss_pct', 'N/A'),
    })

    print(f"\nResults for {test['name']}:")
    print(f"  Final Return: {final_return:.2f}%")
    print(f"  Max Drawdown: {max_drawdown:.2f}%")
    print(f"  Sharpe Ratio: {sharpe:.3f}")

# Summary table
results_df = pd.DataFrame(results)
results_df = results_df.sort_values('max_drawdown_%', ascending=False)  # Best drawdown (closest to 0) first

print(f"\n{'='*80}")
print("SUMMARY - Best to Worst (by Drawdown)")
print(f"{'='*80}")
print(results_df.to_string(index=False))
print(f"\n{'='*80}")

# Save results
results_df.to_csv('trailing_stop_comparison.csv', index=False)
print("\nResults saved to: trailing_stop_comparison.csv")

# Clean up
Path('config_temp.json').unlink(missing_ok=True)
