"""
Data Engine - OHLC data handling + Feature Engineering
Har bar naya data aaye, ye sab indicators calculate karega
"""

import numpy as np
import pandas as pd
from config import *


class DataEngine:
    """OHLC data manage + technical indicators generate karta hai"""

    def __init__(self):
        self.df = pd.DataFrame(columns=["timestamp", "open", "high", "low", "close", "volume"])
        self.df = self.df.set_index("timestamp")

    def add_bar(self, timestamp, open_, high, low, close, volume):
        """Ek naya OHLC bar add karo"""
        self.df.loc[timestamp] = [open_, high, low, close, volume]
        # Memory limit - purane data hata do
        if len(self.df) > LOOKBACK_BARS:
            self.df = self.df.iloc[-LOOKBACK_BARS:]

    def load_csv(self, filepath):
        """CSV se bulk data load karo"""
        df = pd.read_csv(filepath, parse_dates=["timestamp"])
        df = df.set_index("timestamp")
        self.df = df.tail(LOOKBACK_BARS)

    def load_dataframe(self, df):
        """Direct DataFrame se load karo"""
        self.df = df.tail(LOOKBACK_BARS).copy()

    # ═══════════════════════════════════════════════════
    #  FEATURE ENGINEERING - Sab math yaha hota hai
    # ═══════════════════════════════════════════════════

    def compute_features(self):
        """Sab indicators ek saath calculate karo - ye model ko feed hoga"""
        df = self.df.copy()
        if len(df) < 50:
            return df

        # ─── Price-based features ───
        df["returns"] = df["close"].pct_change()
        df["log_returns"] = np.log(df["close"] / df["close"].shift(1))
        df["high_low_range"] = (df["high"] - df["low"]) / df["close"]
        df["close_open_range"] = (df["close"] - df["open"]) / df["open"]

        # ─── Z-Score (Mean Reversion Signal) ───
        df["zscore"] = self._zscore(df["close"], ZSCORE_WINDOW)
        df["zscore_returns"] = self._zscore(df["returns"], ZSCORE_WINDOW)
        df["zscore_volume"] = self._zscore(df["volume"], ZSCORE_WINDOW)

        # ─── RSI ───
        df["rsi"] = self._rsi(df["close"], RSI_PERIOD)
        df["rsi_zscore"] = self._zscore(df["rsi"], ZSCORE_WINDOW)

        # ─── MACD ───
        df["macd"], df["macd_signal"], df["macd_hist"] = self._macd(df["close"])

        # ─── Bollinger Bands ───
        df["bb_upper"], df["bb_middle"], df["bb_lower"], df["bb_pct"] = self._bollinger(df["close"])

        # ─── ATR (Volatility) ───
        df["atr"] = self._atr(df, ATR_PERIOD)
        df["atr_pct"] = df["atr"] / df["close"]

        # ─── EMAs ───
        for period in EMA_PERIODS:
            df[f"ema_{period}"] = df["close"].ewm(span=period, adjust=False).mean()
            df[f"ema_{period}_dist"] = (df["close"] - df[f"ema_{period}"]) / df["close"]

        # ─── Volume features ───
        df["vol_ma"] = df["volume"].rolling(VOLUME_MA_PERIOD).mean()
        df["vol_ratio"] = df["volume"] / df["vol_ma"]

        # ─── Momentum ───
        for lag in [3, 5, 10, 20]:
            df[f"momentum_{lag}"] = df["close"].pct_change(lag)

        # ─── Candle patterns (simple) ───
        df["body_size"] = abs(df["close"] - df["open"]) / df["close"]
        df["upper_wick"] = (df["high"] - df[["open", "close"]].max(axis=1)) / df["close"]
        df["lower_wick"] = (df[["open", "close"]].min(axis=1) - df["low"]) / df["close"]
        df["is_bullish"] = (df["close"] > df["open"]).astype(int)

        # ─── Rolling stats ───
        for w in [5, 10, 20]:
            df[f"rolling_std_{w}"] = df["returns"].rolling(w).std()
            df[f"rolling_mean_{w}"] = df["returns"].rolling(w).mean()
            df[f"rolling_skew_{w}"] = df["returns"].rolling(w).skew()

        # ─── Support/Resistance proximity ───
        df["high_20"] = df["high"].rolling(20).max()
        df["low_20"] = df["low"].rolling(20).min()
        df["sr_position"] = (df["close"] - df["low_20"]) / (df["high_20"] - df["low_20"] + 1e-10)

        return df

    def get_feature_matrix(self):
        """ML model ke liye clean feature matrix return karo"""
        df = self.compute_features()
        # Drop raw OHLCV - sirf computed features rakho
        drop_cols = ["open", "high", "low", "close", "volume",
                     "bb_upper", "bb_middle", "bb_lower",
                     "vol_ma", "high_20", "low_20", "atr"]
        for p in EMA_PERIODS:
            drop_cols.append(f"ema_{p}")

        feature_cols = [c for c in df.columns if c not in drop_cols]
        features = df[feature_cols].dropna()
        return features

    def get_latest_features(self):
        """Sirf last bar ki features do - prediction ke liye"""
        features = self.get_feature_matrix()
        if len(features) == 0:
            return None
        return features.iloc[[-1]]

    # ═══════════════════════════════════════════════════
    #  INDICATOR CALCULATIONS
    # ═══════════════════════════════════════════════════

    @staticmethod
    def _zscore(series, window):
        """Z-Score = (value - mean) / std"""
        rolling_mean = series.rolling(window).mean()
        rolling_std = series.rolling(window).std()
        return (series - rolling_mean) / (rolling_std + 1e-10)

    @staticmethod
    def _rsi(series, period):
        """RSI - Relative Strength Index"""
        delta = series.diff()
        gain = delta.where(delta > 0, 0).rolling(period).mean()
        loss = (-delta.where(delta < 0, 0)).rolling(period).mean()
        rs = gain / (loss + 1e-10)
        return 100 - (100 / (1 + rs))

    @staticmethod
    def _macd(series):
        """MACD - Moving Average Convergence Divergence"""
        ema_fast = series.ewm(span=MACD_FAST, adjust=False).mean()
        ema_slow = series.ewm(span=MACD_SLOW, adjust=False).mean()
        macd = ema_fast - ema_slow
        signal = macd.ewm(span=MACD_SIGNAL, adjust=False).mean()
        hist = macd - signal
        return macd, signal, hist

    @staticmethod
    def _bollinger(series):
        """Bollinger Bands"""
        middle = series.rolling(BOLLINGER_WINDOW).mean()
        std = series.rolling(BOLLINGER_WINDOW).std()
        upper = middle + (BOLLINGER_STD * std)
        lower = middle - (BOLLINGER_STD * std)
        pct = (series - lower) / (upper - lower + 1e-10)
        return upper, middle, lower, pct

    @staticmethod
    def _atr(df, period):
        """ATR - Average True Range"""
        high_low = df["high"] - df["low"]
        high_close = abs(df["high"] - df["close"].shift(1))
        low_close = abs(df["low"] - df["close"].shift(1))
        true_range = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
        return true_range.rolling(period).mean()
