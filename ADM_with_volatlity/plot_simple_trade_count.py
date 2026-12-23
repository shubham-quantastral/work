"""
Simple Trade Count Over Time Plot
Shows just the number of trades taken over time
"""

import pandas as pd
import matplotlib.pyplot as plt
import matplotlib.dates as mdates

# Read trades
trades = pd.read_csv('closed_trades.csv')
trades['entry_date'] = pd.to_datetime(trades['entry_date'])
trades['exit_date'] = pd.to_datetime(trades['exit_date'])

# Create figure
fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(14, 10))

# 1. Daily Trade Count (Entries)
trades_per_day = trades.groupby(trades['entry_date'].dt.date).size()
trades_per_day.index = pd.to_datetime(trades_per_day.index)

ax1.bar(trades_per_day.index, trades_per_day.values,
        width=1, color='#06A77D', alpha=0.7, edgecolor='black', linewidth=0.5)
ax1.set_xlabel('Date', fontsize=12, fontweight='bold')
ax1.set_ylabel('Number of Trades Entered', fontsize=12, fontweight='bold')
ax1.set_title('Daily Trade Entries', fontsize=14, fontweight='bold')
ax1.grid(True, alpha=0.3, axis='y')

# Add average line
avg_trades = trades_per_day.mean()
ax1.axhline(y=avg_trades, color='red', linestyle='--', linewidth=2,
            label=f'Average: {avg_trades:.2f} trades/day')
ax1.legend(fontsize=10)

# Format x-axis
ax1.xaxis.set_major_formatter(mdates.DateFormatter('%Y-%m'))
ax1.xaxis.set_major_locator(mdates.MonthLocator(interval=2))
plt.setp(ax1.xaxis.get_majorticklabels(), rotation=45, ha='right')

# 2. Cumulative Trade Count
trades_sorted = trades.sort_values('entry_date')
trades_sorted['trade_number'] = range(1, len(trades_sorted) + 1)

ax2.plot(trades_sorted['entry_date'], trades_sorted['trade_number'],
         linewidth=2.5, color='#2E86AB', marker='o', markersize=2)
ax2.fill_between(trades_sorted['entry_date'], trades_sorted['trade_number'],
                  alpha=0.3, color='#2E86AB')
ax2.set_xlabel('Date', fontsize=12, fontweight='bold')
ax2.set_ylabel('Cumulative Number of Trades', fontsize=12, fontweight='bold')
ax2.set_title('Cumulative Trades Over Time', fontsize=14, fontweight='bold')
ax2.grid(True, alpha=0.3)

# Add milestone markers
total_trades = len(trades)
milestones = [int(total_trades * p) for p in [0.25, 0.5, 0.75]]
for milestone in milestones:
    if milestone < len(trades_sorted):
        trade_row = trades_sorted.iloc[milestone]
        ax2.axhline(y=milestone, color='red', linestyle=':', alpha=0.5)
        ax2.text(trades_sorted['entry_date'].max(), milestone,
                f' {milestone} trades', fontsize=9, va='center')

# Format x-axis
ax2.xaxis.set_major_formatter(mdates.DateFormatter('%Y-%m'))
ax2.xaxis.set_major_locator(mdates.MonthLocator(interval=2))
plt.setp(ax2.xaxis.get_majorticklabels(), rotation=45, ha='right')

# Add summary text box
summary_text = f"""
Total Trades: {len(trades)}
Period: {trades['entry_date'].min().date()} to {trades['exit_date'].max().date()}
Avg per Day: {trades_per_day.mean():.2f}
Max in One Day: {trades_per_day.max()}
"""

ax2.text(0.02, 0.98, summary_text, transform=ax2.transAxes,
         fontsize=10, verticalalignment='top',
         bbox=dict(boxstyle='round', facecolor='wheat', alpha=0.5))

plt.suptitle('Trade Count Analysis', fontsize=16, fontweight='bold', y=0.995)
plt.tight_layout()

# Save
plt.savefig('trade_count_over_time.png', dpi=300, bbox_inches='tight')
print("✓ Saved: trade_count_over_time.png")

print(f"\nTotal Trades: {len(trades)}")
print(f"Average Trades per Day: {trades_per_day.mean():.2f}")
print(f"Max Trades in One Day: {trades_per_day.max()}")

plt.show()
