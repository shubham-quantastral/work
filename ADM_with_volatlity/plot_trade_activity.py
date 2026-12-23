"""
Plot Trading Activity Over Time
Shows number of trades, entry/exit patterns, and trade distribution
"""

import pandas as pd
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
from datetime import datetime
import numpy as np

# Read closed trades data
try:
    trades = pd.read_csv('closed_trades.csv')
    trades['entry_date'] = pd.to_datetime(trades['entry_date'])
    trades['exit_date'] = pd.to_datetime(trades['exit_date'])
except FileNotFoundError:
    print("Error: closed_trades.csv not found. Please run backtest first.")
    exit(1)

# Create figure with multiple subplots
fig = plt.figure(figsize=(16, 12))

# 1. Cumulative Trades Over Time
ax1 = plt.subplot(3, 2, 1)
trades_sorted = trades.sort_values('entry_date')
trades_sorted['cumulative_trades'] = range(1, len(trades_sorted) + 1)
ax1.plot(trades_sorted['entry_date'], trades_sorted['cumulative_trades'],
         linewidth=2, color='#2E86AB', label='Cumulative Trades')
ax1.fill_between(trades_sorted['entry_date'], trades_sorted['cumulative_trades'],
                  alpha=0.3, color='#2E86AB')
ax1.set_xlabel('Date', fontsize=10)
ax1.set_ylabel('Cumulative Trades', fontsize=10)
ax1.set_title('Cumulative Trades Over Time', fontsize=12, fontweight='bold')
ax1.grid(True, alpha=0.3)
ax1.legend()

# 2. Trades Entered Per Week
ax2 = plt.subplot(3, 2, 2)
trades['entry_week'] = trades['entry_date'].dt.to_period('W')
entries_per_week = trades.groupby('entry_week').size()
entries_per_week.index = entries_per_week.index.to_timestamp()
ax2.bar(entries_per_week.index, entries_per_week.values,
        width=5, color='#06A77D', alpha=0.7, edgecolor='black')
ax2.set_xlabel('Date', fontsize=10)
ax2.set_ylabel('Number of Trades', fontsize=10)
ax2.set_title('Trades Entered Per Week', fontsize=12, fontweight='bold')
ax2.grid(True, alpha=0.3, axis='y')
ax2.axhline(y=entries_per_week.mean(), color='red', linestyle='--',
            label=f'Avg: {entries_per_week.mean():.1f}')
ax2.legend()

# 3. Trades Exited Per Week (by Close Reason)
ax3 = plt.subplot(3, 2, 3)
trades['exit_week'] = trades['exit_date'].dt.to_period('W')
exit_reasons = trades.groupby(['exit_week', 'close_reason']).size().unstack(fill_value=0)
exit_reasons.index = exit_reasons.index.to_timestamp()

# Stack bar chart by close reason
bottom = np.zeros(len(exit_reasons))
colors = {
    'stop_loss': '#D62828',
    'fixed_stop_loss': '#D62828',
    'trailing_stop_loss': '#F77F00',
    'rebalance': '#2E86AB',
    'portfolio_max_drawdown': '#A23E48'
}

for reason in exit_reasons.columns:
    color = colors.get(reason, '#CCCCCC')
    ax3.bar(exit_reasons.index, exit_reasons[reason],
            bottom=bottom, width=5, label=reason, color=color, alpha=0.7)
    bottom += exit_reasons[reason].values

ax3.set_xlabel('Date', fontsize=10)
ax3.set_ylabel('Number of Trades Exited', fontsize=10)
ax3.set_title('Trades Exited Per Week (by Reason)', fontsize=12, fontweight='bold')
ax3.legend(fontsize=8)
ax3.grid(True, alpha=0.3, axis='y')

# 4. Trade Duration Distribution
ax4 = plt.subplot(3, 2, 4)
trades['duration_days'] = (trades['exit_date'] - trades['entry_date']).dt.days
ax4.hist(trades['duration_days'], bins=30, color='#06A77D',
         alpha=0.7, edgecolor='black')
ax4.axvline(trades['duration_days'].median(), color='red', linestyle='--',
            linewidth=2, label=f'Median: {trades["duration_days"].median():.0f} days')
ax4.axvline(trades['duration_days'].mean(), color='orange', linestyle='--',
            linewidth=2, label=f'Mean: {trades["duration_days"].mean():.0f} days')
ax4.set_xlabel('Trade Duration (Days)', fontsize=10)
ax4.set_ylabel('Number of Trades', fontsize=10)
ax4.set_title('Trade Duration Distribution', fontsize=12, fontweight='bold')
ax4.legend()
ax4.grid(True, alpha=0.3, axis='y')

# 5. Entry vs Exit Activity Over Time
ax5 = plt.subplot(3, 2, 5)
entries_per_week_ts = trades.groupby('entry_week').size()
exits_per_week_ts = trades.groupby('exit_week').size()

# Align indices
all_weeks = sorted(set(entries_per_week_ts.index) | set(exits_per_week_ts.index))
entries_aligned = entries_per_week_ts.reindex(all_weeks, fill_value=0)
exits_aligned = exits_per_week_ts.reindex(all_weeks, fill_value=0)

# Convert to timestamp for plotting
entries_aligned.index = entries_aligned.index.to_timestamp()
exits_aligned.index = exits_aligned.index.to_timestamp()

ax5.plot(entries_aligned.index, entries_aligned.values,
         marker='o', linewidth=2, color='#06A77D', label='Entries', markersize=4)
ax5.plot(exits_aligned.index, exits_aligned.values,
         marker='s', linewidth=2, color='#D62828', label='Exits', markersize=4)
