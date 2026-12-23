# Nested Allocation System - Complete Practical Guide

## Your Universe

```
Level 0: Total Market  --> Nifty Total Market Index + Gold
Level 1: Market Caps   --> Nifty LargeMidCap 250, Nifty MidCap, Nifty SmallCap
Level 2: Sectors       --> BANKBEES, ITBEES, FMCGIETF, PHARMABEES, METAL,
                           AUTOBEES, PSUBANK, HEALTHIETF, FINIETF
Level 3: Stocks        --> Individual stocks from Nifty Total Market
```

---

# HOW THE MONEY FLOWS (Top-Down)

Think of it like a waterfall:

```
Total Capital (100 lakhs)
    |
    ├── How much to Equity? How much to Gold?        (Level 0)
    |       |
    |       ├── How much to Large? Mid? Small?        (Level 1)
    |       |       |
    |       |       ├── How much to Banks? IT? Auto?   (Level 2)
    |       |       |       |
    |       |       |       ├── Which stocks? How much? (Level 3)
```

Each level uses DIFFERENT data to make its decision.

---

# LEVEL 0: EQUITY vs GOLD ALLOCATION

## What OHLC Data You Need

You need DAILY OHLC data for these instruments to compute the eigen/risk signals:

```
For Correlation Matrix (Eigen Layer):
- Nifty Total Market Index (or Nifty 500)
- Nifty LargeMidCap 250
- Nifty MidCap 150
- Nifty SmallCap 250
- Gold (MCX Gold or Gold ETF like GOLDBEES)
- BANKBEES
- ITBEES
- METAL
- FINIETF
```

These ~9 instruments form your "correlation universe" for eigen decomposition.

## What You Calculate

### Step 1: Daily Returns
```
For each of the 9 instruments above:
Return_today = ln(Close_today / Close_yesterday)
```

### Step 2: Volatility Adjusted Returns
```
For each instrument:
Sigma = Rolling 20-day standard deviation of returns
AdjReturn = Return / Sigma
```

### Step 3: Correlation Matrix (Rolling 60 days)
```
Build a 9x9 correlation matrix using 60 days of AdjReturns
```

### Step 4: Eigen Decomposition
```
From the correlation matrix, compute:
- Eigenvalues: lambda_1, lambda_2, ... lambda_9
- Eigenvectors: weights for each instrument in each factor
```

### Step 5: Eigen Signals
```
Eigen_Z       = Zscore of lambda_1 (over last 252 days)
Spread_Z      = Zscore of (lambda_1 - lambda_2)
Velocity      = lambda_1(today) - lambda_1(yesterday)
Acceleration  = Velocity(today) - Velocity(yesterday)
Accel_Z       = Zscore of Acceleration
```

### Step 6: TER (Trend Efficiency Ratio) of Nifty Total Market
```
Using Nifty Total Market CLOSE prices:
Net_Move = |Close_today - Close_20days_ago|
Total_Move = Sum of |Close_day_i - Close_day_i-1| for last 20 days
TER = Net_Move / Total_Move
```

### Step 7: Rotation Strength
```
Compare eigenvector weights today vs 10 days ago:
Rotation_i = Eigenvector_weight_i(today) - Eigenvector_weight_i(10 days ago)
RotationStrength = Sum of |Rotation_i| for all 9 instruments
RotationStrength_Z = Zscore of RotationStrength
```

### Step 8: Momentum Breadth (of your stock universe)
```
For all stocks in Nifty Total Market:
Count stocks where 20-day return > 0
MomentumBreadth = Count / Total stocks
```

### Step 9: Market Score
```
MarketScore = 0.35 * (1 - Eigen_Z_normalized)
            + 0.25 * TER
            + 0.25 * MomentumBreadth
            + 0.15 * (1 - RotationStrength_Z_normalized)
```

Note: "normalized" means clipped to 0-1 range.
Example: Eigen_Z_normalized = clip(Eigen_Z / 3, 0, 1)

### Step 10: Equity vs Gold Allocation
```
EquityWeight = 0.4 + 0.6 * MarketScore
GoldWeight   = 1 - EquityWeight
```

