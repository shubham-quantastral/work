"""
Optimized Backtest for NIFTY EMA 13/33 Crossover Options Strategy
- Vectorized signal detection (fast on 93K+ candles)
- Detailed P&L, win rate, drawdown, monthly/yearly breakdown
- Equity curve, monthly heatmap, drawdown chart
"""

import pandas as pd
import numpy as np
import matplotlib.pyplot as plt
import matplotlib.ticker as mticker
from matplotlib.gridspec import GridSpec
import json
import os
import warnings
warnings.filterwarnings('ignore')


def load_config() -> dict:
    """Load strategy parameters from config.json."""
    config_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'config.json')
    with open(config_path, 'r') as f:
        return json.load(f)

# ══════════════════════════════════════════════════════════════
#  INDICATORS (vectorized)
# ══════════════════════════════════════════════════════════════

def add_indicators(df: pd.DataFrame, cfg: dict = None) -> pd.DataFrame:
    df = df.copy()
    ema_fast   = cfg['ema']['fast_period']    if cfg else 13
    ema_slow   = cfg['ema']['slow_period']    if cfg else 33
    atr_period = cfg['atr']['period']         if cfg else 14
    atr_z_win  = cfg['atr']['z_score_window'] if cfg else 20
    adx_period = cfg['adx']['period']         if cfg else 14

    if 'volume' in df.columns:
        df.drop(columns=['volume'], inplace=True)

    df['ema13'] = df['close'].ewm(span=ema_fast, adjust=False).mean()
    df['ema33'] = df['close'].ewm(span=ema_slow, adjust=False).mean()

    # ATR
    prev_close = df['close'].shift(1)
    tr = pd.concat([
        df['high'] - df['low'],
        (df['high'] - prev_close).abs(),
        (df['low'] - prev_close).abs()
    ], axis=1).max(axis=1)
    df['atr'] = tr.ewm(span=atr_period, adjust=False).mean()

    # ATR Z-Score
    atr_mean = df['atr'].rolling(atr_z_win).mean()
    atr_std = df['atr'].rolling(atr_z_win).std()
    df['atr_z'] = (df['atr'] - atr_mean) / atr_std.replace(0, np.nan)

    # ADX
    high, low, close = df['high'], df['low'], df['close']
    prev_h = high.shift(1)
    prev_l = low.shift(1)

    plus_dm = np.where((high - prev_h) > (prev_l - low),
                       np.maximum(high - prev_h, 0), 0.0)
    minus_dm = np.where((prev_l - low) > (high - prev_h),
                        np.maximum(prev_l - low, 0), 0.0)

    atr_s = pd.Series(tr.values, index=df.index).ewm(span=adx_period, adjust=False).mean()
    plus_di = 100 * pd.Series(plus_dm, index=df.index).ewm(span=adx_period, adjust=False).mean() / atr_s
    minus_di = 100 * pd.Series(minus_dm, index=df.index).ewm(span=adx_period, adjust=False).mean() / atr_s

    dx = (100 * (plus_di - minus_di).abs() /
          (plus_di + minus_di).replace(0, np.nan)).fillna(0)
    df['adx'] = dx.ewm(span=adx_period, adjust=False).mean()
    df['plus_di'] = plus_di
    df['minus_di'] = minus_di

    # EMA33 slope
    df['ema33_slope'] = df['ema33'].diff(3) / 3

    # Candle color
    df['is_green'] = df['close'] >= df['open']

    # Previous values
    df['prev_close'] = df['close'].shift(1)
    df['prev_ema13'] = df['ema13'].shift(1)
    df['prev_ema33'] = df['ema33'].shift(1)

    return df


# ══════════════════════════════════════════════════════════════
#  VECTORIZED SIGNAL DETECTION
# ══════════════════════════════════════════════════════════════

