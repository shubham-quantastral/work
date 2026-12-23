"""
╔══════════════════════════════════════════════════════════════════╗
║         NIFTY OPTIONS — EMA 13/33 CROSSOVER STRATEGY            ║
╠══════════════════════════════════════════════════════════════════╣
║  CALL BUY  → Price crosses EMA13 or EMA33 from BELOW to ABOVE   ║
║  CALL EXIT → Price crosses EMA13 or EMA33 from ABOVE to BELOW   ║
║                                                                  ║
║  PUT BUY   → Price crosses EMA13 or EMA33 from ABOVE to BELOW   ║
║  PUT EXIT  → Price crosses EMA13 or EMA33 from BELOW to ABOVE   ║
║                                                                  ║
║  STOPLOSS  → 10% of option premium at entry                      ║
║  RULE      → Only ONE trade at a time (Call OR Put)              ║
║  FILTER    → ADX + ATR Z-Score to avoid choppy markets           ║
╚══════════════════════════════════════════════════════════════════╝
"""

import pandas as pd
import numpy as np
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
from matplotlib.gridspec import GridSpec
from dataclasses import dataclass, field
from typing import Optional
import warnings
warnings.filterwarnings('ignore')


# ══════════════════════════════════════════════════════════════
#  SECTION 1 — INDICATORS
# ══════════════════════════════════════════════════════════════

def ema(series: pd.Series, period: int) -> pd.Series:
    return series.ewm(span=period, adjust=False).mean()


def calc_atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    prev_close = df['close'].shift(1)
    tr = pd.concat([
        df['high'] - df['low'],
        (df['high'] - prev_close).abs(),
        (df['low']  - prev_close).abs()
    ], axis=1).max(axis=1)
    return tr.ewm(span=period, adjust=False).mean()


def calc_adx(df: pd.DataFrame, period: int = 14):
    high, low, close = df['high'], df['low'], df['close']
    prev_close = close.shift(1)
    prev_high  = high.shift(1)
    prev_low   = low.shift(1)

    tr = pd.concat([
        high - low,
        (high - prev_close).abs(),
        (low  - prev_close).abs()
    ], axis=1).max(axis=1)

    plus_dm  = np.where((high - prev_high) > (prev_low - low),
                         np.maximum(high - prev_high, 0), 0.0)
    minus_dm = np.where((prev_low - low) > (high - prev_high),
                         np.maximum(prev_low - low, 0), 0.0)

    atr_s    = pd.Series(tr.values).ewm(span=period, adjust=False).mean()
    plus_di  = 100 * pd.Series(plus_dm).ewm(span=period, adjust=False).mean() / atr_s
    minus_di = 100 * pd.Series(minus_dm).ewm(span=period, adjust=False).mean() / atr_s

    dx  = (100 * (plus_di - minus_di).abs() /
           (plus_di + minus_di).replace(0, np.nan)).fillna(0)
    adx = dx.ewm(span=period, adjust=False).mean()

    return (pd.Series(adx.values,      index=df.index),
            pd.Series(plus_di.values,  index=df.index),
            pd.Series(minus_di.values, index=df.index))


def add_indicators(df: pd.DataFrame) -> pd.DataFrame:
    """
    Sirf OHLC data chahiye — volume ki zaroorat nahi.
    Nifty Index pe volume reliable nahi hota.
    """
    df = df.copy()

    # Volume column hai toh hata do — use nahi hota
    if 'volume' in df.columns:
        df.drop(columns=['volume'], inplace=True)

    df['ema13']       = ema(df['close'], 13)
    df['ema33']       = ema(df['close'], 33)
    df['atr']         = calc_atr(df, 14)

    atr_mean          = df['atr'].rolling(20).mean()
    atr_std           = df['atr'].rolling(20).std()
    df['atr_z']       = (df['atr'] - atr_mean) / atr_std.replace(0, np.nan)

    df['adx'], df['plus_di'], df['minus_di'] = calc_adx(df, 14)
    df['ema33_slope'] = df['ema33'].diff(3) / 3
    df['is_green']    = df['close'] >= df['open']

    # Previous candle values for crossover detection
    df['prev_close']  = df['close'].shift(1)
    df['prev_ema13']  = df['ema13'].shift(1)
    df['prev_ema33']  = df['ema33'].shift(1)
    return df


