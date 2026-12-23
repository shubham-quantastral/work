"""
+======================================================+
|       AI TRADING MODEL - Self Learning Engine        |
|  30s/1min OHLC -> Features -> ML Brain -> CALL/PUT   |
+======================================================+

Ye main runner hai - sab cheezein yahan se control hoti hain.

3 Modes:
  1. SIMULATE - Fake data generate karke test karo
  2. BACKTEST - CSV data pe past performance dekho
  3. LIVE     - Real-time data feed se signals lo

Run: python main.py
"""

import os
import sys
import time
import numpy as np
import pandas as pd
from datetime import datetime, timedelta

from config import *
from data_engine import DataEngine
from brain import TradingBrain
from signal_generator import SignalGenerator
from trainer import SelfTrainer


def generate_fake_ohlc(n_bars=1000, start_price=22000):
    """
    Testing ke liye realistic OHLC data generate karo
    Random walk + mean reversion + trends
    """
    np.random.seed(42)
    timestamps = pd.date_range(end=datetime.now(), periods=n_bars, freq="1min")
    prices = [start_price]

    # Realistic market simulation with trends, breakouts, and mean reversion
    trend = 0
    volatility = 15  # Base volatility in points
    for i in range(1, n_bars):
        # Random trend shifts (momentum periods)
        if np.random.random() < 0.03:
            trend = np.random.normal(0, 8)  # Strong trend shifts
        # Occasional breakouts/crashes
        if np.random.random() < 0.005:
            trend = np.random.choice([-1, 1]) * np.random.uniform(20, 50)
        # Volatility clustering
        if np.random.random() < 0.05:
            volatility = np.random.uniform(8, 40)

        noise = np.random.normal(0, volatility)
        mean_rev = -0.002 * (prices[-1] - start_price)  # Weak mean reversion
        change = trend + noise + mean_rev
        # Trend decay
        trend *= 0.95
        prices.append(prices[-1] + change)

    prices = np.array(prices)
    # Realistic OHLC with proper wicks
    opens = prices + np.random.uniform(-10, 10, n_bars)
    highs = np.maximum(prices, opens) + np.abs(np.random.normal(15, 10, n_bars))
    lows = np.minimum(prices, opens) - np.abs(np.random.normal(15, 10, n_bars))
    # Volume with spikes on big moves
    base_vol = np.random.randint(5000, 30000, n_bars)
    price_changes = np.abs(np.diff(prices, prepend=prices[0]))
    vol_multiplier = 1 + (price_changes / (np.median(price_changes) + 1e-10))
    volumes = (base_vol * vol_multiplier).astype(int)

    df = pd.DataFrame({
        "timestamp": timestamps,
        "open": opens,
        "high": highs,
        "low": lows,
        "close": prices,
        "volume": volumes
    })
    df = df.set_index("timestamp")
    return df


def print_banner():
    """Sexy banner print karo"""
    print("""
+==============================================================+
|                                                              |
|         A I   T R A D E R  - Self Learning Engine            |
|                                                              |
|         Self-Learning Trading Model v1.0                     |
|         OHLC -> Features -> ML Brain -> CALL/PUT             |
|                                                              |
+==============================================================+
    """)


def print_dashboard(brain, signal_gen, trainer, bar_count, current_price):
    """Live dashboard print karo"""
    brain_status = brain.get_status()
    trade_stats = signal_gen.get_stats()
    train_status = trainer.get_status()

    print(f"\r| Bar: {bar_count:>5} | Price: {current_price:>10.2f} | "
          f"Acc: {brain_status['accuracy']:>6} | "
          f"Trades: W{trade_stats['winning']}/L{trade_stats['losing']} "
          f"({trade_stats['win_rate']}) | "
          f"Retrain in: {train_status['next_retrain_in']:>3} bars |",
          end="", flush=True)