def detect_crossovers(df: pd.DataFrame, cfg: dict = None) -> pd.DataFrame:
    """Vectorized crossover detection — no row-by-row loop needed."""
    trend_cfg    = cfg['trend_filter'] if cfg else {}
    adx_thresh   = trend_cfg.get('adx_threshold', 20.0)
    atr_z_thresh = trend_cfg.get('atr_z_threshold', -1.0)
    slope_thresh = trend_cfg.get('ema33_slope_threshold', 0.3)

    df = df.copy()

    c = df['close'].values
    pc = df['prev_close'].values
    o = df['open'].values
    e13 = df['ema13'].values
    pe13 = df['prev_ema13'].values
    e33 = df['ema33'].values
    pe33 = df['prev_ema33'].values

    is_green = c >= o
    is_red   = c < o

    # Bullish crosses (CALL signals) — must be GREEN candle
    cross_above_13 = is_green & (pc <= pe13) & (c > e13)
    cross_above_33 = is_green & (pc <= pe33) & (c > e33)

    # Bearish crosses (PUT signals) — must be RED candle
    cross_below_13 = is_red & (pc >= pe13) & (c < e13)
    cross_below_33 = is_red & (pc >= pe33) & (c < e33)

    df['call_signal'] = cross_above_13 | cross_above_33
    df['put_signal'] = cross_below_13 | cross_below_33

    # Which EMA triggered
    df['trigger_ema'] = ''
    df.loc[cross_above_13, 'trigger_ema'] = 'EMA13'
    df.loc[cross_above_33 & ~cross_above_13, 'trigger_ema'] = 'EMA33'
    df.loc[cross_below_13 & ~cross_above_13 & ~cross_above_33, 'trigger_ema'] = 'EMA13'
    df.loc[cross_below_33 & ~cross_below_13 & ~cross_above_13 & ~cross_above_33, 'trigger_ema'] = 'EMA33'

    # Trend filter
    adx_ok = df['adx'].values > adx_thresh
    atr_z_ok = df['atr_z'].values > atr_z_thresh
    slope_ok = np.abs(df['ema33_slope'].values) > slope_thresh
    df['trend_ok'] = adx_ok & atr_z_ok & slope_ok

    return df


# ══════════════════════════════════════════════════════════════
#  TRADE SIMULATION (sequential — must be, but using arrays)
# ══════════════════════════════════════════════════════════════