# ══════════════════════════════════════════════════════════════
#  SECTION 2 — CROSSOVER DETECTION
# ══════════════════════════════════════════════════════════════

def crossed_above(curr_price, prev_price, curr_ema, prev_ema) -> bool:
    """Price was BELOW EMA → now ABOVE EMA  (bullish cross → CALL signal)"""
    return (prev_price <= prev_ema) and (curr_price > curr_ema)


def crossed_below(curr_price, prev_price, curr_ema, prev_ema) -> bool:
    """Price was ABOVE EMA → now BELOW EMA  (bearish cross → PUT signal)"""
    return (prev_price >= prev_ema) and (curr_price < curr_ema)


# ══════════════════════════════════════════════════════════════
#  SECTION 3 — TREND FILTER
# ══════════════════════════════════════════════════════════════

def is_trending(row: pd.Series,
                adx_thresh: float = 20.0,
                atr_z_thresh: float = -1.0,
                slope_thresh: float = 0.3) -> tuple[bool, str]:
    reasons = []
    ok = True

    if row['adx'] <= adx_thresh:
        reasons.append(f"ADX={row['adx']:.1f}")
        ok = False
    if row['atr_z'] <= atr_z_thresh:
        reasons.append(f"ATR_Z={row['atr_z']:.2f}")
        ok = False
    if abs(row['ema33_slope']) <= slope_thresh:
        reasons.append("EMA33 flat")
        ok = False

    return ok, " | ".join(reasons) if reasons else "Trend OK"


# ══════════════════════════════════════════════════════════════
#  SECTION 4 — TRADE DATACLASS
# ══════════════════════════════════════════════════════════════

@dataclass
class Trade:
    trade_type   : str        # 'CALL' or 'PUT'
    entry_time   : object
    entry_price  : float      # Nifty spot price at entry
    option_premium: float     # Simulated option premium at entry
    sl_price     : float      # 10% below option premium
    trigger_ema  : str        # Which EMA triggered (EMA13 or EMA33)

    exit_time    : object     = None
    exit_price   : float      = None
    exit_premium : float      = None
    exit_reason  : str        = None
    pnl          : float      = None
    result       : str        = None


# ══════════════════════════════════════════════════════════════
#  SECTION 5 — OPTION PREMIUM SIMULATOR
# ══════════════════════════════════════════════════════════════

def simulate_option_premium(spot: float, trade_type: str, atr: float) -> float:
    """
    Simple option premium simulator based on ATR.
    In live trading — replace this with real Angel One option price.
    
    ATM option premium ≈ 0.4 × ATR (approximate Black-Scholes intuition)
    """
    base_premium = max(atr * 0.4, 20.0)  # minimum ₹20 premium
    # Add slight spread for realism
    spread = np.random.uniform(0.98, 1.02)
    return round(base_premium * spread, 2)


# ══════════════════════════════════════════════════════════════
#  SECTION 6 — MAIN SIGNAL ENGINE
# ══════════════════════════════════════════════════════════════