## WORKED EXAMPLE

```
Today's values:
  Eigen_Z = 0.65  --> normalized = 0.65/3 = 0.217
  TER = 0.72
  MomentumBreadth = 0.62
  RotationStrength_Z = 0.55 --> normalized = 0.55/3 = 0.183

MarketScore = 0.35 * (1 - 0.217)    = 0.274
            + 0.25 * 0.72           = 0.180
            + 0.25 * 0.62           = 0.155
            + 0.15 * (1 - 0.183)    = 0.123
                                    = 0.732

EquityWeight = 0.4 + 0.6 * 0.732 = 0.839 = 83.9%
GoldWeight   = 1 - 0.839 = 0.161 = 16.1%

If total capital = 100 lakhs:
  Equity = 83.9 lakhs
  Gold   = 16.1 lakhs
```

---

# LEVEL 1: MARKET CAP ALLOCATION (within Equity portion)

## What OHLC Data You Need

```
- Nifty LargeMidCap 250 Index (CLOSE prices)
- Nifty MidCap 150 Index (CLOSE prices)
- Nifty SmallCap 250 Index (CLOSE prices)
- Individual stock prices (to compute breadth per bucket)
```

## What You Calculate

### Step 1: Breadth for Each Cap Bucket

You need to know which stocks belong to which bucket.

```
Large+Mid stocks: stocks in Nifty LargeMidCap 250
Mid stocks:       stocks in Nifty MidCap 150
Small stocks:     stocks in Nifty SmallCap 250
```

For each bucket, compute:
```
Breadth_large = (stocks in LargeMidCap250 with positive 20d return) / (total stocks in LargeMidCap250)
Breadth_mid   = (stocks in MidCap150 with positive 20d return) / (total stocks in MidCap150)
Breadth_small = (stocks in SmallCap250 with positive 20d return) / (total stocks in SmallCap250)
```

### Step 2: Cap Score
```
CapScore_large = 0.7 * Breadth_large + 0.3 * Momentum_Z_of_LargeMidCap250_Index
CapScore_mid   = 0.7 * Breadth_mid   + 0.3 * Momentum_Z_of_MidCap150_Index
CapScore_small = 0.7 * Breadth_small + 0.3 * Momentum_Z_of_SmallCap250_Index
```

Where:
```
Momentum_Z_of_Index = Zscore(20-day return of that index)
```

### Step 3: Normalize to Get Weights
```
Total = CapScore_large + CapScore_mid + CapScore_small

CapWeight_large = CapScore_large / Total
CapWeight_mid   = CapScore_mid / Total
CapWeight_small = CapScore_small / Total
```

## WORKED EXAMPLE

```
Breadth data (computed from individual stock returns):
  Large+Mid: 165 out of 250 stocks have positive 20d return = 0.66
  MidCap:    82 out of 150 stocks have positive 20d return  = 0.547
  SmallCap:  87 out of 250 stocks have positive 20d return  = 0.348

Index momentum (20d return Z-scores):
  LargeMidCap 250 index 20d return Z = 0.8
  MidCap 150 index 20d return Z      = 0.5
  SmallCap 250 index 20d return Z    = 0.2

CapScore:
  Large = 0.7 * 0.66  + 0.3 * 0.8 = 0.462 + 0.24 = 0.702
  Mid   = 0.7 * 0.547 + 0.3 * 0.5 = 0.383 + 0.15 = 0.533
  Small = 0.7 * 0.348 + 0.3 * 0.2 = 0.244 + 0.06 = 0.304

Total = 0.702 + 0.533 + 0.304 = 1.539

Weights:
  Large = 0.702 / 1.539 = 45.6%
  Mid   = 0.533 / 1.539 = 34.6%
  Small = 0.304 / 1.539 = 19.8%

From previous step, Equity = 83.9 lakhs:
  Large+Mid cap stocks = 83.9 * 0.456 = 38.3 lakhs
  MidCap stocks        = 83.9 * 0.346 = 29.0 lakhs
  SmallCap stocks      = 83.9 * 0.198 = 16.6 lakhs
```