def simulate_trades(df: pd.DataFrame, cfg: dict = None) -> pd.DataFrame:
    """
    Sequential trade sim — one trade at a time.
    Uses numpy arrays for speed instead of .iloc access.
    """
    sl_cfg       = cfg['stoploss']      if cfg else {}
    prem_cfg     = cfg['premium']       if cfg else {}
    candle_cfg   = cfg['candle_filter'] if cfg else {}

    sl_pct         = sl_cfg.get('fixed_sl_pct', 0.10)
    trail_enabled  = sl_cfg.get('trailing_enabled', False)
    trail_pct      = sl_cfg.get('trail_pct', 0.005)
    activation_pct = sl_cfg.get('activation_pct', 0.003)

    leverage       = prem_cfg.get('leverage_factor', 5)
    atr_mult       = prem_cfg.get('atr_multiplier', 0.4)
    min_prem       = prem_cfg.get('min_premium', 20.0)

    body_ratio_min = candle_cfg.get('min_body_ratio', 0.50)
    body_atr_min   = candle_cfg.get('min_body_atr_ratio', 0.20)
    conf_ratio_min = candle_cfg.get('confirmation_body_ratio', 0.40)

    n = len(df)
    closes = df['close'].values
    prev_closes = df['prev_close'].values
    ema13 = df['ema13'].values
    prev_ema13 = df['prev_ema13'].values
    ema33 = df['ema33'].values
    prev_ema33 = df['prev_ema33'].values
    atrs = df['atr'].values
    opens = df['open'].values
    highs = df['high'].values
    lows = df['low'].values
    call_sig = df['call_signal'].values
    put_sig = df['put_signal'].values
    trend_ok = df['trend_ok'].values
    trigger_emas = df['trigger_ema'].values
    timestamps = df.index.values

    trades = []
    in_trade = False
    trade_type = None
    entry_price = 0.0
    entry_premium = 0.0
    sl_price = 0.0
    entry_time = None
    entry_trigger = ''
    filtered_count = 0
    peak_spot = 0.0        # highest (CALL) / lowest (PUT) spot during trade
    trail_active = False   # has trailing SL been activated?

    # Confirmation candle state
    pending_signal = None   # 'CALL' or 'PUT'
    pending_trigger = ''    # which EMA triggered

    for i in range(2, n):
        c = closes[i]
        pc = prev_closes[i]

        if in_trade:
            # Simulate premium movement
            pct_change = (c - entry_price) / entry_price
            if trade_type == 'CALL':
                curr_premium = entry_premium * (1 + pct_change * leverage)
            else:
                curr_premium = entry_premium * (1 - pct_change * leverage)
            curr_premium = max(curr_premium, 0.5)

            # Update peak spot
            if trade_type == 'CALL':
                peak_spot = max(peak_spot, c)
            else:
                peak_spot = min(peak_spot, c)

            exit_reason = None

            # 1. Trailing SL check (spot-based)
            if trail_enabled:
                if trade_type == 'CALL':
                    if peak_spot >= entry_price * (1 + activation_pct):
                        trail_active = True
                        trail_sl_spot = peak_spot * (1 - trail_pct)
                        if c <= trail_sl_spot:
                            exit_reason = 'TRAIL_SL_HIT'
                else:  # PUT
                    if peak_spot <= entry_price * (1 - activation_pct):
                        trail_active = True
                        trail_sl_spot = peak_spot * (1 + trail_pct)
                        if c >= trail_sl_spot:
                            exit_reason = 'TRAIL_SL_HIT'

            # 2. Fixed SL check on premium
            if not exit_reason and curr_premium <= sl_price:
                exit_reason = 'SL_HIT'

            # 3. Exit on EMA33 cross
            if not exit_reason:
                if trade_type == 'CALL':
                    if (pc >= prev_ema33[i] and c < ema33[i]):
                        exit_reason = 'CROSS_EMA33'
                else:  # PUT
                    if (pc <= prev_ema33[i] and c > ema33[i]):
                        exit_reason = 'CROSS_EMA33'

            if exit_reason:
                pnl = curr_premium - entry_premium
                trades.append({
                    'type': trade_type,
                    'entry_time': entry_time,
                    'exit_time': timestamps[i],
                    'entry_spot': entry_price,
                    'exit_spot': c,
                    'entry_premium': entry_premium,
                    'exit_premium': round(curr_premium, 2),
                    'sl_price': sl_price,
                    'pnl_per_lot': round(pnl, 2),
                    'exit_reason': exit_reason,
                    'trigger_ema': entry_trigger,
                    'result': 'WIN' if pnl > 0 else 'LOSS',
                    'trail_active': trail_active,
                    'peak_spot': round(peak_spot, 2),
                })
                in_trade = False
                trail_active = False
            continue

        # If we have a pending signal, confirm on THIS candle
        if pending_signal is not None:
            confirmed = False
            conf_body = abs(closes[i] - opens[i])
            conf_range = highs[i] - lows[i]
            conf_body_ratio = conf_body / conf_range if conf_range > 0 else 0

            if pending_signal == 'CALL' and c > ema13[i] and conf_body_ratio >= conf_ratio_min:
                confirmed = True
            elif pending_signal == 'PUT' and c < ema13[i] and conf_body_ratio >= conf_ratio_min:
                confirmed = True

            if confirmed:
                trade_type = pending_signal
                entry_price = c
                entry_premium = round(max(atrs[i] * atr_mult, min_prem), 2)
                sl_price = round(entry_premium * (1 - sl_pct), 2)
                entry_time = timestamps[i]
                entry_trigger = pending_trigger
                in_trade = True
                peak_spot = c  # Initialize peak spot tracker
                trail_active = False

            # Clear pending regardless (one-candle window)
            pending_signal = None
            pending_trigger = ''
            continue

        # New signal check — don't enter now, set pending for next candle
        if call_sig[i] or put_sig[i]:
            if not trend_ok[i]:
                filtered_count += 1
                continue

            # Reject weak/doji crossover candles
            body = abs(closes[i] - opens[i])
            candle_range = highs[i] - lows[i]
            body_ratio = body / candle_range if candle_range > 0 else 0
            body_vs_atr = body / atrs[i] if atrs[i] > 0 else 0

            if body_ratio < body_ratio_min or body_vs_atr < body_atr_min:
                filtered_count += 1
                continue

            pending_signal = 'CALL' if call_sig[i] else 'PUT'
            pending_trigger = trigger_emas[i]

    df_trades = pd.DataFrame(trades) if trades else pd.DataFrame()
    return df_trades, filtered_count