def generate_signals(df: pd.DataFrame,
                     sl_pct: float = 0.10) -> tuple[pd.DataFrame, list[Trade]]:
    """
    Core logic:

    CALL BUY  : price crosses EMA13 or EMA33 from below → up
    CALL EXIT : price crosses EMA13 or EMA33 from above → down
                OR 10% SL hit on option premium

    PUT BUY   : price crosses EMA13 or EMA33 from above → down
    PUT EXIT  : price crosses EMA13 or EMA33 from below → up
                OR 10% SL hit on option premium

    One trade at a time.
    """
    df = df.copy()
    df['signal']       = ''       # 'CALL_BUY', 'CALL_EXIT', 'PUT_BUY', 'PUT_EXIT', 'SL_HIT'
    df['filtered']     = False

    trades: list[Trade] = []
    current_trade: Optional[Trade] = None

    for i in range(2, len(df)):
        row       = df.iloc[i]
        prev      = df.iloc[i - 1]
        idx       = df.index[i]

        curr_close = row['close']
        prev_close = prev['close']
        curr_e13   = row['ema13'];  prev_e13 = prev['ema13']
        curr_e33   = row['ema33'];  prev_e33 = prev['ema33']

        # ── MANAGE OPEN TRADE ──────────────────────────────────
        if current_trade is not None:

            # Simulate current option premium movement
            # Call premium rises when price rises, put premium rises when price falls
            price_change_pct = (curr_close - current_trade.entry_price) / current_trade.entry_price
            if current_trade.trade_type == 'CALL':
                curr_premium = current_trade.option_premium * (1 + price_change_pct * 5)
            else:
                curr_premium = current_trade.option_premium * (1 - price_change_pct * 5)
            curr_premium = max(curr_premium, 0.5)

            exit_reason = None
            exit_signal = ''

            # 1. Check 10% Stoploss on option premium
            if curr_premium <= current_trade.sl_price:
                exit_reason = f"SL Hit (Premium ₹{curr_premium:.1f} ≤ SL ₹{current_trade.sl_price:.1f})"
                exit_signal = 'SL_HIT'

            # 2. CALL EXIT: price crosses EMA13 or EMA33 from above to below
            elif current_trade.trade_type == 'CALL':
                if crossed_below(curr_close, prev_close, curr_e13, prev_e13):
                    exit_reason = "Price crossed EMA13 from above ↓"
                    exit_signal = 'CALL_EXIT'
                elif crossed_below(curr_close, prev_close, curr_e33, prev_e33):
                    exit_reason = "Price crossed EMA33 from above ↓"
                    exit_signal = 'CALL_EXIT'

            # 3. PUT EXIT: price crosses EMA13 or EMA33 from below to above
            elif current_trade.trade_type == 'PUT':
                if crossed_above(curr_close, prev_close, curr_e13, prev_e13):
                    exit_reason = "Price crossed EMA13 from below ↑"
                    exit_signal = 'PUT_EXIT'
                elif crossed_above(curr_close, prev_close, curr_e33, prev_e33):
                    exit_reason = "Price crossed EMA33 from below ↑"
                    exit_signal = 'PUT_EXIT'

            if exit_reason:
                pnl = curr_premium - current_trade.option_premium
                current_trade.exit_time    = idx
                current_trade.exit_price   = curr_close
                current_trade.exit_premium = curr_premium
                current_trade.exit_reason  = exit_reason
                current_trade.pnl          = pnl
                current_trade.result       = 'WIN' if pnl > 0 else 'LOSS'
                trades.append(current_trade)
                df.at[idx, 'signal'] = exit_signal
                current_trade = None
            continue  # Don't check for new entry while in trade

        # ── CHECK FOR NEW ENTRY (no open trade) ───────────────
        trend_ok, trend_reason = is_trending(row)

        call_signal = None
        put_signal  = None

        # CALL: price crosses EMA13 from below
        if crossed_above(curr_close, prev_close, curr_e13, prev_e13):
            call_signal = ('CALL', 'EMA13', 'crossed EMA13 from below ↑')
        # CALL: price crosses EMA33 from below
        elif crossed_above(curr_close, prev_close, curr_e33, prev_e33):
            call_signal = ('CALL', 'EMA33', 'crossed EMA33 from below ↑')
        # PUT: price crosses EMA13 from above
        elif crossed_below(curr_close, prev_close, curr_e13, prev_e13):
            put_signal  = ('PUT',  'EMA13', 'crossed EMA13 from above ↓')
        # PUT: price crosses EMA33 from above
        elif crossed_below(curr_close, prev_close, curr_e33, prev_e33):
            put_signal  = ('PUT',  'EMA33', 'crossed EMA33 from above ↓')

        triggered = call_signal or put_signal

        if triggered:
            if trend_ok:
                ttype, t_ema, reason = triggered
                premium  = simulate_option_premium(curr_close, ttype, row['atr'])
                sl_price = round(premium * (1 - sl_pct), 2)

                current_trade = Trade(
                    trade_type    = ttype,
                    entry_time    = idx,
                    entry_price   = curr_close,
                    option_premium= premium,
                    sl_price      = sl_price,
                    trigger_ema   = t_ema,
                )
                df.at[idx, 'signal'] = f'{ttype}_BUY'
            else:
                df.at[idx, 'filtered'] = True

    return df, trades