---

# LEVEL 2: SECTOR ALLOCATION (within each Cap bucket)

## What OHLC Data You Need

```
Sector ETF CLOSE prices (for sector momentum and sector breadth):
- BANKBEES
- ITBEES
- FMCGIETF
- PHARMABEES
- METAL
- AUTOBEES
- PSUBANK
- HEALTHIETF
- FINIETF

Plus: You need to know which stocks belong to which sector.
```

## What You Calculate

### Step 1: Sector Momentum Z-Score
```
For each sector ETF:
  Momentum = 20-day return of that ETF
  SectorMomentum_Z = Zscore(Momentum) across all sectors
```

### Step 2: Sector Breadth
```
For each sector:
  Count stocks in that sector with positive 20-day return
  SectorBreadth = count / total stocks in that sector
```

### Step 3: Sector Rotation (from Eigen Layer)
```
From the eigenvector of lambda_1 computed in Level 0:
  Each sector ETF has a weight in the eigenvector.
  SectorRotation_Z = Zscore(weight_today - weight_10days_ago)
```

### Step 4: Sector Score
```
SectorScore = 0.4 * SectorMomentum_Z
            + 0.4 * SectorBreadth
            + 0.2 * SectorRotation_Z
```

### Step 5: Normalize
```
SectorWeight_i = max(0, SectorScore_i) / Sum of max(0, SectorScore)
```

Note: We use max(0, ...) to avoid allocating to sectors with negative scores.

## WORKED EXAMPLE

```
Sector ETF data:

| Sector ETF   | 20d Return | Mom_Z | Sector Breadth | Rotation_Z | Score                           |
|--------------|-----------|-------|----------------|------------|----------------------------------|
| BANKBEES     | +8%       | 1.4   | 0.78           | 0.6        | 0.4*1.4+0.4*0.78+0.2*0.6 = 0.99 |
| FINIETF      | +7%       | 1.2   | 0.72           | 0.4        | 0.4*1.2+0.4*0.72+0.2*0.4 = 0.85 |
| METAL        | +6%       | 1.0   | 0.65           | 1.1        | 0.4*1.0+0.4*0.65+0.2*1.1 = 0.88 |
| AUTOBEES     | +5%       | 0.8   | 0.60           | 0.3        | 0.4*0.8+0.4*0.60+0.2*0.3 = 0.62 |
| ITBEES       | +3%       | 0.4   | 0.50           | 0.1        | 0.4*0.4+0.4*0.50+0.2*0.1 = 0.38 |
| PHARMABEES   | +2%       | 0.2   | 0.45           | -0.2       | 0.4*0.2+0.4*0.45+0.2*(-0.2)=0.22|
| HEALTHIETF   | +1%       | 0.1   | 0.42           | -0.1       | 0.4*0.1+0.4*0.42+0.2*(-0.1)=0.19|
| PSUBANK      | -1%       | -0.3  | 0.35           | -0.5       | 0.4*(-0.3)+0.4*0.35+0.2*(-0.5)=-0.02|
| FMCGIETF     | -2%       | -0.5  | 0.30           | -0.3       | 0.4*(-0.5)+0.4*0.30+0.2*(-0.3)=-0.14|

After max(0, score) -- PSUBANK and FMCGIETF become 0:

Sum of positive scores = 0.99 + 0.85 + 0.88 + 0.62 + 0.38 + 0.22 + 0.19 = 4.13

Sector Weights:
| Sector     | Weight |
|------------|--------|
| BANKBEES   | 24.0%  |
| METAL      | 21.3%  |
| FINIETF    | 20.6%  |
| AUTOBEES   | 15.0%  |
| ITBEES     | 9.2%   |
| PHARMABEES | 5.3%   |
| HEALTHIETF | 4.6%   |
| PSUBANK    | 0%     |
| FMCGIETF   | 0%     |

Now apply within LargeCap allocation (38.3 lakhs):
  BANKBEES stocks from large cap = 38.3 * 0.24 = 9.2 lakhs
  METAL stocks from large cap    = 38.3 * 0.213 = 8.2 lakhs
  FINIETF stocks from large cap  = 38.3 * 0.206 = 7.9 lakhs
  ... and so on
```