# ══════════════════════════════════════════════════════════════
#  BACKTEST STATS
# ══════════════════════════════════════════════════════════════

def compute_stats(df_trades: pd.DataFrame,
                  initial_capital: float = 100000.0,
                  lot_size: int = 50) -> dict:
    if df_trades.empty:
        return {'error': 'No trades'}

    df = df_trades.copy()
    df['pnl_total'] = df['pnl_per_lot'] * lot_size
    df['cum_pnl'] = df['pnl_total'].cumsum()
    df['capital'] = initial_capital + df['cum_pnl']

    # Duration (compute before slicing)
    df['entry_time'] = pd.to_datetime(df['entry_time'])
    df['exit_time'] = pd.to_datetime(df['exit_time'])
    df['duration'] = df['exit_time'] - df['entry_time']

    wins = df[df['result'] == 'WIN']
    losses = df[df['result'] == 'LOSS']
    calls = df[df['type'] == 'CALL']
    puts = df[df['type'] == 'PUT']
    sl_hits = df[df['exit_reason'] == 'SL_HIT']
    trail_sl_hits = df[df['exit_reason'] == 'TRAIL_SL_HIT']

    # Drawdown
    rolling_max = df['cum_pnl'].cummax()
    drawdown = df['cum_pnl'] - rolling_max
    max_dd = drawdown.min()

    avg_dur = df['duration'].mean()
    avg_win_dur = wins['duration'].mean() if not wins.empty else pd.Timedelta(0)
    avg_loss_dur = losses['duration'].mean() if not losses.empty else pd.Timedelta(0)

    # Streak
    results = df['result'].values
    max_win_streak = max_loss_streak = cur_win = cur_loss = 0
    for r in results:
        if r == 'WIN':
            cur_win += 1; cur_loss = 0
            max_win_streak = max(max_win_streak, cur_win)
        else:
            cur_loss += 1; cur_win = 0
            max_loss_streak = max(max_loss_streak, cur_loss)

    # Risk-reward
    avg_win = wins['pnl_total'].mean() if not wins.empty else 0
    avg_loss = abs(losses['pnl_total'].mean()) if not losses.empty else 0
    rr_ratio = avg_win / avg_loss if avg_loss > 0 else float('inf')

    # Profit factor
    gross_profit = wins['pnl_total'].sum() if not wins.empty else 0
    gross_loss = abs(losses['pnl_total'].sum()) if not losses.empty else 0
    profit_factor = gross_profit / gross_loss if gross_loss > 0 else float('inf')

    # Expectancy per trade
    expectancy = df['pnl_total'].mean()

    # Sharpe-like (trade-level)
    trade_returns = df['pnl_total']
    sharpe = (trade_returns.mean() / trade_returns.std()) * np.sqrt(252) if trade_returns.std() > 0 else 0

    # Monthly breakdown
    df['month'] = df['exit_time'].dt.to_period('M')
    monthly = df.groupby('month').agg(
        trades=('pnl_total', 'count'),
        pnl=('pnl_total', 'sum'),
        wins=('result', lambda x: (x == 'WIN').sum()),
    )
    monthly['win_rate'] = (monthly['wins'] / monthly['trades'] * 100).round(1)

    # Yearly breakdown
    df['year'] = df['exit_time'].dt.year
    yearly = df.groupby('year').agg(
        trades=('pnl_total', 'count'),
        pnl=('pnl_total', 'sum'),
        wins=('result', lambda x: (x == 'WIN').sum()),
    )
    yearly['win_rate'] = (yearly['wins'] / yearly['trades'] * 100).round(1)

    # CALL vs PUT breakdown
    call_wins = calls[calls['result'] == 'WIN']
    put_wins = puts[puts['result'] == 'WIN']

    return {
        'trades_df': df,
        'total_trades': len(df),
        'call_trades': len(calls),
        'put_trades': len(puts),
        'wins': len(wins),
        'losses': len(losses),
        'sl_hits': len(sl_hits),
        'trail_sl_hits': len(trail_sl_hits),
        'win_rate': len(wins) / len(df) * 100,
        'call_win_rate': len(call_wins) / len(calls) * 100 if len(calls) > 0 else 0,
        'put_win_rate': len(put_wins) / len(puts) * 100 if len(puts) > 0 else 0,
        'total_pnl': df['pnl_total'].sum(),
        'avg_win': avg_win,
        'avg_loss': -avg_loss,
        'rr_ratio': rr_ratio,
        'profit_factor': profit_factor,
        'expectancy': expectancy,
        'sharpe': sharpe,
        'max_drawdown': max_dd,
        'max_dd_pct': max_dd / initial_capital * 100,
        'final_capital': df['capital'].iloc[-1],
        'return_pct': (df['capital'].iloc[-1] - initial_capital) / initial_capital * 100,
        'initial_capital': initial_capital,
        'lot_size': lot_size,
        'gross_profit': gross_profit,
        'gross_loss': -gross_loss,
        'avg_duration': avg_dur,
        'avg_win_duration': avg_win_dur,
        'avg_loss_duration': avg_loss_dur,
        'max_win_streak': max_win_streak,
        'max_loss_streak': max_loss_streak,
        'max_single_win': wins['pnl_total'].max() if not wins.empty else 0,
        'max_single_loss': losses['pnl_total'].min() if not losses.empty else 0,
        'monthly': monthly,
        'yearly': yearly,
        'call_pnl': calls['pnl_total'].sum() if not calls.empty else 0,
        'put_pnl': puts['pnl_total'].sum() if not puts.empty else 0,
    }