ax5.fill_between(entries_aligned.index, entries_aligned.values, alpha=0.2, color='#06A77D')
ax5.fill_between(exits_aligned.index, exits_aligned.values, alpha=0.2, color='#D62828')
ax5.set_xlabel('Date', fontsize=10)
ax5.set_ylabel('Number of Trades', fontsize=10)
ax5.set_title('Trade Entry vs Exit Activity', fontsize=12, fontweight='bold')
ax5.legend()
ax5.grid(True, alpha=0.3)

# 6. Monthly Trade Summary Table
ax6 = plt.subplot(3, 2, 6)
ax6.axis('off')

trades['entry_month'] = trades['entry_date'].dt.to_period('M')
monthly_stats = trades.groupby('entry_month').agg({
    'trade_id': 'count',
    'pnl': ['sum', 'mean'],
    'duration_days': 'mean'
}).round(2)

monthly_stats.columns = ['Trades', 'Total PnL', 'Avg PnL', 'Avg Duration']
monthly_stats.index = monthly_stats.index.astype(str)

# Create table
table_data = []
table_data.append(['Month', 'Trades', 'Total PnL', 'Avg PnL', 'Avg Days'])
for idx, row in monthly_stats.tail(10).iterrows():  # Last 10 months
    table_data.append([
        idx,
        f"{int(row['Trades'])}",
        f"₹{row['Total PnL']:,.0f}",
        f"₹{row['Avg PnL']:,.0f}",
        f"{row['Avg Duration']:.0f}"
    ])

table = ax6.table(cellText=table_data, cellLoc='center', loc='center',
                  colWidths=[0.15, 0.1, 0.25, 0.25, 0.15])
table.auto_set_font_size(False)
table.set_fontsize(9)
table.scale(1, 2)

# Style header row
for i in range(5):
    table[(0, i)].set_facecolor('#2E86AB')
    table[(0, i)].set_text_props(weight='bold', color='white')

# Color code PnL cells
for i in range(1, len(table_data)):
    pnl_value = monthly_stats.iloc[i-1]['Total PnL']
    color = '#D4EDDA' if pnl_value > 0 else '#F8D7DA'
    table[(i, 2)].set_facecolor(color)
    table[(i, 3)].set_facecolor(color)

ax6.set_title('Monthly Trade Summary (Last 10 Months)',
              fontsize=12, fontweight='bold', pad=20)

# Overall layout
plt.suptitle('Trading Activity Analysis', fontsize=16, fontweight='bold', y=0.995)
plt.tight_layout(rect=[0, 0, 1, 0.99])

# Save figure
plt.savefig('trade_activity_analysis.png', dpi=300, bbox_inches='tight')
print("✓ Saved: trade_activity_analysis.png")

# Additional: Create a detailed trade timeline
fig2, ax = plt.subplots(figsize=(16, 6))

# Plot entry and exit as vertical lines
for idx, trade in trades.iterrows():
    # Entry
    ax.axvline(trade['entry_date'], color='green', alpha=0.3, linewidth=0.5)
    # Exit
    color = 'red' if trade['pnl'] < 0 else 'blue'
    ax.axvline(trade['exit_date'], color=color, alpha=0.3, linewidth=0.5)

# Add moving average of trade frequency
trades_per_day = pd.concat([
    trades.groupby('entry_date').size().rename('entries'),
    trades.groupby('exit_date').size().rename('exits')
], axis=1).fillna(0)

trades_per_day['total'] = trades_per_day['entries'] + trades_per_day['exits']
ma_30 = trades_per_day['total'].rolling(30, min_periods=1).mean()

ax.plot(ma_30.index, ma_30.values, linewidth=2, color='#2E86AB',
        label='30-Day MA of Trade Activity')
ax.fill_between(ma_30.index, ma_30.values, alpha=0.3, color='#2E86AB')

ax.set_xlabel('Date', fontsize=12)
ax.set_ylabel('Trade Activity (30-Day MA)', fontsize=12)
ax.set_title('Trade Timeline: Entry (Green) and Exit (Red=Loss, Blue=Profit)',
             fontsize=14, fontweight='bold')
ax.legend()
ax.grid(True, alpha=0.3)

plt.tight_layout()
plt.savefig('trade_timeline.png', dpi=300, bbox_inches='tight')
print("✓ Saved: trade_timeline.png")

# Print summary statistics
print("\n" + "="*60)
print("TRADING ACTIVITY SUMMARY")
print("="*60)
print(f"Total Trades: {len(trades)}")
print(f"Date Range: {trades['entry_date'].min().date()} to {trades['exit_date'].max().date()}")
print(f"Trading Days: {(trades['exit_date'].max() - trades['entry_date'].min()).days}")
print(f"\nAverage Trades per Week: {entries_per_week.mean():.1f}")
print(f"Average Trade Duration: {trades['duration_days'].mean():.1f} days")
print(f"Median Trade Duration: {trades['duration_days'].median():.0f} days")
print(f"\nBusiest Week: {entries_per_week.idxmax().strftime('%Y-%m-%d')} ({entries_per_week.max()} trades)")
print(f"Quietest Week: {entries_per_week.idxmin().strftime('%Y-%m-%d')} ({entries_per_week.min()} trades)")

# Close reason breakdown
print(f"\n{'Close Reasons:':<30}")
for reason, count in trades['close_reason'].value_counts().items():
    pct = count / len(trades) * 100
    print(f"  {reason:<25} {count:>4} ({pct:>5.1f}%)")

print("="*60)

plt.show()