# ══════════════════════════════════════════════════════════════
#  SECTION 7 — BACKTESTER & STATS
# ══════════════════════════════════════════════════════════════

def run_backtest(trades: list[Trade],
                 initial_capital: float = 100000.0,
                 lot_size: int = 50) -> dict:
    if not trades:
        return {'error': 'No trades generated'}

    capital  = initial_capital
    records  = []

    for t in trades:
        if t.exit_time is None:
            continue
        trade_pnl = t.pnl * lot_size
        capital  += trade_pnl
        records.append({
            'type'         : t.trade_type,
            'entry_time'   : t.entry_time,
            'exit_time'    : t.exit_time,
            'entry_spot'   : t.entry_price,
            'exit_spot'    : t.exit_price,
            'entry_premium': t.option_premium,
            'exit_premium' : t.exit_premium,
            'sl_price'     : t.sl_price,
            'pnl_per_lot'  : t.pnl,
            'pnl_total'    : trade_pnl,
            'capital'      : capital,
            'result'       : t.result,
            'exit_reason'  : t.exit_reason,
            'trigger_ema'  : t.trigger_ema,
        })

    df_t = pd.DataFrame(records)
    if df_t.empty:
        return {'error': 'No completed trades'}

    wins    = df_t[df_t['result'] == 'WIN']
    losses  = df_t[df_t['result'] == 'LOSS']
    sl_hits = df_t[df_t['exit_reason'].str.startswith('SL Hit')]
    calls   = df_t[df_t['type'] == 'CALL']
    puts    = df_t[df_t['type'] == 'PUT']

    cum_pnl     = df_t['pnl_total'].cumsum()
    rolling_max = cum_pnl.cummax()
    max_dd      = (cum_pnl - rolling_max).min()

    return {
        'trades_df'      : df_t,
        'total_trades'   : len(df_t),
        'call_trades'    : len(calls),
        'put_trades'     : len(puts),
        'wins'           : len(wins),
        'losses'         : len(losses),
        'sl_hits'        : len(sl_hits),
        'win_rate'       : len(wins) / len(df_t) * 100,
        'total_pnl'      : df_t['pnl_total'].sum(),
        'avg_win'        : wins['pnl_total'].mean()   if not wins.empty   else 0,
        'avg_loss'       : losses['pnl_total'].mean() if not losses.empty else 0,
        'profit_factor'  : (wins['pnl_total'].sum() /
                            abs(losses['pnl_total'].sum())
                            if not losses.empty and losses['pnl_total'].sum() != 0
                            else float('inf')),
        'max_drawdown'   : max_dd,
        'final_capital'  : capital,
        'return_pct'     : (capital - initial_capital) / initial_capital * 100,
        'initial_capital': initial_capital,
        'lot_size'       : lot_size,
    }


