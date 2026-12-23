"""
Trade Activity vs Portfolio Performance
Shows correlation between trading activity and portfolio returns
"""

import pandas as pd
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
import numpy as np

# Load data
trades = pd.read_csv('closed_trades.csv')
pnl = pd.read_csv('daily_pnl.csv')

trades['entry_date'] = pd.to_datetime(trades['entry_date'])
trades['exit_date'] = pd.to_datetime(trades['exit_date'])
pnl['date'] = pd.to_datetime(pnl['date'])

# Create figure with subplots
fig = plt.figure(figsize=(16, 12))

# 1. Portfolio Value with Trade Activity Overlay
ax1 = plt.subplot(3, 1, 1)

# Plot portfolio value
ax1.plot(pnl['date'], pnl['portfolio_value'], linewidth=2,
         color='#2E86AB', label='Portfolio Value')
ax1.fill_between(pnl['date'], pnl['portfolio_value'],
                  pnl['portfolio_value'].min(), alpha=0.2, color='#2E86AB')

# Overlay trade entry points
ax1.scatter(trades['entry_date'],
            trades['entry_date'].map(lambda x: pnl[pnl['date'] == x]['portfolio_value'].values[0]
                                     if len(pnl[pnl['date'] == x]) > 0 else np.nan),
            color='green', s=50, alpha=0.6, marker='^', label='Trade Entry', zorder=5)

# Overlay trade exit points (colored by profit/loss)
exit_values = []
exit_colors = []
for idx, trade in trades.iterrows():
    exit_pv = pnl[pnl['date'] == trade['exit_date']]['portfolio_value'].values
    if len(exit_pv) > 0:
        exit_values.append(exit_pv[0])
        exit_colors.append('#06A77D' if trade['pnl'] > 0 else '#D62828')
    else:
        exit_values.append(np.nan)
        exit_colors.append('gray')

ax1.scatter(trades['exit_date'], exit_values,
            c=exit_colors, s=50, alpha=0.6, marker='v', label='Trade Exit', zorder=5)

ax1.set_ylabel('Portfolio Value (₹)', fontsize=12, fontweight='bold')
ax1.set_title('Portfolio Value with Trade Entry/Exit Points',
              fontsize=14, fontweight='bold')
ax1.legend(loc='upper left', fontsize=10)
ax1.grid(True, alpha=0.3)
ax1.xaxis.set_major_formatter(mdates.DateFormatter('%Y-%m'))

# 2. Trade Activity vs Returns
ax2 = plt.subplot(3, 1, 2)

# Daily trades
trades_per_day = trades.groupby(trades['entry_date'].dt.date).size()
trades_per_day.index = pd.to_datetime(trades_per_day.index)

# Merge with PnL
pnl_with_trades = pnl.copy()
pnl_with_trades['trades'] = pnl_with_trades['date'].map(
    lambda x: trades_per_day.get(x.date(), 0)
)

# Plot daily returns
ax2_twin = ax2.twinx()
ax2.bar(pnl['date'], pnl['return_pct'], alpha=0.3, color='lightblue',
        width=1, label='Daily Return %')
ax2.axhline(y=0, color='black', linewidth=0.5)

# Plot trades on secondary axis
ax2_twin.plot(pnl_with_trades['date'], pnl_with_trades['trades'].rolling(7).mean(),
              linewidth=2.5, color='#D62828', label='7-Day MA Trades')
ax2_twin.fill_between(pnl_with_trades['date'],
                       pnl_with_trades['trades'].rolling(7).mean(),
                       alpha=0.2, color='#D62828')

ax2.set_ylabel('Portfolio Return (%)', fontsize=12, fontweight='bold', color='blue')
ax2_twin.set_ylabel('Trades per Day (7-Day MA)', fontsize=12, fontweight='bold', color='#D62828')
ax2.set_title('Portfolio Returns vs Trade Activity', fontsize=14, fontweight='bold')
ax2.tick_params(axis='y', labelcolor='blue')
ax2_twin.tick_params(axis='y', labelcolor='#D62828')
ax2.grid(True, alpha=0.3)
ax2.xaxis.set_major_formatter(mdates.DateFormatter('%Y-%m'))