**IMPORTANT:** The same sector weights apply within each cap bucket, OR you can compute separate sector breadth for each cap bucket (more accurate but more complex).

---

# LEVEL 3: STOCK SELECTION (within each Sector + Cap bucket)

## What OHLC Data You Need

```
For EVERY stock in Nifty Total Market:
- Daily OHLC (Open, High, Low, Close)
- Daily Volume (optional, for liquidity filter)
```

## What You Calculate

### Step 1: 20-Day Momentum Z-Score
```
For each stock:
  Momentum = (Close_today - Close_20days_ago) / Close_20days_ago
  Momentum_Z = Zscore(Momentum) across all stocks
```

### Step 2: TER (per stock)
```
Net_Move = |Close_today - Close_20days_ago|
Total_Move = Sum of |Close_i - Close_i-1| for last 20 days
TER = Net_Move / Total_Move
```

### Step 3: Volatility Expansion
```
ATR20 = Average True Range over 20 days
ATR50 = Average True Range over 50 days
VolExpansion = ATR20 / ATR50

Where True Range = max(High-Low, |High-PrevClose|, |Low-PrevClose|)
```

### Step 4: Momentum Acceleration
```
M20 = 20-day return
M40 = 40-day return
MomentumAcceleration = M20 - M40
```

### Step 5: Stock Score
```
StockScore = 0.4 * Momentum_Z
           + 0.3 * TER
           + 0.2 * VolExpansion
           + 0.1 * MomentumAcceleration
```

### Step 6: Filters (REJECT stock if any is true)
```
REJECT if:
  Momentum_Z > 2       (parabolic, too late)
  Momentum_Z < 0       (no uptrend)
  TER < 0.5            (choppy)
  MomentumAcceleration < 0 and Momentum_Z > 1.5  (decaying strong trend)
```

### Step 7: Decay Penalty
```
MomentumDecay = M20 - M40
MomentumDecay_Z = Zscore(MomentumDecay)

DecayPenalty = max(0, -MomentumDecay_Z)
AdjustedScore = StockScore * (1 - 0.5 * DecayPenalty)
```

### Step 8: Stock Weights (within sector+cap bucket)
```
StockWeight = AdjustedScore / Sum(AdjustedScore for all eligible stocks in same bucket)
```

## WORKED EXAMPLE

```
Within Large Cap + Banking Sector bucket (9.2 lakhs available):

Eligible banking stocks after filters:

| Stock      | Mom_Z | TER  | VolExp | MomAccel | Raw Score | Decay_Z | Adj Score |
|------------|-------|------|--------|----------|-----------|---------|-----------|
| HDFC Bank  | 1.5   | 0.72 | 1.15   | +0.05    | 0.4*1.5+0.3*0.72+0.2*1.15+0.1*0.05 = 1.05 | 0.2 (no penalty) | 1.05 |
| ICICI Bank | 1.3   | 0.68 | 1.10   | +0.03    | 0.4*1.3+0.3*0.68+0.2*1.10+0.1*0.03 = 0.95 | -0.3 (no penalty) | 0.95 |
| Kotak      | 1.1   | 0.60 | 1.05   | +0.01    | 0.4*1.1+0.3*0.60+0.2*1.05+0.1*0.01 = 0.84 | -0.1 (no penalty) | 0.84 |
| SBI        | 0.9   | 0.55 | 0.95   | -0.02   | 0.4*0.9+0.3*0.55+0.2*0.95+0.1*(-0.02)=0.71| -0.7 (penalty=0.7)| 0.71*(1-0.35)=0.46|
| Axis Bank  | 0.7   | 0.50 | 0.90   | -0.05   | 0.4*0.7+0.3*0.50+0.2*0.90+0.1*(-0.05)=0.60| -0.9 (penalty=0.9)| 0.60*(1-0.45)=0.33|

Sum of adjusted scores = 1.05 + 0.95 + 0.84 + 0.46 + 0.33 = 3.63

Stock weights:
  HDFC Bank  = 1.05 / 3.63 = 28.9%  --> 9.2 * 0.289 = 2.66 lakhs
  ICICI Bank = 0.95 / 3.63 = 26.2%  --> 9.2 * 0.262 = 2.41 lakhs
  Kotak      = 0.84 / 3.63 = 23.1%  --> 9.2 * 0.231 = 2.13 lakhs
  SBI        = 0.46 / 3.63 = 12.7%  --> 9.2 * 0.127 = 1.17 lakhs
  Axis Bank  = 0.33 / 3.63 = 9.1%   --> 9.2 * 0.091 = 0.84 lakhs
```

