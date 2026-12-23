# indicators.py — All indicator calculations

import numpy as np
import config


class IndicatorEngine:
    """Calculates indicators per candle: acceleration, efficiency,
    polynomial regression on 21 MA, and angles of 3/16/21 MAs."""

    def __init__(self):
        self.closes = []

        # Acceleration state
        self.prev_velocity = 0.0
        self.smooth_acc = 0.0
        self.cumulative_momentum = 0.0

        # MA spread history for ROC
        self.spread_history = []

        # MA histories for angles
        self.ma_short_history = []
        self.ma_mid_history = []
        self.ma_long_history = []

    def _calc_ma(self, period):
        """Simple Moving Average from closes buffer."""
        if len(self.closes) < period:
            return None
        return np.mean(self.closes[-period:])

    def _calc_angle(self, history, lookback=None):
        """Angle in degrees = arctan(slope)."""
        if lookback is None:
            lookback = config.ANGLE_LOOKBACK
        if len(history) < lookback + 1:
            return 0.0
        slope = (history[-1] - history[-(lookback + 1)]) / lookback
        return np.degrees(np.arctan(slope))

    def update(self, close):
        """Call on every candle close. Returns dict of all indicators."""
        self.closes.append(close)
        n = len(self.closes)

        result = {
            "close": close,
            "acceleration": 0.0,
            "smooth_acc": 0.0,
            "ma_3": 0.0,
            "ma_16": 0.0,
            "ma_21": 0.0,
            "angle_ma_3": 0.0,
            "angle_ma_16": 0.0,
            "angle_ma_21": 0.0,
            "poly21_a": 0.0,
            "poly21_r2": 0.0,
            "poly21_shape": "none",
            "poly21_vertex_height": 0.0,
            "poly21_base_width": 0.0,
            "poly16_a": 0.0,
            "poly16_r2": 0.0,
            "poly16_shape": "none",
            "poly16_vertex_height": 0.0,
            "poly16_base_width": 0.0,
            "ma_spread": 0.0,
            "spread_roc": 0.0,
            "ma_cross": "none",
            "cumulative_momentum": 0.0,
            "efficiency": 0.0,
        }

        if n < config.BUFFER_SIZE:
            return result

        # ── 1. Acceleration ──
        velocity = self.closes[-1] - self.closes[-2]
        acceleration = velocity - self.prev_velocity
        self.prev_velocity = velocity

        k_acc = 2 / (config.ACC_EMA_PERIOD + 1)
        self.smooth_acc = acceleration * k_acc + self.smooth_acc * (1 - k_acc)

        # ── Cumulative Momentum ──
        self.cumulative_momentum += self.smooth_acc

        # ── 2. Moving Averages & Angles ──
        ma_short = self._calc_ma(config.MA_SHORT)
        ma_mid = self._calc_ma(config.MA_MID)
        ma_long = self._calc_ma(config.MA_LONG)

        if ma_short is not None:
            self.ma_short_history.append(ma_short)
        if ma_mid is not None:
            self.ma_mid_history.append(ma_mid)
        if ma_long is not None:
            self.ma_long_history.append(ma_long)

        angle_ma_short = self._calc_angle(self.ma_short_history)
        angle_ma_mid = self._calc_angle(self.ma_mid_history)
        angle_ma_long = self._calc_angle(self.ma_long_history)

        # ── MA Cross & Spread ROC ──
        ma_spread = 0.0
        spread_roc = 0.0
        ma_cross = "none"
        if ma_mid is not None and ma_long is not None:
            ma_spread = ma_mid - ma_long
            self.spread_history.append(ma_spread)
            if len(self.spread_history) > config.SPREAD_ROC_LOOKBACK + 1:
                self.spread_history.pop(0)

            if len(self.spread_history) > config.SPREAD_ROC_LOOKBACK:
                spread_roc = self.spread_history[-1] - self.spread_history[-(config.SPREAD_ROC_LOOKBACK + 1)]

            # Cross detection: MA 16 crosses MA 21
            if len(self.spread_history) >= 2:
                prev_spread = self.spread_history[-2]
                if prev_spread <= 0 and ma_spread > 0:
                    ma_cross = "bullish"
                elif prev_spread >= 0 and ma_spread < 0:
                    ma_cross = "bearish"

        # ── 3a. Polynomial Regression on 21 MA ──
        poly21_a, poly21_r2, poly21_shape = 0.0, 0.0, "none"
        poly21_vertex_height = 0.0
        poly21_base_width = 0.0
        if len(self.ma_long_history) >= config.POLY_WINDOW:
            window = self.ma_long_history[-config.POLY_WINDOW:]
            x = np.arange(config.POLY_WINDOW)
            coeffs = np.polyfit(x, window, config.POLY_DEGREE)
            a, b, c = coeffs
            poly21_a = a

            pred = np.polyval(coeffs, x)
            ss_res = np.sum((np.array(window) - pred) ** 2)
            ss_tot = np.sum((np.array(window) - np.mean(window)) ** 2)
            poly21_r2 = 1 - ss_res / ss_tot if ss_tot > 0 else 0

            if poly21_a > config.POLY_A_THRESHOLD and poly21_r2 > config.POLY_R2_THRESHOLD:
                poly21_shape = "bowl"
            elif poly21_a < -config.POLY_A_THRESHOLD and poly21_r2 > config.POLY_R2_THRESHOLD:
                poly21_shape = "dome"
            else:
                poly21_shape = "flat"

            vx = -b / (2 * a) if abs(a) > 1e-10 else (config.POLY_WINDOW - 1) / 2
            vertex_price = np.polyval(coeffs, vx)
            base_left = np.polyval(coeffs, 0)
            base_right = np.polyval(coeffs, config.POLY_WINDOW - 1)
            poly21_vertex_height = vertex_price - (base_left + base_right) / 2
            poly21_base_width = base_right - base_left

        # ── 3b. Polynomial Regression on 16 MA ──
        poly16_a, poly16_r2, poly16_shape = 0.0, 0.0, "none"
        poly16_vertex_height = 0.0
        poly16_base_width = 0.0
        if len(self.ma_mid_history) >= config.POLY_WINDOW:
            window = self.ma_mid_history[-config.POLY_WINDOW:]
            x = np.arange(config.POLY_WINDOW)
            coeffs = np.polyfit(x, window, config.POLY_DEGREE)
            a, b, c = coeffs
            poly16_a = a

            pred = np.polyval(coeffs, x)
            ss_res = np.sum((np.array(window) - pred) ** 2)
            ss_tot = np.sum((np.array(window) - np.mean(window)) ** 2)
            poly16_r2 = 1 - ss_res / ss_tot if ss_tot > 0 else 0

            if poly16_a > config.POLY_A_THRESHOLD and poly16_r2 > config.POLY_R2_THRESHOLD:
                poly16_shape = "bowl"
            elif poly16_a < -config.POLY_A_THRESHOLD and poly16_r2 > config.POLY_R2_THRESHOLD:
                poly16_shape = "dome"
            else:
                poly16_shape = "flat"

            vx = -b / (2 * a) if abs(a) > 1e-10 else (config.POLY_WINDOW - 1) / 2
            vertex_price = np.polyval(coeffs, vx)
            base_left = np.polyval(coeffs, 0)
            base_right = np.polyval(coeffs, config.POLY_WINDOW - 1)
            poly16_vertex_height = vertex_price - (base_left + base_right) / 2
            poly16_base_width = base_right - base_left

        # ── 4. Efficiency Ratio (Arc Length) ──
        efficiency = 0.0
        if n >= config.EFF_WINDOW:
            window = self.closes[-config.EFF_WINDOW:]
            arc = sum(np.sqrt(1 + (window[j] - window[j - 1]) ** 2) for j in range(1, len(window)))
            disp = abs(window[-1] - window[0])
            efficiency = disp / arc if arc > 0 else 0

        result.update({
            "acceleration": float(round(acceleration, 2)),
            "smooth_acc": float(round(self.smooth_acc, 4)),
            "ma_3": float(round(ma_short, 2)) if ma_short else 0.0,
            "ma_16": float(round(ma_mid, 2)) if ma_mid else 0.0,
            "ma_21": float(round(ma_long, 2)) if ma_long else 0.0,
            "angle_ma_3": float(round(angle_ma_short, 4)),
            "angle_ma_16": float(round(angle_ma_mid, 4)),
            "angle_ma_21": float(round(angle_ma_long, 4)),
            "poly21_a": float(round(poly21_a, 4)),
            "poly21_r2": float(round(poly21_r2, 4)),
            "poly21_shape": poly21_shape,
            "poly21_vertex_height": float(round(poly21_vertex_height, 4)),
            "poly21_base_width": float(round(poly21_base_width, 4)),
            "poly16_a": float(round(poly16_a, 4)),
            "poly16_r2": float(round(poly16_r2, 4)),
            "poly16_shape": poly16_shape,
            "poly16_vertex_height": float(round(poly16_vertex_height, 4)),
            "poly16_base_width": float(round(poly16_base_width, 4)),
            "ma_spread": float(round(ma_spread, 4)),
            "spread_roc": float(round(spread_roc, 4)),
            "ma_cross": ma_cross,
            "cumulative_momentum": float(round(self.cumulative_momentum, 4)),
            "efficiency": float(round(efficiency, 4)),
        })
        return result
