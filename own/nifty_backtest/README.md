# NIFTY 50 Combo Score Backtest System

## Indicators Used (6 total — Fourier/Wavelet excluded)
1. **Smoothed Acceleration** — d²P/dt² smoothed with EMA-8
2. **Cumulative Momentum** — Running sum of smoothed acceleration
3. **EMA Spread ROC** — Rate of change of EMA13-EMA33 spread
4. **Polynomial Regression** — Rolling 20-candle quadratic fit (a, R²)
5. **Efficiency Ratio** — Displacement ÷ Arc length (trending vs choppy)
6. **ROC + Momentum Integral** — 3-bar rate of change + running sum

## Combo Score Logic
Each indicator votes +1 (bullish) or -1 (bearish):
- Score >= 4 → **BUY signal**
- Score <= -3 → **SELL signal**
- Between → **WAIT**

## Setup

```bash
# 1. Install dependencies
pip install -r requirements.txt

# 2. Edit .env with your Angel One credentials
cp .env.example .env
# Fill in: ANGEL_API_KEY, ANGEL_CLIENT_ID, ANGEL_PASSWORD, ANGEL_TOTP_SECRET

# 3. Fetch 2 years data (run once, saves to CSV)
python data_fetcher.py

# 4. Run backtest
python main.py
```

## Output: backtest_results.xlsx

### Sheet 1: Summary
- Total trades, win rate, P&L, profit factor, max drawdown
- Config parameters used

### Sheet 2: All Trades
- Every trade with entry/exit time, price, score, all indicator values
- P&L highlighted green (win) / red (loss)

### Sheet 3: Monthly
- Month-by-month breakdown: trades, win rate, P&L

### Sheet 4: Score Analysis
- Performance breakdown by entry score (which scores work best?)

### Sheet 5: Candle Data
- Every candle with all indicator values (for debugging/analysis)

## Tuning Parameters (config.py)

Adjust these in `config.py` and re-run `python main.py`:
- `BUY_SCORE_THRESHOLD` — try 3, 4, or 5
- `SELL_SCORE_THRESHOLD` — try -2, -3, or -4
- `STOP_LOSS_POINTS` — try 30, 50, 75, 100
- `TARGET_POINTS` — try 0 (ride till exit signal), 50, 100, 150
- `ACC_EMA_PERIOD` — try 5, 8, 13
- `POLY_WINDOW` — try 15, 20, 25
- `EFF_WINDOW` — try 15, 20, 25

## File Structure
```
nifty_backtest/
├── .env                  # Angel One credentials (DO NOT COMMIT)
├── config.py             # All tunable parameters
├── data_fetcher.py       # Download data from Angel One
├── indicators.py         # All 6 indicator calculations
├── backtester.py         # Trade simulation engine
├── report.py             # Excel report generator
├── main.py               # Entry point — run this
├── requirements.txt      # pip dependencies
└── README.md             # This file
```