# ══════════════════════════════════════════════════════════════
#  PRINT RESULTS
# ══════════════════════════════════════════════════════════════

def print_results(stats: dict, filtered_count: int):
    if 'error' in stats:
        print(f"\n  {stats['error']}")
        return

    s = stats
    sep = "=" * 62

    print(f"\n{sep}")
    print(f"  NIFTY EMA 13/33 OPTIONS STRATEGY — BACKTEST RESULTS")
    print(f"  Capital: Rs.{s['initial_capital']:,.0f}  |  Lot Size: {s['lot_size']}")
    print(sep)

    print(f"\n  --- TRADE SUMMARY ---")
    print(f"  Total Trades     : {s['total_trades']}")
    print(f"  CALL Trades      : {s['call_trades']}")
    print(f"  PUT Trades       : {s['put_trades']}")
    print(f"  Wins             : {s['wins']}")
    print(f"  Losses           : {s['losses']}")
    print(f"  SL Hits (fixed)  : {s['sl_hits']}")
    print(f"  SL Hits (trail)  : {s['trail_sl_hits']}")
    print(f"  Filtered (chop)  : {filtered_count}")

    print(f"\n  --- WIN RATES ---")
    print(f"  Overall Win Rate : {s['win_rate']:.1f}%")
    print(f"  CALL Win Rate    : {s['call_win_rate']:.1f}%")
    print(f"  PUT Win Rate     : {s['put_win_rate']:.1f}%")

    print(f"\n  --- P&L ---")
    print(f"  Total PnL        : Rs.{s['total_pnl']:>+12,.0f}")
    print(f"  CALL PnL         : Rs.{s['call_pnl']:>+12,.0f}")
    print(f"  PUT PnL          : Rs.{s['put_pnl']:>+12,.0f}")
    print(f"  Gross Profit     : Rs.{s['gross_profit']:>+12,.0f}")
    print(f"  Gross Loss       : Rs.{s['gross_loss']:>+12,.0f}")
    print(f"  Avg Win          : Rs.{s['avg_win']:>+12,.0f}")
    print(f"  Avg Loss         : Rs.{s['avg_loss']:>+12,.0f}")
    print(f"  Best Trade       : Rs.{s['max_single_win']:>+12,.0f}")
    print(f"  Worst Trade      : Rs.{s['max_single_loss']:>+12,.0f}")

    print(f"\n  --- RISK METRICS ---")
    print(f"  Profit Factor    : {s['profit_factor']:.2f}x")
    print(f"  Risk:Reward      : 1:{s['rr_ratio']:.2f}")
    print(f"  Expectancy/Trade : Rs.{s['expectancy']:>+,.0f}")
    print(f"  Sharpe (trade)   : {s['sharpe']:.2f}")
    print(f"  Max Drawdown     : Rs.{s['max_drawdown']:>+12,.0f} ({s['max_dd_pct']:.1f}%)")
    print(f"  Max Win Streak   : {s['max_win_streak']}")
    print(f"  Max Loss Streak  : {s['max_loss_streak']}")

    print(f"\n  --- DURATIONS ---")
    print(f"  Avg Trade        : {s['avg_duration']}")
    print(f"  Avg Win          : {s['avg_win_duration']}")
    print(f"  Avg Loss         : {s['avg_loss_duration']}")

    print(f"\n  --- CAPITAL ---")
    print(f"  Initial Capital  : Rs.{s['initial_capital']:>12,.0f}")
    print(f"  Final Capital    : Rs.{s['final_capital']:>12,.0f}")
    print(f"  Return           : {s['return_pct']:>+.1f}%")

    # Yearly breakdown
    print(f"\n  --- YEARLY BREAKDOWN ---")
    print(f"  {'Year':>6}  {'Trades':>7}  {'Wins':>5}  {'WinRate':>8}  {'PnL':>14}")
    print(f"  {'-'*48}")
    for yr, row in s['yearly'].iterrows():
        print(f"  {yr:>6}  {row['trades']:>7}  {row['wins']:>5}  {row['win_rate']:>7.1f}%  Rs.{row['pnl']:>+11,.0f}")

    # Monthly breakdown (last 24 months)
    print(f"\n  --- MONTHLY BREAKDOWN (recent) ---")
    print(f"  {'Month':>8}  {'Trades':>7}  {'Wins':>5}  {'WinRate':>8}  {'PnL':>14}")
    print(f"  {'-'*50}")
    for m, row in s['monthly'].tail(24).iterrows():
        print(f"  {str(m):>8}  {row['trades']:>7}  {row['wins']:>5}  {row['win_rate']:>7.1f}%  Rs.{row['pnl']:>+11,.0f}")

    print(f"\n{sep}")


