"""
Backtest Performance Report Generator
Reads daily_pnl.csv and closed_trades.csv, produces:
  - Equity curve plot
  - Drawdown plot
  - Rolling 3-month return plot
  - Monthly returns heatmap
  - Key performance metrics
  - Exports everything to a multi-page PDF
"""

import pandas as pd
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages
from datetime import datetime


def load_data(path: str = 'daily_pnl.csv') -> pd.DataFrame:
    df = pd.read_csv(path, parse_dates=['date'])
    df = df.sort_values('date').reset_index(drop=True)
    df['daily_return'] = df['portfolio_value'].pct_change()
    return df


# ── Metric Calculations ──────────────────────────────────────────────

def calc_cagr(df: pd.DataFrame) -> float:
    start_val = df['portfolio_value'].iloc[0]
    end_val = df['portfolio_value'].iloc[-1]
    days = (df['date'].iloc[-1] - df['date'].iloc[0]).days
    if days <= 0 or start_val <= 0:
        return 0.0
    return (end_val / start_val) ** (365.0 / days) - 1


def calc_drawdown(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df['cummax'] = df['portfolio_value'].cummax()
    df['drawdown'] = (df['portfolio_value'] - df['cummax']) / df['cummax']
    return df


def calc_max_drawdown(df: pd.DataFrame) -> float:
    dd = calc_drawdown(df)
    return dd['drawdown'].min()


def calc_max_drawdown_duration(df: pd.DataFrame) -> int:
    dd = calc_drawdown(df)
    is_dd = dd['drawdown'] < 0
    if not is_dd.any():
        return 0

    groups = (~is_dd).cumsum()
    dd_groups = dd.loc[is_dd].groupby(groups.loc[is_dd])
    max_dur = 0
    for _, grp in dd_groups:
        dur = (grp['date'].iloc[-1] - grp['date'].iloc[0]).days
        max_dur = max(max_dur, dur)
    return max_dur


def calc_monthly_stats(df: pd.DataFrame) -> dict:
    monthly = df.set_index('date')['portfolio_value'].resample('ME').last()
    monthly_ret = monthly.pct_change().dropna()

    wins = monthly_ret[monthly_ret > 0]
    losses = monthly_ret[monthly_ret <= 0]

    return {
        'win_pct': len(wins) / len(monthly_ret) * 100 if len(monthly_ret) > 0 else 0,
        'loss_pct': len(losses) / len(monthly_ret) * 100 if len(monthly_ret) > 0 else 0,
        'avg_monthly_profit': wins.mean() * 100 if len(wins) > 0 else 0,
        'avg_monthly_loss': losses.mean() * 100 if len(losses) > 0 else 0,
        'total_months': len(monthly_ret),
        'win_months': len(wins),
        'loss_months': len(losses),
    }


def calc_trade_stats(trades_path: str = 'closed_trades.csv') -> dict:
    """Compute trade-level statistics from closed_trades.csv."""
    trades = pd.read_csv(trades_path)

    total_trades = len(trades)
    winning = trades[trades['pnl'] > 0]
    losing = trades[trades['pnl'] <= 0]

    return {
        'total_trades': total_trades,
        'winning_trades': len(winning),
        'losing_trades': len(losing),
        'win_rate': len(winning) / total_trades * 100 if total_trades > 0 else 0,
        'avg_profit_per_trade': trades['pnl'].mean() if total_trades > 0 else 0,
        'max_profit': trades['pnl'].max() if total_trades > 0 else 0,
        'max_loss': trades['pnl'].min() if total_trades > 0 else 0,
    }


def calc_rolling_3m_return(df: pd.DataFrame) -> pd.DataFrame:
    """Rolling 3-month (~63 trading days) return."""
    df = df.copy()
    df['rolling_3m_ret'] = df['portfolio_value'].pct_change(63) * 100
    return df


# ── PDF Report ───────────────────────────────────────────────────────

def generate_report(df: pd.DataFrame, config: dict, output_path: str = 'backtest_report.pdf'):
    cagr = calc_cagr(df)
    max_dd = calc_max_drawdown(df)
    max_dd_dur = calc_max_drawdown_duration(df)
    monthly = calc_monthly_stats(df)
    trade_stats = calc_trade_stats()

    start_val = df['portfolio_value'].iloc[0]
    end_val = df['portfolio_value'].iloc[-1]
    total_return = (end_val / start_val - 1) * 100
    period = f"{df['date'].iloc[0].strftime('%Y-%m-%d')}  to  {df['date'].iloc[-1].strftime('%Y-%m-%d')}"
    strategy_name = config.get('strategy_name', 'Backtest Strategy')

    with PdfPages(output_path) as pdf:

        # ── Page 1: Strategy Config + Metrics ────────────────────────
        fig, (ax_cfg, ax_met) = plt.subplots(2, 1, figsize=(8.5, 11),
                                              gridspec_kw={'height_ratios': [1, 2.2]})
        for a in (ax_cfg, ax_met):
            a.axis('off')

        # Title — strategy_name as header
        fig.text(0.5, 0.97, strategy_name,
                 ha='center', va='top', fontsize=22, fontweight='bold')
        fig.text(0.5, 0.94, period,
                 ha='center', va='top', fontsize=11, color='#666666')

        # ── Strategy Configuration table ──
        fig.text(0.5, 0.91, 'Strategy Configuration',
                 ha='center', va='top', fontsize=13, fontweight='bold', color='#2c3e50')

        config_display = [
            ['N Index',            str(config.get('n_index', ''))],
            ['Rebalance Days',     str(config.get('rebalance_days', ''))],
            ['Stop Loss %',        f"{config.get('stop_loss_pct', 0) * 100:.0f}%"],
            ['Use Fixed Stop',     str(config.get('use_fixed_stop', ''))],
            ['Use Trailing Stop',  str(config.get('use_trailing_stop', ''))],
            ['Trailing Stop %',    f"{config.get('trailing_stop_pct', 0) * 100:.0f}%"],
            ['Profit Take %',     f"{config.get('profit_take_pct', 0) * 100:.0f}%"],
            ['Profit Take Sell %', f"{config.get('profit_take_sell_pct', 0) * 100:.0f}%"],
            ['Cash Reserve %',     f"{config.get('cash_reserve_pct', 0) * 100:.0f}%"],
            ['Slippage %',         f"{config.get('slippage_pct', 0) * 100:.2f}%"],
            ['Start Date',         str(config.get('start_date', ''))],
            ['End Date',           str(config.get('end_date', ''))],
        ]

        cfg_tbl = ax_cfg.table(
            cellText=config_display,
            colLabels=['Parameter', 'Value'],
            colWidths=[0.45, 0.30],
            loc='center',
            cellLoc='left',
        )
        cfg_tbl.auto_set_font_size(False)
        cfg_tbl.set_fontsize(9)
        cfg_tbl.scale(1, 1.35)

        for j in range(2):
            cell = cfg_tbl[0, j]
            cell.set_facecolor('#34495e')
            cell.set_text_props(color='white', fontweight='bold')
        for i in range(len(config_display)):
            row_idx = i + 1
            if i % 2 == 0:
                for j in range(2):
                    cfg_tbl[row_idx, j].set_facecolor('#eef2f5')
            cfg_tbl[row_idx, 1].set_text_props(fontweight='bold')

        # ── Performance Metrics table ──
        rows = [
            ['Initial Capital',          f'{start_val:,.0f}'],
            ['Final Portfolio Value',    f'{end_val:,.0f}'],
            ['Total Return',             f'{total_return:.2f}%'],
            ['CAGR',                     f'{cagr * 100:.2f}%'],
            ['', ''],
            ['Total Trades',             f"{trade_stats['total_trades']}"],
            ['Winning Trades',           f"{trade_stats['winning_trades']}"],
            ['Losing Trades',            f"{trade_stats['losing_trades']}"],
            ['Win Rate',                 f"{trade_stats['win_rate']:.1f}%"],
            ['Avg Profit per Trade',     f"{trade_stats['avg_profit_per_trade']:,.0f}"],
            ['Max Profit',               f"{trade_stats['max_profit']:,.0f}"],
            ['Max Loss',                 f"{trade_stats['max_loss']:,.0f}"],
            ['', ''],
            ['Win Months',               f"{monthly['win_months']} / {monthly['total_months']}"],
            ['Win Percentage (Monthly)',  f"{monthly['win_pct']:.1f}%"],
            ['Loss Percentage (Monthly)', f"{monthly['loss_pct']:.1f}%"],
            ['Avg Monthly Profit',       f"{monthly['avg_monthly_profit']:.2f}%"],
            ['Avg Monthly Loss',         f"{monthly['avg_monthly_loss']:.2f}%"],
            ['', ''],
            ['Maximum Drawdown',         f'{max_dd * 100:.2f}%'],
            ['Max Drawdown Duration',    f'{max_dd_dur} days'],
        ]

        # Filter out blank separator rows for the table
        table_rows = [r for r in rows if r[0] != '']

        tbl = ax_met.table(
            cellText=table_rows,
            colLabels=['Metric', 'Value'],
            colWidths=[0.45, 0.30],
            loc='center',
            cellLoc='left',
        )
        tbl.auto_set_font_size(False)
        tbl.set_fontsize(10)
        tbl.scale(1, 1.6)

        # Style: header row
        for j in range(2):
            cell = tbl[0, j]
            cell.set_facecolor('#2c3e50')
            cell.set_text_props(color='white', fontweight='bold')

        # Style: alternating row colors + section highlights
        section_labels = {
            'Initial Capital', 'Total Trades',
            'Win Months', 'Maximum Drawdown',
        }
        for i, row_data in enumerate(table_rows):
            row_idx = i + 1  # +1 because row 0 is header
            if row_data[0] in section_labels:
                for j in range(2):
                    tbl[row_idx, j].set_facecolor('#d5e8f0')
                    tbl[row_idx, j].set_text_props(fontweight='bold')
            elif i % 2 == 0:
                for j in range(2):
                    tbl[row_idx, j].set_facecolor('#f7f7f7')
            # Bold the value column
            tbl[row_idx, 1].set_text_props(fontweight='bold')

        # Footer
        fig.text(0.5, 0.04, f'Generated on {datetime.now().strftime("%Y-%m-%d %H:%M")}',
                 ha='center', fontsize=8, color='#999999')

        pdf.savefig(fig)
        plt.close(fig)

        # ── Page 2: Equity Curve ─────────────────────────────────────
        fig, ax = plt.subplots(figsize=(11, 6))
        ax.plot(df['date'], df['portfolio_value'], linewidth=1.2, color='#1f77b4')
        ax.set_title('Portfolio Equity Curve', fontsize=14, fontweight='bold')
        ax.set_xlabel('Date')
        ax.set_ylabel('Portfolio Value')
        ax.yaxis.set_major_formatter(plt.FuncFormatter(lambda x, _: f'{x/1e7:.2f} Cr'))
        ax.grid(True, alpha=0.3)
        fig.autofmt_xdate()
        fig.tight_layout()
        pdf.savefig(fig)
        plt.close(fig)

        # ── Page 3: Drawdown ─────────────────────────────────────────
        dd = calc_drawdown(df)
        fig, ax = plt.subplots(figsize=(11, 5))
        ax.fill_between(dd['date'], dd['drawdown'] * 100, 0, color='red', alpha=0.35)
        ax.set_title('Drawdown (%)', fontsize=14, fontweight='bold')
        ax.set_xlabel('Date')
        ax.set_ylabel('Drawdown %')
        ax.grid(True, alpha=0.3)
        fig.autofmt_xdate()
        fig.tight_layout()
        pdf.savefig(fig)
        plt.close(fig)

        # ── Page 4: Rolling 3-Month Return ───────────────────────────
        r = calc_rolling_3m_return(df).dropna(subset=['rolling_3m_ret'])
        fig, ax = plt.subplots(figsize=(11, 5))
        colors = ['#2ca02c' if v >= 0 else '#d62728' for v in r['rolling_3m_ret']]
        ax.bar(r['date'], r['rolling_3m_ret'], color=colors, width=1.0, alpha=0.7)
        ax.axhline(0, color='black', linewidth=0.5)
        ax.set_title('Rolling 3-Month Return (%)', fontsize=14, fontweight='bold')
        ax.set_xlabel('Date')
        ax.set_ylabel('Return %')
        ax.grid(True, alpha=0.3)
        fig.autofmt_xdate()
        fig.tight_layout()
        pdf.savefig(fig)
        plt.close(fig)

        # ── Page 5: Monthly Returns Heatmap ──────────────────────────
        monthly_pv = df.set_index('date')['portfolio_value'].resample('ME').last()
        monthly_ret = monthly_pv.pct_change().dropna() * 100

        pivot = pd.DataFrame({
            'year': monthly_ret.index.year,
            'month': monthly_ret.index.month,
            'return': monthly_ret.values,
        })
        table_data = pivot.pivot(index='year', columns='month', values='return')
        table_data.columns = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun',
                              'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

        fig, ax = plt.subplots(figsize=(11, max(4, len(table_data) * 0.8)))
        cmap = plt.cm.RdYlGn
        vmax = max(abs(table_data.min().min()), abs(table_data.max().max()), 5)
        im = ax.imshow(table_data.values, cmap=cmap, vmin=-vmax, vmax=vmax, aspect='auto')

        ax.set_xticks(range(len(table_data.columns)))
        ax.set_xticklabels(table_data.columns)
        ax.set_yticks(range(len(table_data.index)))
        ax.set_yticklabels(table_data.index)

        for i in range(len(table_data.index)):
            for j in range(len(table_data.columns)):
                val = table_data.values[i, j]
                if not np.isnan(val):
                    ax.text(j, i, f'{val:.1f}%', ha='center', va='center',
                            fontsize=8, color='black')

        ax.set_title('Monthly Returns Heatmap (%)', fontsize=14, fontweight='bold')
        fig.colorbar(im, ax=ax, shrink=0.8)
        fig.tight_layout()
        pdf.savefig(fig)
        plt.close(fig)

    print(f"\nReport saved to: {output_path}")


# ── Main ─────────────────────────────────────────────────────────────

if __name__ == '__main__':
    import boto3
    from dotenv import load_dotenv, find_dotenv
    from config import config
    load_dotenv(find_dotenv())
    df = load_data('daily_pnl.csv')

    # Print metrics to console
    cagr = calc_cagr(df)
    max_dd = calc_max_drawdown(df)
    max_dd_dur = calc_max_drawdown_duration(df)
    monthly = calc_monthly_stats(df)
    start_val = df['portfolio_value'].iloc[0]
    end_val = df['portfolio_value'].iloc[-1]
    total_return = (end_val / start_val - 1) * 100

    trade_stats = calc_trade_stats()

    print("=" * 55)
    print("  BACKTEST PERFORMANCE SUMMARY")
    print("=" * 55)
    print(f"  Period              : {df['date'].iloc[0].date()} to {df['date'].iloc[-1].date()}")
    print(f"  Initial Capital     : {start_val:,.0f}")
    print(f"  Final Portfolio Value: {end_val:,.0f}")
    print(f"  Total Return        : {total_return:.2f}%")
    print(f"  CAGR                : {cagr * 100:.2f}%")
    print("-" * 55)
    print(f"  Total Trades        : {trade_stats['total_trades']}")
    print(f"  Winning Trades      : {trade_stats['winning_trades']}")
    print(f"  Losing Trades       : {trade_stats['losing_trades']}")
    print(f"  Win Rate            : {trade_stats['win_rate']:.1f}%")
    print(f"  Avg Profit per Trade: {trade_stats['avg_profit_per_trade']:,.0f}")
    print(f"  Max Profit          : {trade_stats['max_profit']:,.0f}")
    print(f"  Max Loss            : {trade_stats['max_loss']:,.0f}")
    print("-" * 55)
    print(f"  Win Percentage (Mo) : {monthly['win_pct']:.1f}%")
    print(f"  Loss Percentage (Mo): {monthly['loss_pct']:.1f}%")
    print(f"  Avg Monthly Profit  : {monthly['avg_monthly_profit']:.2f}%")
    print(f"  Avg Monthly Loss    : {monthly['avg_monthly_loss']:.2f}%")
    print("-" * 55)
    print(f"  Maximum Drawdown    : {max_dd * 100:.2f}%")
    print(f"  Max DD Duration     : {max_dd_dur} days")
    print("=" * 55)

    generate_report(df, config)

    s3_aux_path = config.get('S3_AUX_FILE_PATH')
    if s3_aux_path:
        s3 = boto3.client('s3')
        bucket = config['s3_bucket']
        key = f"{s3_aux_path}backtest_report.pdf"
        with open('backtest_report.pdf', 'rb') as f:
            s3.put_object(Bucket=bucket, Key=key, Body=f, ContentType='application/pdf')
        print(f"Report uploaded to s3://{bucket}/{key}")