---

# FINAL POSITION SIZE FORMULA

For any stock, the final allocation is:

```
Position = TotalCapital
         * EquityWeight              (from Level 0)
         * CapWeight                  (from Level 1)
         * SectorWeight              (from Level 2)
         * StockWeight               (from Level 3)
```

## Full Trace Example: HDFC Bank

```
TotalCapital = 100 lakhs

Level 0: EquityWeight = 0.839
Level 1: LargeCapWeight = 0.456
Level 2: BankingSectorWeight = 0.240
Level 3: HDFCBankStockWeight = 0.289

HDFC Bank position = 100 * 0.839 * 0.456 * 0.240 * 0.289
                   = 2.66 lakhs
                   = 2.66% of total portfolio
```

---

# COMPLETE DATA REQUIREMENTS SUMMARY

## OHLC Data You Need Daily

### For Eigen Layer (Level 0) - 9 instruments
```
1. Nifty Total Market Index
2. Nifty LargeMidCap 250 Index
3. Nifty MidCap 150 Index
4. Nifty SmallCap 250 Index
5. Gold (GOLDBEES or MCX Gold)
6. BANKBEES
7. ITBEES
8. METAL
9. FINIETF
```
Use: CLOSE prices only. Need 60+ days history for rolling correlation.

### For Cap Breadth (Level 1) - Index constituents
```
1. Nifty LargeMidCap 250 Index CLOSE
2. Nifty MidCap 150 Index CLOSE
3. Nifty SmallCap 250 Index CLOSE
4. All individual stock CLOSE prices (to count breadth per bucket)
```

### For Sector Signals (Level 2) - 9 ETFs
```
1. BANKBEES    CLOSE
2. ITBEES      CLOSE
3. FMCGIETF    CLOSE
4. PHARMABEES  CLOSE
5. METAL       CLOSE
6. AUTOBEES    CLOSE
7. PSUBANK     CLOSE
8. HEALTHIETF  CLOSE
9. FINIETF     CLOSE
```

### For Stock Selection (Level 3) - All stocks
```
Every stock in your universe:
  - OHLC (Open, High, Low, Close) daily
  - Need 50+ days history for ATR50
```

---

# WHAT TO CALCULATE AND WHEN

## Every Day (before market opens next day)
```
1. Update all OHLC data
2. Compute eigen signals (Eigen_Z, Spread_Z, Accel_Z, RotationStrength)
3. Monitor crash protection signals
4. Check if any stock hit stop loss
```

## Every 10 Days (Rebalance Day)
```
1. Compute MarketScore --> Equity vs Gold allocation
2. Compute Cap Breadth --> Large/Mid/Small weights
3. Compute Sector Scores --> Sector weights
4. Compute Stock Scores --> Stock selection + weights
5. Compute decay penalties
6. Generate target portfolio
7. Execute trades to move from current to target
```

---

# STOP LOSS CALCULATION

## What OHLC You Need
```
- Eigen_Z (already computed in Level 0)
- Each stock's entry price
```

## Formula
```
BaseStop = 15%   (you can adjust this)

StopLoss = BaseStop * (1 - Eigen_Z / 3)

Example:
  Eigen_Z = 0.65
  StopLoss = 15% * (1 - 0.65/3) = 15% * 0.783 = 11.7%

  If HDFC Bank entry = 1700
  Stop price = 1700 * (1 - 0.117) = 1501
```