def run_simulation():
    """
    SIMULATION MODE - Fake data se model test karo
    Ye dekhne ke liye ki sab kuch kaam kar raha hai
    """
    print("\n[MODE] SIMULATION - Generating fake OHLC data...\n")

    # Generate data
    fake_data = generate_fake_ohlc(1000)
    print(f"Generated {len(fake_data)} bars of fake 1-min OHLC data")
    print(f"Price range: {fake_data['close'].min():.2f} - {fake_data['close'].max():.2f}\n")

    # Initialize components
    engine = DataEngine()
    brain = TradingBrain()
    signal_gen = SignalGenerator()
    trainer = SelfTrainer(engine, brain)

    # Phase 1: Load initial data for first training
    print("=" * 60)
    print("PHASE 1: Loading initial data & first training...")
    print("=" * 60)

    init_bars = min(300, len(fake_data))
    for i in range(init_bars):
        row = fake_data.iloc[i]
        engine.add_bar(
            fake_data.index[i],
            row["open"], row["high"], row["low"], row["close"], row["volume"]
        )
    trainer.force_retrain()

    # Phase 2: Live simulation
    print("\n" + "=" * 60)
    print("PHASE 2: Live signal generation...")
    print("=" * 60 + "\n")

    for i in range(init_bars, len(fake_data)):
        row = fake_data.iloc[i]
        ts = fake_data.index[i]

        # Add new bar
        engine.add_bar(ts, row["open"], row["high"], row["low"], row["close"], row["volume"])

        # Check exit on active trade
        exit_status = signal_gen.check_exit(row["close"])
        if exit_status:
            icon = "[WIN] TARGET HIT!" if exit_status == "TARGET_HIT" else "[LOSS] STOP LOSS HIT!"
            print(f"\n\n  >>> {icon} at {row['close']:.2f} <<<\n")

        # Auto retrain check
        trainer.on_new_bar()

        # Get prediction
        features = engine.get_latest_features()
        if features is not None and brain.is_trained:
            signal_val, confidence, probas = brain.predict(features)

            # Generate signal only if no active trade
            if signal_gen.active_signal is None:
                signal = signal_gen.generate_signal(
                    signal_val, confidence, probas,
                    features, row["close"], ts
                )

                if signal["signal"] != "NO_TRADE":
                    print(SignalGenerator.format_signal(signal))

        # Dashboard
        print_dashboard(brain, signal_gen, trainer, i, row["close"])

    # Final results
    print("\n\n")
    print("=" * 60)
    print("SIMULATION COMPLETE - RESULTS")
    print("=" * 60)

    stats = signal_gen.get_stats()
    brain_s = brain.get_status()
    print(f"""
  Total Bars Processed:  {len(fake_data)}
  Model Accuracy:        {brain_s['accuracy']}
  Times Retrained:       {brain_s['train_count']}
  Total Signals:         {stats['total_signals']}
  Trades Taken:          {stats['total_trades']}
  Winning:               {stats['winning']}
  Losing:                {stats['losing']}
  Win Rate:              {stats['win_rate']}
    """)

    print("Top 10 Features Used by Model:")
    for feat, imp in brain_s["top_features"]:
        bar = "#" * int(imp * 200)
        print(f"  {feat:<25} {imp:.4f} {bar}")


def run_backtest(csv_path):
    """
    BACKTEST MODE - Apni CSV file pe model test karo
    CSV format: timestamp, open, high, low, close, volume
    """
    print(f"\n[MODE] BACKTEST - Loading {csv_path}...\n")

    df = pd.read_csv(csv_path, parse_dates=["timestamp"])
    df = df.set_index("timestamp")
    print(f"Loaded {len(df)} bars")

    engine = DataEngine()
    brain = TradingBrain()
    signal_gen = SignalGenerator()
    trainer = SelfTrainer(engine, brain)

    all_signals = []

    for i in range(len(df)):
        row = df.iloc[i]
        ts = df.index[i]

        engine.add_bar(ts, row["open"], row["high"], row["low"], row["close"], row["volume"])

        exit_status = signal_gen.check_exit(row["close"])
        if exit_status:
            all_signals[-1]["exit_price"] = row["close"]
            all_signals[-1]["exit_reason"] = exit_status

        trainer.on_new_bar()

        features = engine.get_latest_features()
        if features is not None and brain.is_trained and signal_gen.active_signal is None:
            signal_val, confidence, probas = brain.predict(features)
            signal = signal_gen.generate_signal(
                signal_val, confidence, probas, features, row["close"], ts
            )

            if signal["signal"] != "NO_TRADE":
                all_signals.append({
                    "timestamp": ts,
                    "signal": signal["signal"],
                    "entry": signal["entry_price"],
                    "target": signal["target"],
                    "sl": signal["stop_loss"],
                    "confidence": signal["confidence"],
                    "strength": signal["strength"],
                    "exit_price": None,
                    "exit_reason": None
                })
                print(f"  [{ts}] {signal['signal']} @ {signal['entry_price']:.2f} "
                      f"(conf={signal['confidence']:.0%}, str={signal['strength']}/5)")

        if i % 100 == 0:
            print_dashboard(brain, signal_gen, trainer, i, row["close"])

    # Results
    print("\n\n" + "=" * 60)
    print("BACKTEST RESULTS")
    print("=" * 60)

    stats = signal_gen.get_stats()
    print(f"""
  Bars:       {len(df)}
  Signals:    {stats['total_signals']}
  Trades:     {stats['total_trades']}
  Wins:       {stats['winning']}
  Losses:     {stats['losing']}
  Win Rate:   {stats['win_rate']}
    """)

    if all_signals:
        sig_df = pd.DataFrame(all_signals)
        sig_df.to_csv("data/backtest_signals.csv", index=False)
        print("  Signals saved to data/backtest_signals.csv")


