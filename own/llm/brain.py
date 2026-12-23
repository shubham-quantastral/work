"""
ML Brain - Ye model khud seekhta hai OHLC patterns se
XGBoost + LightGBM ensemble use karta hai
Apne aap retrain hota hai naye data pe
"""

import os
import pickle
import numpy as np
import pandas as pd
from datetime import datetime
from sklearn.model_selection import TimeSeriesSplit
from sklearn.preprocessing import StandardScaler
from sklearn.metrics import accuracy_score
from sklearn.ensemble import HistGradientBoostingClassifier
from lightgbm import LGBMClassifier
from config import *


class TradingBrain:
    """
    Self-learning trading brain
    - 3 classes predict karta hai: CALL (1), PUT (-1), NO_TRADE (0)
    - Ensemble of XGBoost + LightGBM
    - Khud ko retrain karta hai
    """

    def __init__(self):
        self.hgb_model = None
        self.lgbm_model = None
        self.scaler = StandardScaler()
        self.is_trained = False
        self.train_count = 0
        self.last_accuracy = 0.0
        self.feature_importance = {}
        self.training_history = []

        # Try loading saved model
        self._load_model()

    def create_labels(self, df, forward_bars=5):
        """
        Future price movement se labels banao:
        - CALL (1):  agar price TARGET_PCT tak upar gaya
        - PUT (-1):  agar price TARGET_PCT tak neeche gaya
        - NO_TRADE (0): dono nahi hua
        """
        labels = pd.Series(0, index=df.index, name="label")

        close = df["close"] if "close" in df.columns else None
        if close is None:
            return labels

        for i in range(len(df) - forward_bars):
            current_price = close.iloc[i]
            future_prices = close.iloc[i + 1: i + 1 + forward_bars]

            max_up = (future_prices.max() - current_price) / current_price * 100
            max_down = (current_price - future_prices.min()) / current_price * 100

            if max_up >= TARGET_PCT and max_up > max_down:
                labels.iloc[i] = 1   # CALL
            elif max_down >= TARGET_PCT and max_down > max_up:
                labels.iloc[i] = -1  # PUT
            else:
                labels.iloc[i] = 0   # NO TRADE

        return labels

    def train(self, features_df, ohlc_df):
        """
        Model ko train karo features + labels se
        Returns: accuracy score
        """
        # Labels banao
        labels = self.create_labels(ohlc_df)

        # Align features and labels
        common_idx = features_df.index.intersection(labels.index)
        X = features_df.loc[common_idx]
        y = labels.loc[common_idx]

        # Last few bars hatao (future unknown)
        X = X.iloc[:-5]
        y = y.iloc[:-5]

        # NaN hatao
        valid = X.dropna().index
        X = X.loc[valid]
        y = y.loc[valid]

        if len(X) < MIN_TRAINING_SAMPLES:
            print(f"[BRAIN] Not enough data: {len(X)}/{MIN_TRAINING_SAMPLES}")
            return 0.0

        # Scale features
        X_scaled = pd.DataFrame(
            self.scaler.fit_transform(X),
            columns=X.columns,
            index=X.index
        )

        # Time-series split (future leak nahi hoga)
        tscv = TimeSeriesSplit(n_splits=3)
        scores = []

        for train_idx, val_idx in tscv.split(X_scaled):
            X_train = X_scaled.iloc[train_idx]
            y_train = y.iloc[train_idx]
            X_val = X_scaled.iloc[val_idx]
            y_val = y.iloc[val_idx]

            # HistGradientBoosting (sklearn - handles any labels)
            self.hgb_model = HistGradientBoostingClassifier(
                max_iter=200,
                max_depth=5,
                learning_rate=0.05,
                random_state=42
            )
            self.hgb_model.fit(X_train, y_train)

            # LightGBM
            self.lgbm_model = LGBMClassifier(
                n_estimators=200,
                max_depth=5,
                learning_rate=0.05,
                subsample=0.8,
                colsample_bytree=0.8,
                verbose=-1,
                random_state=42
            )
            self.lgbm_model.fit(X_train, y_train)

            # Ensemble prediction
            hgb_pred = self.hgb_model.predict(X_val)
            lgbm_pred = self.lgbm_model.predict(X_val)
            ensemble_pred = self._ensemble_vote(hgb_pred, lgbm_pred)

            acc = accuracy_score(y_val, ensemble_pred)
            scores.append(acc)

        # Final train on full data
        self.hgb_model.fit(X_scaled, y)
        self.lgbm_model.fit(X_scaled, y)

        self.is_trained = True
        self.train_count += 1
        self.last_accuracy = np.mean(scores)

        # Feature importance
        self._compute_feature_importance(X.columns)

        # Save model
        self._save_model()

        # Log
        self.training_history.append({
            "timestamp": datetime.now().isoformat(),
            "samples": len(X),
            "accuracy": self.last_accuracy,
            "train_number": self.train_count,
            "label_dist": {
                "CALL": int((y == 1).sum()),
                "PUT": int((y == -1).sum()),
                "NO_TRADE": int((y == 0).sum())
            }
        })

        print(f"\n{'='*50}")
        print(f"[BRAIN] Training #{self.train_count} Complete!")
        print(f"  Samples:  {len(X)}")
        print(f"  Accuracy: {self.last_accuracy:.2%}")
        print(f"  Labels:   CALL={int((y==1).sum())} | PUT={int((y==-1).sum())} | NO_TRADE={int((y==0).sum())}")
        print(f"  Top 5 Features: {list(self.feature_importance.items())[:5]}")
        print(f"{'='*50}\n")

        return self.last_accuracy

    def predict(self, features_row):
        """
        Ek bar ke features se prediction do
        Returns: (signal, confidence, probabilities)
            signal: 1=CALL, -1=PUT, 0=NO_TRADE
            confidence: 0.0 to 1.0
            probabilities: dict with class probabilities
        """
        if not self.is_trained:
            return 0, 0.0, {}

        # Scale
        X = pd.DataFrame(
            self.scaler.transform(features_row),
            columns=features_row.columns
        )

        # HGB probabilities (classes are {-1, 0, 1})
        hgb_proba = self.hgb_model.predict_proba(X)[0]
        hgb_classes = list(self.hgb_model.classes_)

        # LightGBM probabilities
        lgbm_proba = self.lgbm_model.predict_proba(X)[0]
        lgbm_classes = list(self.lgbm_model.classes_)

        # Ensemble probabilities (average)
        proba_dict = {}
        for cls in [-1, 0, 1]:
            hgb_p = hgb_proba[hgb_classes.index(cls)] if cls in hgb_classes else 0
            lgbm_p = lgbm_proba[lgbm_classes.index(cls)] if cls in lgbm_classes else 0
            proba_dict[cls] = (hgb_p + lgbm_p) / 2

        # Decision
        best_class = max(proba_dict, key=proba_dict.get)
        confidence = proba_dict[best_class]

        # Threshold check
        if confidence < PREDICTION_THRESHOLD:
            return 0, confidence, proba_dict

        return best_class, confidence, proba_dict

    @staticmethod
    def _ensemble_vote(hgb_pred, lgbm_pred):
        """Dono models ki voting se final prediction"""
        result = []
        for h, l in zip(hgb_pred, lgbm_pred):
            if h == l:
                result.append(h)
            else:
                result.append(0)  # Disagreement = no trade
        return np.array(result)

    def _compute_feature_importance(self, feature_names):
        """Feature importance nikalo"""
        # HGB uses permutation-based importance, but we can use LightGBM's directly
        lgbm_imp = dict(zip(feature_names, self.lgbm_model.feature_importances_))

        combined = {}
        for f in feature_names:
            combined[f] = lgbm_imp.get(f, 0)

        self.feature_importance = dict(
            sorted(combined.items(), key=lambda x: x[1], reverse=True)
        )

    def _save_model(self):
        """Model disk pe save karo"""
        os.makedirs(MODEL_SAVE_PATH, exist_ok=True)
        state = {
            "hgb": self.hgb_model,
            "lgbm": self.lgbm_model,
            "scaler": self.scaler,
            "train_count": self.train_count,
            "accuracy": self.last_accuracy,
            "feature_importance": self.feature_importance,
            "history": self.training_history
        }
        with open(os.path.join(MODEL_SAVE_PATH, "brain_state.pkl"), "wb") as f:
            pickle.dump(state, f)
        print(f"[BRAIN] Model saved (train #{self.train_count})")

    def _load_model(self):
        """Saved model load karo"""
        path = os.path.join(MODEL_SAVE_PATH, "brain_state.pkl")
        if os.path.exists(path):
            try:
                with open(path, "rb") as f:
                    state = pickle.load(f)
                self.hgb_model = state["hgb"]
                self.lgbm_model = state["lgbm"]
                self.scaler = state["scaler"]
                self.train_count = state["train_count"]
                self.last_accuracy = state["accuracy"]
                self.feature_importance = state["feature_importance"]
                self.training_history = state.get("history", [])
                self.is_trained = True
                print(f"[BRAIN] Loaded saved model (train #{self.train_count}, acc={self.last_accuracy:.2%})")
            except Exception as e:
                print(f"[BRAIN] Could not load saved model: {e}")

    def get_status(self):
        """Brain ka status do"""
        return {
            "trained": self.is_trained,
            "train_count": self.train_count,
            "accuracy": f"{self.last_accuracy:.2%}",
            "top_features": list(self.feature_importance.items())[:10]
        }