When Eigen_Z is high (crowded market), stops tighten automatically.

---

# PROFIT BOOKING

## Formula
```
ProfitScore = Momentum_Z_of_stock * Eigen_Z

If ProfitScore > 3: sell 30-50% of that stock's position
```

## Example
```
HDFC Bank Momentum_Z = 1.8
Market Eigen_Z = 1.7
ProfitScore = 1.8 * 1.7 = 3.06 --> TRIGGER

Action: Sell 30% of HDFC Bank position
```

---

# SECTOR-TO-STOCK MAPPING

You need a mapping file that says which stock belongs to which sector.

Example structure:
```
| Stock      | Sector     | Market Cap Bucket |
|------------|------------|-------------------|
| HDFC Bank  | Banking    | Large             |
| ICICI Bank | Banking    | Large             |
| SBI        | Banking    | Large             |
| Kotak      | Banking    | Large             |
| Infosys    | IT         | Large             |
| TCS        | IT         | Large             |
| Reliance   | Energy     | Large             |
| Tata Steel | Metal      | Large             |
| ...        | ...        | ...               |
```

The sector for each stock should match one of your 9 sector ETFs:
- Banking --> BANKBEES
- IT --> ITBEES
- FMCG --> FMCGIETF
- Pharma --> PHARMABEES
- Metal --> METAL
- Auto --> AUTOBEES
- PSU Banks --> PSUBANK
- Healthcare --> HEALTHIETF
- Financial Services --> FINIETF

Stocks that don't fit any of these 9 sectors can go into an "Others" bucket with equal weight.

---

# QUICK DECISION FLOWCHART

```
Every 10 Days:

1. Is MarketScore > 0.7?
   YES --> Full equity (88%+), minimal gold
   NO  --> Is MarketScore < 0.35?
           YES --> Defensive (52-64% equity, rest gold)
           NO  --> Normal allocation

2. Is SmallCap breadth > 0.55?
   YES --> Allow 20-25% in small caps
   NO  --> Reduce to 10-15% small caps

3. For each sector: Is SectorScore > 0?
   YES --> Include sector
   NO  --> Skip sector (0% allocation)

4. For each stock: Does it pass ALL filters?
   - Momentum_Z between 0 and 2?
   - TER > 0.5?
   - Not decaying badly?
   YES --> Include in portfolio
   NO  --> Skip stock

5. Is CrashRisk > 1?
   YES --> Cut equity to 60%, increase gold to 40%
   NO  --> Normal allocation
```

---

# Z-SCORE CALCULATION (IMPORTANT)

Many formulas use "Z-score". Here's exactly how to compute it:

```
Zscore(X) = (X - Mean(X over last 252 days)) / StdDev(X over last 252 days)
```

Example:
```
lambda_1 today = 3.2

Over last 252 trading days:
  Mean of lambda_1 = 2.1
  StdDev of lambda_1 = 0.6

Eigen_Z = (3.2 - 2.1) / 0.6 = 1.83
```

This means lambda_1 is 1.83 standard deviations above its 1-year average.
Market is significantly more correlated than usual --> crowding.

---

# NORMALIZATION (for MarketScore formula)

When we say "Eigen_Z_normalized" in the MarketScore formula:

```
Eigen_Z_normalized = clip(Eigen_Z / 3, 0, 1)

Examples:
  Eigen_Z = 0.5  --> 0.5/3 = 0.167
  Eigen_Z = 1.5  --> 1.5/3 = 0.500
  Eigen_Z = 3.0  --> 3.0/3 = 1.000
  Eigen_Z = 4.0  --> clip(4/3, 0, 1) = 1.000  (capped at 1)
  Eigen_Z = -1.0 --> clip(-1/3, 0, 1) = 0.000 (floored at 0)
```

Same for RotationStrength_Z_normalized.

---

# MINIMUM DATA HISTORY NEEDED

Before you can start trading:
```
- 252 trading days (~1 year) of OHLC for all instruments
  (needed for Z-score calculation)
- 60 days minimum for correlation matrix
- 50 days minimum for ATR50
```

So you need at least 1 year of historical data before going live.