def print_stats(stats: dict):
    if 'error' in stats:
        print(f"\n⚠️  {stats['error']}")
        return

    sep = "═" * 55
    print(f"\n{sep}")
    print(f"  📊  BACKTEST RESULTS")
    print(f"  💰  Capital: ₹{stats['initial_capital']:,.0f}  |  Lot Size: {stats['lot_size']}")
    print(sep)
    print(f"  Total Trades   : {stats['total_trades']}")
    print(f"  📞 CALL trades : {stats['call_trades']}")
    print(f"  📉 PUT  trades : {stats['put_trades']}")
    print(f"  ✅ Wins        : {stats['wins']}")
    print(f"  ❌ Losses      : {stats['losses']}")
    print(f"  🛑 SL Hits     : {stats['sl_hits']}")
    print(f"  Win Rate       : {stats['win_rate']:.1f}%")
    print(f"  ─────────────────────────────────────────────────")
    print(f"  Total PnL      : ₹{stats['total_pnl']:>+10,.0f}")
    print(f"  Avg Win        : ₹{stats['avg_win']:>+10,.0f}")
    print(f"  Avg Loss       : ₹{stats['avg_loss']:>+10,.0f}")
    print(f"  Profit Factor  : {stats['profit_factor']:.2f}x")
    print(f"  Max Drawdown   : ₹{stats['max_drawdown']:>+10,.0f}")
    print(f"  Final Capital  : ₹{stats['final_capital']:>10,.0f}")
    print(f"  Return         : {stats['return_pct']:>+.1f}%")
    print(sep)

    df_t = stats['trades_df']
    print(f"\n  📋  TRADE LOG")
    print(f"  {'Type':4}  {'EMA':5}  {'Entry Time':16}  {'Entry ₹':8}  "
          f"{'Premium':8}  {'SL':7}  {'Exit ₹':8}  {'PnL':>8}  Result")
    print("  " + "─" * 90)
    for _, t in df_t.iterrows():
        icon  = "✅" if t['result'] == 'WIN' else "❌"
        etype = str(t['entry_time'])[:16]
        sl_flag = "🛑" if t['exit_reason'].startswith('SL') else "  "
        print(f"  {t['type']:4}  {t['trigger_ema']:5}  {etype:16}  "
              f"{t['entry_spot']:8.1f}  {t['entry_premium']:8.1f}  "
              f"{t['sl_price']:7.1f}  {t['exit_spot']:8.1f}  "
              f"{t['pnl_total']:>+8.0f}  {icon}{sl_flag} {t['exit_reason'][:30]}")


# ══════════════════════════════════════════════════════════════
#  SECTION 8 — CHART
# ══════════════════════════════════════════════════════════════