# ══════════════════════════════════════════════════════════════
#  CHARTS
# ══════════════════════════════════════════════════════════════

def plot_results(stats: dict):
    if 'error' in stats:
        return

    df = stats['trades_df']
    fig = plt.figure(figsize=(18, 16))
    fig.patch.set_facecolor('#0d1117')
    gs = GridSpec(3, 2, figure=fig, hspace=0.35, wspace=0.25)

    dark_style = {
        'facecolor': '#0d1117',
        'tick_color': '#8b949e',
        'spine_color': '#21262d',
        'text_color': '#e6edf3',
        'grid_color': '#21262d',
    }

    def style_ax(ax):
        ax.set_facecolor(dark_style['facecolor'])
        ax.tick_params(colors=dark_style['tick_color'], labelsize=8)
        for spine in ax.spines.values():
            spine.set_color(dark_style['spine_color'])
        ax.grid(True, alpha=0.15, color=dark_style['grid_color'])

    # 1. Equity Curve (top, full width)
    ax1 = fig.add_subplot(gs[0, :])
    style_ax(ax1)
    cum_pnl = df['cum_pnl'].values
    capital = df['capital'].values
    x = np.arange(len(df))
    color = '#3fb950' if cum_pnl[-1] >= 0 else '#f85149'
    ax1.plot(x, capital, color=color, lw=1.5)
    ax1.fill_between(x, stats['initial_capital'], capital,
                     where=capital >= stats['initial_capital'],
                     alpha=0.12, color='#3fb950')
    ax1.fill_between(x, stats['initial_capital'], capital,
                     where=capital < stats['initial_capital'],
                     alpha=0.12, color='#f85149')
    ax1.axhline(stats['initial_capital'], color='#8b949e', lw=0.8, ls='--', alpha=0.5)
    # Mark wins and losses
    win_mask = df['result'] == 'WIN'
    loss_mask = df['result'] == 'LOSS'
    ax1.scatter(x[win_mask], capital[win_mask], color='#3fb950', s=15, zorder=5, alpha=0.6)
    ax1.scatter(x[loss_mask], capital[loss_mask], color='#f85149', s=15, zorder=5, alpha=0.6)
    ax1.set_title(f"Equity Curve  |  Rs.{stats['initial_capital']:,.0f} -> Rs.{stats['final_capital']:,.0f}  ({stats['return_pct']:+.1f}%)",
                  color=dark_style['text_color'], fontsize=11, fontweight='bold')
    ax1.set_ylabel('Capital (Rs.)', color='#8b949e', fontsize=9)
    ax1.set_xlabel('Trade #', color='#8b949e', fontsize=9)
    ax1.yaxis.set_major_formatter(mticker.FuncFormatter(lambda v, p: f'{v:,.0f}'))

    # 2. Drawdown
    ax2 = fig.add_subplot(gs[1, 0])
    style_ax(ax2)
    rolling_max = pd.Series(cum_pnl).cummax()
    drawdown = cum_pnl - rolling_max.values
    ax2.fill_between(x, 0, drawdown, color='#f85149', alpha=0.5)
    ax2.plot(x, drawdown, color='#f85149', lw=0.8)
    ax2.axhline(0, color='#8b949e', lw=0.5)
    ax2.set_title(f'Drawdown  |  Max: Rs.{stats["max_drawdown"]:,.0f} ({stats["max_dd_pct"]:.1f}%)',
                  color=dark_style['text_color'], fontsize=10)
    ax2.set_ylabel('Drawdown (Rs.)', color='#8b949e', fontsize=9)
    ax2.set_xlabel('Trade #', color='#8b949e', fontsize=9)

    # 3. Trade P&L Distribution
    ax3 = fig.add_subplot(gs[1, 1])
    style_ax(ax3)
    pnls = df['pnl_total'].values
    colors = ['#3fb950' if p >= 0 else '#f85149' for p in pnls]
    ax3.bar(x, pnls, color=colors, alpha=0.7, width=0.8)
    ax3.axhline(0, color='#8b949e', lw=0.5)
    ax3.axhline(stats['expectancy'], color='#f0a500', lw=1, ls='--',
                label=f'Avg: Rs.{stats["expectancy"]:+,.0f}')
    ax3.legend(facecolor='#161b22', edgecolor='#30363d', labelcolor='#e6edf3', fontsize=8)
    ax3.set_title('Per-Trade P&L', color=dark_style['text_color'], fontsize=10)
    ax3.set_ylabel('P&L (Rs.)', color='#8b949e', fontsize=9)
    ax3.set_xlabel('Trade #', color='#8b949e', fontsize=9)

    # 4. Monthly P&L Heatmap
    ax4 = fig.add_subplot(gs[2, 0])
    style_ax(ax4)
    monthly = stats['monthly'].copy()
    monthly.index = monthly.index.astype(str)
    months_pnl = monthly['pnl'].values
    month_colors = ['#3fb950' if p >= 0 else '#f85149' for p in months_pnl]
    bars = ax4.bar(range(len(monthly)), months_pnl, color=month_colors, alpha=0.7)
    ax4.axhline(0, color='#8b949e', lw=0.5)
    # Show labels for every 3rd month
    tick_positions = list(range(0, len(monthly), 3))
    ax4.set_xticks(tick_positions)
    ax4.set_xticklabels([monthly.index[i] for i in tick_positions],
                        rotation=45, ha='right', fontsize=7)
    ax4.set_title('Monthly P&L', color=dark_style['text_color'], fontsize=10)
    ax4.set_ylabel('P&L (Rs.)', color='#8b949e', fontsize=9)

    # 5. Win Rate by Year (bar chart)
    ax5 = fig.add_subplot(gs[2, 1])
    style_ax(ax5)
    yearly = stats['yearly']
    years = [str(y) for y in yearly.index]
    wr = yearly['win_rate'].values
    wr_colors = ['#3fb950' if w >= 50 else '#f85149' for w in wr]
    bars = ax5.bar(years, wr, color=wr_colors, alpha=0.7)
    ax5.axhline(50, color='#f0a500', lw=1, ls='--', alpha=0.7, label='50% line')
    for bar, val in zip(bars, wr):
        ax5.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 1,
                 f'{val:.1f}%', ha='center', color='#e6edf3', fontsize=8)
    ax5.set_title('Win Rate by Year', color=dark_style['text_color'], fontsize=10)
    ax5.set_ylabel('Win Rate %', color='#8b949e', fontsize=9)
    ax5.set_ylim(0, 100)
    ax5.legend(facecolor='#161b22', edgecolor='#30363d', labelcolor='#e6edf3', fontsize=8)

    save_path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             'backtest_results.png')
    plt.savefig(save_path, dpi=150, bbox_inches='tight', facecolor='#0d1117')
    plt.close()
    print(f"\n  Chart saved: {save_path}")


