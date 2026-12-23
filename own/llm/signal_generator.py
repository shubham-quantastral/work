"""
Signal Generator - CALL/PUT signals with full details
Brain se prediction le ke actionable signals banata hai
"""

from datetime import datetime
from config import *


class SignalGenerator:
    """
    Trading signals generate karta hai:
    - CALL / PUT / NO_TRADE
    - Confidence level
    - Entry price, Stop Loss, Target
    - Reasoning (konse indicators ne signal diya)
    """

    def __init__(self):
        self.signals_history = []
        self.active_signal = None
        self.trade_count = 0
        self.winning_trades = 0
        self.losing_trades = 0

    def generate_signal(self, brain_prediction, brain_confidence, brain_probas,
                        features, current_price, current_time=None):
        """
        Full trading signal generate karo

        Args:
            brain_prediction: 1=CALL, -1=PUT, 0=NO_TRADE
            brain_confidence: 0.0 to 1.0
            brain_probas: class probabilities
            features: latest features DataFrame row
            current_price: abhi ka price
            current_time: timestamp

        Returns: signal dict
        """
        if current_time is None:
            current_time = datetime.now()

        signal = {
            "timestamp": current_time,
            "signal": "NO_TRADE",
            "direction": 0,
            "confidence": brain_confidence,
            "entry_price": current_price,
            "stop_loss": None,
            "target": None,
            "risk_reward": None,
            "probabilities": brain_probas,
            "reasons": [],
            "strength": 0  # 0-5 score
        }

        if brain_prediction == 0:
            signal["reasons"].append("Model uncertain - no clear direction")
            return signal

        # ─── Confluence check (multiple indicators agree?) ───
        strength = 0
        reasons = []

        feat = features.iloc[0] if hasattr(features, 'iloc') else features

        # Z-Score check
        zscore = feat.get("zscore", 0)
        if brain_prediction == 1 and zscore < -1.5:
            strength += 1
            reasons.append(f"Z-Score oversold ({zscore:.2f})")
        elif brain_prediction == -1 and zscore > 1.5:
            strength += 1
            reasons.append(f"Z-Score overbought ({zscore:.2f})")

        # RSI check
        rsi = feat.get("rsi", 50)
        if brain_prediction == 1 and rsi < 35:
            strength += 1
            reasons.append(f"RSI oversold ({rsi:.1f})")
        elif brain_prediction == -1 and rsi > 65:
            strength += 1
            reasons.append(f"RSI overbought ({rsi:.1f})")

        # Bollinger check
        bb_pct = feat.get("bb_pct", 0.5)
        if brain_prediction == 1 and bb_pct < 0.15:
            strength += 1
            reasons.append(f"Price near lower Bollinger ({bb_pct:.2f})")
        elif brain_prediction == -1 and bb_pct > 0.85:
            strength += 1
            reasons.append(f"Price near upper Bollinger ({bb_pct:.2f})")

        # MACD check
        macd_hist = feat.get("macd_hist", 0)
        if brain_prediction == 1 and macd_hist > 0:
            strength += 1
            reasons.append(f"MACD bullish (hist={macd_hist:.4f})")
        elif brain_prediction == -1 and macd_hist < 0:
            strength += 1
            reasons.append(f"MACD bearish (hist={macd_hist:.4f})")

        # Volume spike
        vol_ratio = feat.get("vol_ratio", 1.0)
        if vol_ratio > 1.5:
            strength += 1
            reasons.append(f"Volume spike ({vol_ratio:.1f}x avg)")

        # ML confidence bonus
        if brain_confidence >= 0.7:
            reasons.append(f"High ML confidence ({brain_confidence:.0%})")

        signal["strength"] = strength
        signal["reasons"] = reasons if reasons else ["ML model prediction"]

        # ─── Generate signal only if strength >= 2 or high confidence ───
        if strength >= 2 or brain_confidence >= 0.7:
            if brain_prediction == 1:
                signal["signal"] = "CALL"
                signal["direction"] = 1
                signal["stop_loss"] = round(current_price * (1 - STOP_LOSS_PCT / 100), 2)
                signal["target"] = round(current_price * (1 + TARGET_PCT / 100), 2)
            elif brain_prediction == -1:
                signal["signal"] = "PUT"
                signal["direction"] = -1
                signal["stop_loss"] = round(current_price * (1 + STOP_LOSS_PCT / 100), 2)
                signal["target"] = round(current_price * (1 - TARGET_PCT / 100), 2)

            signal["risk_reward"] = f"1:{TARGET_PCT/STOP_LOSS_PCT:.1f}"
            self.trade_count += 1
        else:
            signal["signal"] = "NO_TRADE"
            signal["reasons"].append(f"Weak confluence (strength={strength}/5)")

        # Save to history
        self.signals_history.append(signal)
        self.active_signal = signal if signal["signal"] != "NO_TRADE" else None

        return signal

    def check_exit(self, current_price):
        """
        Active trade ka exit check karo - SL/Target hit hua?
        Returns: "TARGET_HIT", "SL_HIT", or None
        """
        if self.active_signal is None:
            return None

        sig = self.active_signal

        if sig["direction"] == 1:  # CALL
            if current_price >= sig["target"]:
                self.winning_trades += 1
                self.active_signal = None
                return "TARGET_HIT"
            elif current_price <= sig["stop_loss"]:
                self.losing_trades += 1
                self.active_signal = None
                return "SL_HIT"

        elif sig["direction"] == -1:  # PUT
            if current_price <= sig["target"]:
                self.winning_trades += 1
                self.active_signal = None
                return "TARGET_HIT"
            elif current_price >= sig["stop_loss"]:
                self.losing_trades += 1
                self.active_signal = None
                return "SL_HIT"

        return None

    def get_stats(self):
        """Trading stats do"""
        total = self.winning_trades + self.losing_trades
        win_rate = self.winning_trades / total * 100 if total > 0 else 0
        return {
            "total_signals": len(self.signals_history),
            "total_trades": total,
            "winning": self.winning_trades,
            "losing": self.losing_trades,
            "win_rate": f"{win_rate:.1f}%",
            "active_signal": self.active_signal
        }

    @staticmethod
    def format_signal(signal):
        """Signal ko readable format mein print karo"""
        if signal["signal"] == "NO_TRADE":
            return (
                f"\n+-------------------------------------+\n"
                f"|  [WAIT] NO TRADE                     |\n"
                f"|  Confidence: {signal['confidence']:.0%}                    |\n"
                f"|  Reason: {'; '.join(signal['reasons'][:2]):<27}|\n"
                f"+-------------------------------------+"
            )

        icon = ">>> CALL (BUY)" if signal["signal"] == "CALL" else ">>> PUT (SELL)"
        return (
            f"\n+=====================================+\n"
            f"|  {icon:<35}|\n"
            f"+=====================================+\n"
            f"|  Entry:      {signal['entry_price']:<23}|\n"
            f"|  Target:     {signal['target']:<23}|\n"
            f"|  Stop Loss:  {signal['stop_loss']:<23}|\n"
            f"|  R:R:        {signal['risk_reward']:<23}|\n"
            f"|  Confidence: {signal['confidence']:.0%}{'':<20}|\n"
            f"|  Strength:   {signal['strength']}/5{'':<20}|\n"
            f"+-------------------------------------+\n"
            f"|  Reasons:                           |\n"
            + "\n".join(f"|  - {r:<33}|" for r in signal["reasons"])
            + f"\n+=====================================+"
        )