def plot_chart(df: pd.DataFrame, trades: list[Trade], stats: dict):
    fig = plt.figure(figsize=(20, 14))
    fig.patch.set_facecolor('#0d1117')
    gs  = GridSpec(4, 1, figure=fig,
                   height_ratios=[4, 1, 1, 1.2], hspace=0.06)

    ax1 = fig.add_subplot(gs[0])
    ax2 = fig.add_subplot(gs[1])
    ax3 = fig.add_subplot(gs[2])
    ax4 = fig.add_subplot(gs[3])

    for ax in [ax1, ax2, ax3, ax4]:
        ax.set_facecolor('#0d1117')
        ax.tick_params(colors='#8b949e', labelsize=7)
        for spine in ax.spines.values():
            spine.set_color('#21262d')

    x = np.arange(len(df))

    # ── Candlesticks ──────────────────────────────────────────
    for i, (_, row) in enumerate(df.iterrows()):
        col   = '#3fb950' if row['is_green'] else '#f85149'
        body  = abs(row['close'] - row['open'])
        bot   = min(row['open'], row['close'])
        ax1.bar(i, max(body, 0.1), bottom=bot, color=col, width=0.6, alpha=0.85)
        ax1.plot([i, i], [row['low'], row['high']], color=col, lw=0.7, alpha=0.6)

    # ── EMAs ──────────────────────────────────────────────────
    ax1.plot(x, df['ema13'].values, color='#f0a500', lw=1.6,
             label='EMA 13', zorder=3)
    ax1.plot(x, df['ema33'].values, color='#58a6ff', lw=1.6,
             label='EMA 33', zorder=3)

    # ── Trade zones ───────────────────────────────────────────
    completed = [t for t in trades if t.exit_time is not None]
    idx_list  = list(df.index)

    for t in completed:
        try:
            ei = idx_list.index(t.entry_time)
            xi = idx_list.index(t.exit_time)
            color = '#3fb950' if t.trade_type == 'CALL' else '#f85149'
            ax1.axvspan(ei, xi, alpha=0.06, color=color)
        except ValueError:
            pass

    # ── Entry/Exit markers ────────────────────────────────────
    call_buy_x  = [i for i, (_, r) in enumerate(df.iterrows()) if r['signal'] == 'CALL_BUY']
    put_buy_x   = [i for i, (_, r) in enumerate(df.iterrows()) if r['signal'] == 'PUT_BUY']
    call_exit_x = [i for i, (_, r) in enumerate(df.iterrows())
                   if r['signal'] in ('CALL_EXIT', 'SL_HIT') and
                      any(t.trade_type == 'CALL' and
                          t.exit_time == df.index[i] for t in completed)]
    put_exit_x  = [i for i, (_, r) in enumerate(df.iterrows())
                   if r['signal'] in ('PUT_EXIT', 'SL_HIT') and
                      any(t.trade_type == 'PUT' and
                          t.exit_time == df.index[i] for t in completed)]
    filtered_x  = [i for i, (_, r) in enumerate(df.iterrows()) if r['filtered']]

    # CALL BUY — green up triangle
    ax1.scatter(call_buy_x,
                [df.iloc[i]['low'] * 0.9994 for i in call_buy_x],
                marker='^', color='#3fb950', s=130, zorder=6,
                label='CALL BUY ↑')
    # PUT BUY — red down triangle
    ax1.scatter(put_buy_x,
                [df.iloc[i]['high'] * 1.0006 for i in put_buy_x],
                marker='v', color='#f85149', s=130, zorder=6,
                label='PUT BUY ↓')
    # Exits — square markers
    ax1.scatter(call_exit_x,
                [df.iloc[i]['high'] * 1.0008 for i in call_exit_x],
                marker='s', color='#f0a500', s=80, zorder=6,
                label='EXIT')
    ax1.scatter(put_exit_x,
                [df.iloc[i]['low'] * 0.9992 for i in put_exit_x],
                marker='s', color='#f0a500', s=80, zorder=6)
    # Filtered
    ax1.scatter(filtered_x,
                [df.iloc[i]['low'] * 0.9988 for i in filtered_x],
                marker='x', color='#6e7681', s=50, zorder=4,
                label='Filtered 🚫')

    ax1.set_title(
        "NIFTY Options Strategy — EMA 13/33 Crossover  |  CALL ↑ / PUT ↓  |  10% SL",
        color='#e6edf3', fontsize=12, pad=8, fontweight='bold')
    ax1.legend(loc='upper left', facecolor='#161b22', edgecolor='#30363d',
               labelcolor='#e6edf3', fontsize=8, ncol=5)
    ax1.set_ylabel('Nifty Spot', color='#8b949e', fontsize=9)
    ax1.set_xlim(-1, len(df))

    # ── ADX Panel ─────────────────────────────────────────────
    ax2.plot(x, df['adx'].values,      color='#d2a8ff', lw=1.2, label='ADX')
    ax2.plot(x, df['plus_di'].values,  color='#3fb950', lw=0.8, label='+DI', alpha=0.7)
    ax2.plot(x, df['minus_di'].values, color='#f85149', lw=0.8, label='-DI', alpha=0.7)
    ax2.axhline(20, color='#f0a500', lw=0.8, ls='--', alpha=0.7)
    ax2.fill_between(x,
                     np.where(df['adx'].values > 20,
                              df['adx'].values, 20), 20,
                     alpha=0.1, color='#d2a8ff')
    ax2.set_ylabel('ADX', color='#8b949e', fontsize=8)
    ax2.legend(loc='upper left', facecolor='#161b22', edgecolor='#30363d',
               labelcolor='#e6edf3', fontsize=7, ncol=3)
    ax2.set_xlim(-1, len(df))

    # ── ATR Z-Score Panel ─────────────────────────────────────
    atr_z  = df['atr_z'].values
    z_cols = ['#3fb950' if z > -1 else '#f85149' for z in atr_z]
    ax3.bar(x, atr_z, color=z_cols, alpha=0.65, width=0.6)
    ax3.axhline(-1, color='#f85149', lw=0.8, ls='--', alpha=0.8,
                label='Z=-1 threshold')
    ax3.axhline(0,  color='#8b949e', lw=0.4, alpha=0.4)
    ax3.set_ylabel('ATR Z', color='#8b949e', fontsize=8)
    ax3.legend(loc='upper left', facecolor='#161b22', edgecolor='#30363d',
               labelcolor='#e6edf3', fontsize=7)
    ax3.set_xlim(-1, len(df))

    # ── Cumulative PnL Panel ──────────────────────────────────
    if 'trades_df' in stats and not stats['trades_df'].empty:
        cum   = stats['trades_df']['pnl_total'].cumsum().values
        t_x   = np.arange(len(cum))
        final_color = '#3fb950' if cum[-1] >= 0 else '#f85149'
        ax4.plot(t_x, cum, color=final_color, lw=1.8)
        ax4.fill_between(t_x, cum, 0, alpha=0.15, color=final_color)
        ax4.axhline(0, color='#8b949e', lw=0.6)

        # Mark individual trade results
        win_x  = [i for i, r in enumerate(stats['trades_df']['result']) if r == 'WIN']
        loss_x = [i for i, r in enumerate(stats['trades_df']['result']) if r == 'LOSS']
        ax4.scatter(win_x,  [cum[i] for i in win_x],
                    color='#3fb950', s=40, zorder=5)
        ax4.scatter(loss_x, [cum[i] for i in loss_x],
                    color='#f85149', s=40, zorder=5)

        # Annotate final PnL
        ax4.annotate(f"  Net: ₹{cum[-1]:+,.0f}",
                     xy=(len(cum)-1, cum[-1]),
                     color=final_color, fontsize=9, fontweight='bold')

        ax4.set_ylabel('Cum PnL (₹)', color='#8b949e', fontsize=8)
        ax4.set_xlabel('Trade Number', color='#8b949e', fontsize=8)
    ax4.set_facecolor('#0d1117')
    for spine in ax4.spines.values():
        spine.set_color('#21262d')
    ax4.tick_params(colors='#8b949e')

    import os
    save_path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             'options_strategy_chart.png')
    plt.savefig(save_path, dpi=150, bbox_inches='tight', facecolor='#0d1117')
    plt.close()
    print("📊 Chart saved!")