# Add legend
lines1, labels1 = ax2.get_legend_handles_labels()
lines2, labels2 = ax2_twin.get_legend_handles_labels()
ax2.legend(lines1 + lines2, labels1 + labels2, loc='upper left', fontsize=10)

# 3. Trade Win/Loss Distribution Over Time
ax3 = plt.subplot(3, 1, 3)

# Group by week and close reason
trades['week'] = trades['entry_date'].dt.to_period('W')
weekly_pnl = trades.groupby(['week', 'close_reason'])['pnl'].sum().unstack(fill_value=0)
weekly_pnl.index = weekly_pnl.index.to_timestamp()

# Separate winning and losing weeks
weekly_total = trades.groupby('week')['pnl'].sum()
weekly_total.index = weekly_total.index.to_timestamp()

# Plot bars
colors_win = '#06A77D'
colors_loss = '#D62828'
bar_colors = [colors_win if x > 0 else colors_loss for x in weekly_total.values]

ax3.bar(weekly_total.index, weekly_total.values, width=5,
        color=bar_colors, alpha=0.7, edgecolor='black', linewidth=0.5)

# Add trade count on top of bars
trade_counts = trades.groupby('week').size()
trade_counts.index = trade_counts.index.to_timestamp()

for date, pnl_val, count in zip(weekly_total.index, weekly_total.values, trade_counts.values):
    if abs(pnl_val) > weekly_total.abs().max() * 0.05:  # Only label significant bars
        ax3.text(date, pnl_val, f'{int(count)}',
                ha='center', va='bottom' if pnl_val > 0 else 'top',
                fontsize=8, fontweight='bold')

ax3.axhline(y=0, color='black', linewidth=1)
ax3.set_xlabel('Date', fontsize=12, fontweight='bold')
ax3.set_ylabel('Weekly P&L (₹)', fontsize=12, fontweight='bold')
ax3.set_title('Weekly P&L with Trade Count (numbers on bars)',
              fontsize=14, fontweight='bold')
ax3.grid(True, alpha=0.3, axis='y')
ax3.xaxis.set_major_formatter(mdates.DateFormatter('%Y-%m'))

# Add summary statistics box
total_pnl = trades['pnl'].sum()
win_rate = len(trades[trades['pnl'] > 0]) / len(trades) * 100
avg_win = trades[trades['pnl'] > 0]['pnl'].mean()
avg_loss = trades[trades['pnl'] < 0]['pnl'].mean()

summary_text = f"""Summary Statistics:
Total P&L: ₹{total_pnl:,.0f}
Win Rate: {win_rate:.1f}%
Avg Win: ₹{avg_win:,.0f}
Avg Loss: ₹{avg_loss:,.0f}
Profit Factor: {abs(avg_win/avg_loss):.2f}
Total Trades: {len(trades)}"""

ax3.text(0.02, 0.98, summary_text, transform=ax3.transAxes,
         fontsize=10, verticalalignment='top', family='monospace',
         bbox=dict(boxstyle='round', facecolor='wheat', alpha=0.8))

plt.suptitle('Trade Activity vs Portfolio Performance Analysis',
             fontsize=16, fontweight='bold', y=0.995)
plt.tight_layout(rect=[0, 0, 1, 0.99])

# Save
plt.savefig('trades_vs_performance.png', dpi=300, bbox_inches='tight')
print("✓ Saved: trades_vs_performance.png")

# Calculate correlation
pnl_daily = pnl.copy()
pnl_daily['date_only'] = pnl_daily['date'].dt.date
pnl_daily = pnl_daily.set_index('date_only')

trades_daily = trades.groupby(trades['entry_date'].dt.date).size()
merged = pd.DataFrame({
    'trades': trades_daily,
    'return': pnl_daily.loc[trades_daily.index]['return_pct']
}).dropna()

if len(merged) > 0:
    correlation = merged['trades'].corr(merged['return'])
    print(f"\nCorrelation between trade count and daily return: {correlation:.3f}")
    if abs(correlation) < 0.3:
        print("→ Weak correlation: Trade frequency doesn't strongly predict returns")
    elif correlation > 0:
        print("→ Positive correlation: More trades tend to coincide with positive returns")
    else:
        print("→ Negative correlation: More trades tend to coincide with negative returns")

plt.show()
