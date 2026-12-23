"""
Self-Retraining Engine
Ye apne aap model ko retrain karta rehta hai jaise naya data aata hai
"""

import time
from datetime import datetime
from data_engine import DataEngine
from brain import TradingBrain
from config import *


class SelfTrainer:
    """
    Auto-retraining logic:
    1. Har N bars ke baad retrain
    2. Accuracy monitor karo
    3. Agar accuracy gir rahi hai, zyada aggressively retrain karo
    4. Performance track karo
    """

    def __init__(self, data_engine: DataEngine, brain: TradingBrain):
        self.data_engine = data_engine
        self.brain = brain
        self.bars_since_last_train = 0
        self.retrain_interval = RETRAIN_EVERY_N_BARS
        self.performance_log = []

    def on_new_bar(self):
        """
        Har naye bar pe call karo
        Returns True if retrain hua
        """
        self.bars_since_last_train += 1

        should_retrain = False

        # Regular interval pe retrain
        if self.bars_since_last_train >= self.retrain_interval:
            should_retrain = True

        # First time training
        if not self.brain.is_trained and len(self.data_engine.df) >= MIN_TRAINING_SAMPLES:
            should_retrain = True

        if should_retrain:
            return self.retrain()

        return False

    def retrain(self):
        """Model ko retrain karo"""
        print(f"\n[TRAINER] Retraining initiated... (bars since last: {self.bars_since_last_train})")

        features = self.data_engine.get_feature_matrix()
        ohlc = self.data_engine.df

        if len(features) < MIN_TRAINING_SAMPLES:
            print(f"[TRAINER] Not enough data ({len(features)}/{MIN_TRAINING_SAMPLES})")
            return False

        old_accuracy = self.brain.last_accuracy
        new_accuracy = self.brain.train(features, ohlc)

        self.bars_since_last_train = 0

        # Adaptive retraining interval
        if new_accuracy < old_accuracy and old_accuracy > 0:
            # Accuracy gir rahi hai -> zyada frequently train karo
            self.retrain_interval = max(50, self.retrain_interval - 20)
            print(f"[TRAINER] Accuracy dropped ({old_accuracy:.2%} -> {new_accuracy:.2%}), "
                  f"next retrain in {self.retrain_interval} bars")
        elif new_accuracy > old_accuracy:
            # Accuracy badh rahi hai -> thoda relax karo
            self.retrain_interval = min(200, self.retrain_interval + 10)
            print(f"[TRAINER] Accuracy improved ({old_accuracy:.2%} -> {new_accuracy:.2%}), "
                  f"next retrain in {self.retrain_interval} bars")

        self.performance_log.append({
            "timestamp": datetime.now().isoformat(),
            "accuracy": new_accuracy,
            "samples": len(features),
            "retrain_interval": self.retrain_interval
        })

        return True

    def force_retrain(self):
        """Zabardasti retrain karo (user command)"""
        self.bars_since_last_train = self.retrain_interval
        return self.retrain()

    def get_status(self):
        """Trainer ka status"""
        return {
            "bars_since_train": self.bars_since_last_train,
            "next_retrain_in": self.retrain_interval - self.bars_since_last_train,
            "retrain_interval": self.retrain_interval,
            "total_retrains": self.brain.train_count,
            "current_accuracy": f"{self.brain.last_accuracy:.2%}"
        }