# ══════════════════════════════════════════════════════════════
#  SECTION 9 — LIVE ALERT (WhatsApp via Twilio)
# ══════════════════════════════════════════════════════════════

class LiveOptionAlert:
    """
    Plug into Angel One live feed.
    Call on_new_candle() every 5 minutes with latest candle.
    """
    def __init__(self, whatsapp_to: str = None,
                       twilio_sid: str = None,
                       twilio_token: str = None):
        self.whatsapp_to   = whatsapp_to
        self.twilio_sid    = twilio_sid
        self.twilio_token  = twilio_token
        self.buffer        = pd.DataFrame()
        self.current_trade: Optional[Trade] = None

    def on_new_candle(self, candle: dict):
        """candle = {timestamp, open, high, low, close, volume}"""
        new_row     = pd.DataFrame([candle]).set_index('timestamp')
        self.buffer = pd.concat([self.buffer, new_row]).tail(120)

        if len(self.buffer) < 40:
            print(f"⏳ Building history... ({len(self.buffer)}/40 candles)")
            return

        df          = add_indicators(self.buffer)
        df, trades  = generate_signals(df, sl_pct=0.10)
        last        = df.iloc[-1]
        sig         = last['signal']

        if sig == 'CALL_BUY':
            self._send_alert(f"""
📞 *CALL BUY — NIFTY*
━━━━━━━━━━━━━━━━━━━━━━
📌 Trigger  : Price crossed {last.get('trigger_ema','EMA')} from below ↑
💰 Spot     : ₹{last['close']:,.2f}
📈 EMA 13   : {last['ema13']:,.2f}
📈 EMA 33   : {last['ema33']:,.2f}
📊 ADX      : {last['adx']:.1f}
🕐 Time     : {last.name}
━━━━━━━━━━━━━━━━━━━━━━
🛑 SL       : 10% below your option premium
⚠️ _Not financial advice_""")

        elif sig == 'PUT_BUY':
            self._send_alert(f"""
📉 *PUT BUY — NIFTY*
━━━━━━━━━━━━━━━━━━━━━━
📌 Trigger  : Price crossed {last.get('trigger_ema','EMA')} from above ↓
💰 Spot     : ₹{last['close']:,.2f}
📈 EMA 13   : {last['ema13']:,.2f}
📈 EMA 33   : {last['ema33']:,.2f}
📊 ADX      : {last['adx']:.1f}
🕐 Time     : {last.name}
━━━━━━━━━━━━━━━━━━━━━━
🛑 SL       : 10% below your option premium
⚠️ _Not financial advice_""")

        elif sig in ('CALL_EXIT', 'PUT_EXIT'):
            self._send_alert(f"""
🟡 *EXIT SIGNAL — NIFTY*
━━━━━━━━━━━━━━━━━━━━━━
📌 Reason   : {last['signal_reason'] if 'signal_reason' in last else sig}
💰 Spot     : ₹{last['close']:,.2f}
🕐 Time     : {last.name}
━━━━━━━━━━━━━━━━━━━━━━
⚠️ _Not financial advice_""")

        elif sig == 'SL_HIT':
            self._send_alert(f"""
🛑 *STOPLOSS HIT — NIFTY*
━━━━━━━━━━━━━━━━━━━━━━
📌 10% SL triggered on option premium
💰 Spot     : ₹{last['close']:,.2f}
🕐 Time     : {last.name}
━━━━━━━━━━━━━━━━━━━━━━
⚠️ _Not financial advice_""")

    def _send_alert(self, msg: str):
        print(msg)
        if self.twilio_sid and self.twilio_token and self.whatsapp_to:
            try:
                from twilio.rest import Client
                client = Client(self.twilio_sid, self.twilio_token)
                client.messages.create(
                    body  = msg.strip(),
                    from_ = 'whatsapp:+14155238886',
                    to    = self.whatsapp_to
                )
                print("📲 WhatsApp sent!")
            except Exception as e:
                print(f"⚠️ WhatsApp error: {e}")