# ══════════════════════════════════════════════════════════════
#  MAIN
# ══════════════════════════════════════════════════════════════

def main():
    cfg = load_config()
    sl_cfg = cfg['stoploss']
    bt_cfg = cfg['backtest']

    trail_info = ""
    if sl_cfg['trailing_enabled']:
        trail_info = f"  Trail: {sl_cfg['trail_pct']*100:.1f}% (activate {sl_cfg['activation_pct']*100:.1f}%)"

    print("\n" + "=" * 62)
    print("  NIFTY EMA 13/33 CROSSOVER — FULL BACKTEST")
    print(f"  Fixed SL: {sl_cfg['fixed_sl_pct']*100:.0f}%{trail_info}")
    print("=" * 62)

    # Load data
    csv_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), '5min.csv')
    df = pd.read_csv(csv_path, index_col='date', parse_dates=True)
    df.columns = [c.lower() for c in df.columns]
    print(f"\n  Data: {len(df):,} candles")
    print(f"  From: {df.index[0]}")
    print(f"  To  : {df.index[-1]}")
    days = df.index.normalize().nunique()
    print(f"  Days: {days:,} trading days (~{days/252:.1f} years)")

    # Add indicators
    print("\n  Computing indicators...")
    df = add_indicators(df, cfg)

    # Detect crossovers (vectorized)
    print("  Detecting crossovers...")
    df = detect_crossovers(df, cfg)

    # Simulate trades
    print("  Simulating trades...")
    df_trades, filtered_count = simulate_trades(df, cfg)

    if df_trades.empty:
        print("\n  No trades generated!")
        return

    print(f"  {len(df_trades)} trades found, {filtered_count} filtered by chop filter")

    # Compute stats
    stats = compute_stats(df_trades,
                          initial_capital=bt_cfg['initial_capital'],
                          lot_size=bt_cfg['lot_size'])
    print_results(stats, filtered_count)

    # Charts
    print("\n  Generating charts...")
    plot_results(stats)

    # Save trade log to CSV
    trade_log_path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                  'backtest_trades.csv')
    df_trades_out = stats['trades_df'].copy()
    df_trades_out = df_trades_out.drop(columns=['cum_pnl', 'capital', 'month', 'year', 'duration'], errors='ignore')
    df_trades_out.to_csv(trade_log_path, index=False)
    print(f"  Trade log saved: {trade_log_path}")
    print("\n  Done!")


if __name__ == "__main__":
    main()