def run_live_demo():
    """
    LIVE DEMO - Simulate real-time bar-by-bar with delay
    Jaise ki real market chal raha ho
    """
    print("\n[MODE] LIVE DEMO - Simulating real-time trading...\n")
    print("(Generating bar every 1 second to simulate 1-min candles)\n")

    engine = DataEngine()
    brain = TradingBrain()
    signal_gen = SignalGenerator()
    trainer = SelfTrainer(engine, brain)

    # Seed initial data
    seed_data = generate_fake_ohlc(300)
    for i in range(len(seed_data)):
        row = seed_data.iloc[i]
        engine.add_bar(seed_data.index[i], row["open"], row["high"], row["low"], row["close"], row["volume"])
    trainer.force_retrain()

    print("Initial training complete. Starting live signals...\n")

    price = seed_data["close"].iloc[-1]
    bar_count = len(seed_data)

    try:
        while True:
            # Generate next bar (simulated)
            change = np.random.normal(0, 3)
            new_price = price + change
            high = max(price, new_price) + abs(np.random.normal(0, 2))
            low = min(price, new_price) - abs(np.random.normal(0, 2))
            vol = np.random.randint(5000, 30000)
            ts = datetime.now()

            engine.add_bar(ts, price, high, low, new_price, vol)
            bar_count += 1

            # Exit check
            exit_status = signal_gen.check_exit(new_price)
            if exit_status:
                icon = "TARGET HIT!" if exit_status == "TARGET_HIT" else "STOP LOSS!"
                print(f"\n\n  >>> {icon} at {new_price:.2f} <<<\n")

            # Retrain check
            trainer.on_new_bar()

            # Predict
            features = engine.get_latest_features()
            if features is not None and brain.is_trained and signal_gen.active_signal is None:
                sig_val, conf, probas = brain.predict(features)
                signal = signal_gen.generate_signal(
                    sig_val, conf, probas, features, new_price, ts
                )
                if signal["signal"] != "NO_TRADE":
                    print(SignalGenerator.format_signal(signal))

            # Dashboard
            print_dashboard(brain, signal_gen, trainer, bar_count, new_price)

            price = new_price
            time.sleep(1)  # 1 second = 1 simulated bar

    except KeyboardInterrupt:
        print("\n\n[STOPPED] Live demo stopped by user.")
        stats = signal_gen.get_stats()
        print(f"Final stats: {stats}")


def main():
    print_banner()

    print("Choose Mode:")
    print("  1. SIMULATE  - Quick test with generated data")
    print("  2. BACKTEST  - Test on your CSV file")
    print("  3. LIVE DEMO - Real-time simulation (1 bar/sec)")
    print()

    choice = input("Enter choice (1/2/3): ").strip()

    if choice == "1":
        run_simulation()
    elif choice == "2":
        csv_path = input("Enter CSV path: ").strip()
        if os.path.exists(csv_path):
            run_backtest(csv_path)
        else:
            print(f"File not found: {csv_path}")
    elif choice == "3":
        run_live_demo()
    else:
        # Default: run simulation
        print("Invalid choice, running simulation...")
        run_simulation()


if __name__ == "__main__":
    main()