# ══════════════════════════════════════════════════════════════
#  SECTION 10 — DEMO RUNNER
# ══════════════════════════════════════════════════════════════

def make_demo_data(n: int = 600, seed: int = 42) -> pd.DataFrame:
    np.random.seed(seed)
    price  = 25500.0
    rows   = []
    for i in range(n):
        # 3 phases: bullish trend → choppy → bearish trend
        if i < 200:
            drift = 0.10
        elif i < 350:
            drift = 0.0
        else:
            drift = -0.08

        ret   = np.random.normal(drift, 0.5) / 100
        price = price * (1 + ret)
        o     = price
        c     = price * (1 + np.random.normal(0, 0.18) / 100)
        h     = max(o, c) * (1 + abs(np.random.normal(0, 0.12)) / 100)
        l     = min(o, c) * (1 - abs(np.random.normal(0, 0.12)) / 100)
        rows.append({'open': o, 'high': h, 'low': l, 'close': c})

    idx = pd.date_range('2024-01-02 09:15', periods=n, freq='5min')
    return pd.DataFrame(rows, index=idx)


def main():
    print("\n" + "═"*55)
    print("  🚀  NIFTY OPTIONS — EMA 13/33 CROSSOVER STRATEGY")
    print("  📞 CALL on bullish cross | 📉 PUT on bearish cross")
    print("  🛑 10% Stoploss | One trade at a time")
    print("═"*55)

    # ── Load 5-min Nifty Data ──────────────────────────────────
    import os
    csv_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), '5min.csv')
    df = pd.read_csv(csv_path, index_col='date', parse_dates=True)
    df.columns = [c.lower() for c in df.columns]
    print(f"\n📂 Data loaded: {len(df)} candles")
    print(f"   From : {df.index[0]}")
    print(f"   To   : {df.index[-1]}")

    # ── Run Strategy ───────────────────────────────────────────
    df = add_indicators(df)
    df, trades = generate_signals(df, sl_pct=0.10)

    # ── Backtest ───────────────────────────────────────────────
    stats = run_backtest(trades, initial_capital=100000, lot_size=50)
    print_stats(stats)

    # ── Chart ──────────────────────────────────────────────────
    plot_chart(df, trades, stats)

    # ── Summary ───────────────────────────────────────────────
    filtered_count = df['filtered'].sum()
    print(f"\n  🚫 Choppy market filter blocked : {filtered_count} signals")
    print(f"\n✅ Done! Chart saved.")
    print("─"*55)


if __name__ == "__main__":
    main()
