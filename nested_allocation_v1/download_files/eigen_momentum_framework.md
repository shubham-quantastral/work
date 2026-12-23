# Eigen Market Structure + Momentum Portfolio Framework
## Complete System Documentation with Examples

---

# PART 1: EIGENVALUE FOUNDATIONS

---

## 1. Correlation Matrix (Starting Point)

Everything begins with the correlation matrix of asset returns.

**Example Universe:**
- Nifty
- BankNifty
- Midcap
- Gold
- Crude

**Example Correlation Matrix:**

|         | Nifty | BN    | MC    | Gold  | Crude |
|---------|-------|-------|-------|-------|-------|
| Nifty   | 1     |       |       |       |       |
| BN      | 0.85  | 1     |       |       |       |
| MC      | 0.82  | 0.80  | 1     |       |       |
| Gold    | -0.20 | -0.15 | -0.25 | 1     |       |
| Crude   | 0.10  | 0.20  | 0.15  | 0.40  | 1     |

This matrix tells us which assets move together and which move opposite.
To understand market structure from this, we use **eigen decomposition**.

---

## 2. Volatility Adjusted Returns (Data Preparation)

Before computing correlation, we adjust returns for volatility bias.

**Step 1:** Compute daily log returns:
```
r_i(t) = log(P_t / P_(t-1))
```

**Step 2:** Compute rolling volatility:
```
sigma_i = rolling std (20 days)
```

**Step 3:** Adjusted returns:
```
AdjustedReturn_i = r_i / sigma_i
```

**Purpose:** Removes volatility bias. Large or volatile assets no longer dominate correlations.

**Step 4:** Build correlation matrix using rolling 60-day window:
```
C = corr(AdjustedReturn)
```

---

## 3. Eigen Decomposition

Decompose the correlation matrix:
```
C = Q * Lambda * Q'
```

Where:
- **Lambda** = eigenvalues (diagonal matrix)
- **Q** = eigenvectors

### Eigenvalues

Eigenvalues are sorted from largest to smallest:
```
lambda_1 >= lambda_2 >= lambda_3 ... >= lambda_N
```

**Key property:** Sum of all eigenvalues = number of assets (N)

**Example with 5 assets:**

| Eigenvalue | Value | Meaning        |
|------------|-------|----------------|
| lambda_1   | 3.4   | market factor  |
| lambda_2   | 0.9   | sector factor  |
| lambda_3   | 0.4   | noise          |
| lambda_4   | 0.2   | noise          |
| lambda_5   | 0.1   | noise          |

Since sum = 5 and lambda_1 = 3.4, this means **68% of market movement is driven by one factor**.

That factor is usually:
- Market panic
- Liquidity flows
- Macro theme

---

## 4. Random Matrix Theory (RMT) Filtering

Raw correlation matrices are noisy. Even random data produces eigenvalues.
RMT identifies which eigenvalues are statistically meaningful.

**Noise Boundary Calculation:**

Given:
- N = number of assets
- T = length of rolling window

Compute:
```
Q = T / N
lambda_min = (1 - sqrt(1/Q))^2
lambda_max = (1 + sqrt(1/Q))^2
```

**Example:**
```
N = 8, T = 60
Q = 60 / 8 = 7.5
lambda_min ~ 0.35
lambda_max ~ 1.90
```

**Filter rule:** Keep only eigenvalues where `lambda_i > lambda_max`.

**Example eigenvalues:**
```
lambda_1 = 3.2   --> ABOVE lambda_max = 1.90 --> REAL factor
lambda_2 = 1.4   --> INSIDE noise band --> noise
lambda_3 = 0.7   --> noise
lambda_4 = 0.5   --> noise
...
```

Only lambda_1 is a true market factor. This stabilizes the model dramatically.

---

## 5. Eigenvectors (Who Drives the Market)

Each eigenvalue has an **eigenvector** - a set of weights for each asset.

The eigenvector comes from solving:
```
C * v = lambda * v
```

The algorithm finds vector v such that multiplying the correlation matrix by v produces the same vector scaled by lambda.

**Example eigenvector for lambda_1:**

| Asset      | Weight |
|------------|--------|
| Nifty      | 0.51   |
| BankNifty  | 0.55   |
| Midcap     | 0.52   |
| Gold       | -0.38  |

**Interpretation:** The dominant market factor looks like:
```
0.51 * Nifty + 0.55 * BankNifty + 0.52 * Midcap - 0.38 * Gold
```

**Why these numbers appear around 0.5:**
Eigenvectors are normalized so that:
```
sum(v_i^2) = 1
0.51^2 + 0.55^2 + 0.52^2 + (-0.38)^2 ~ 1
```

The weights are NOT percentages - they are relative influence values.

**Negative weight (Gold = -0.38):** Gold moves opposite to the dominant factor.
When equities go up, Gold tends to go down (risk-on/risk-off).

**Think of eigenvector as a portfolio:**
```
Factor portfolio = 0.51*Nifty + 0.55*BN + 0.52*Midcap - 0.38*Gold
```
When that portfolio moves, lambda_1 measures how strong that move is.

**Simple analogy - crowd pushing a car:**
- Person A pushes with force 56
- Person B pushes with force 54
- Person C pushes with force 52
- Person D pushes opposite with force -15

Eigenvalue = total force.
Eigenvector = who is pushing and how much.

---

## 6. Eigenvector Centrality

Centrality measures how influential each asset is in the market factor.

**Formula:**
```
Centrality_i = |Eigenvector_weight_i|
```

We use absolute value because influence matters more than direction.

**Example Calculation:**

| Asset      | Weight | Centrality |
|------------|--------|------------|
| BankNifty  | 0.55   | 0.55       |
| Midcap     | 0.52   | 0.52       |
| Nifty      | 0.51   | 0.51       |
| Gold       | -0.38  | 0.38       |

**Ranking:**
1. BankNifty (0.55) = strongest leader
2. Midcap (0.52)
3. Nifty (0.51)
4. Gold (0.38) = least influential

**Meaning:** BankNifty is the most influential asset in the system.

**Converting to percent contribution:**
```
Contribution_i = |v_i| / sum(|v|)
```

| Asset      | |Weight| | Contribution |
|------------|---------|--------------|
| Nifty      | 0.51    | 26%          |
| BN         | 0.55    | 28%          |
| MC         | 0.52    | 27%          |
| Gold       | 0.38    | 19%          |

Total = 0.51 + 0.55 + 0.52 + 0.38 = 1.96

BankNifty contributes the most (28%) to the market factor.

---

## 7. Leader Score

Combine centrality with momentum to identify crowded leaders.

**Formula:**
```
LeaderScore_i = Centrality_i * Momentum_Z_i
```

**Example:**

| Asset  | Centrality | Momentum_Z | LeaderScore |
|--------|-----------|------------|-------------|
| BN     | 0.55      | 2.1        | 1.16        |
| MC     | 0.52      | 1.8        | 0.94        |
| Nifty  | 0.51      | 1.2        | 0.61        |
| Gold   | 0.38      | -0.8       | -0.30       |

**Interpretation:**
- BankNifty = crowded leader (highest score)
- Gold = laggard (lowest score)
- Trade idea: Short BN, Long Gold

---

# PART 2: EIGEN MARKET STRUCTURE SIGNALS

---

## 8. Eigen Spread

Measures factor dominance.

**Formula:**
```
Spread = lambda_1 - lambda_2
```

**Example:**
```
lambda_1 = 3.4, lambda_2 = 0.9
Spread = 2.5
```

**Normalize:**
```
Spread_Z = Zscore(Spread)
```

| Spread | Meaning                    |
|--------|----------------------------|
| small  | diversified market         |
| large  | single dominant theme      |

Large spread = crowded market. Usually occurs during:
- Banking rally
- Energy crisis
- Crash panic

---

## 9. Eigenvalue Z-Score (Eigen Stress)

Normalize lambda_1:
```
Eigen_Z = Zscore(lambda_1)
```

| Eigen_Z | Market Condition |
|---------|-----------------|
| < 0     | dispersion      |
| 0-1     | normal          |
| 1-2     | crowding        |
| > 2     | panic           |

**Example:** Eigen_Z = 1.8 means assets are moving together strongly.

---

## 10. Eigenvalue Velocity

Measures how fast lambda_1 is changing.

**Formula:**
```
Velocity_t = lambda_1(t) - lambda_1(t-1)
```

**Example Calculation:**

| Day  | lambda_1 | Velocity |
|------|----------|----------|
| Day1 | 2.0      | -        |
| Day2 | 2.2      | 0.2      |
| Day3 | 2.6      | 0.4      |
| Day4 | 3.1      | 0.5      |

Velocity increasing: 0.2 -> 0.4 -> 0.5
Meaning: correlation rising faster. Market becoming more crowded.

---

## 11. Eigenvalue Acceleration

Measures change in velocity - how fast the speed itself is changing.

**Formula:**
```
Acceleration_t = Velocity_t - Velocity_(t-1)
```

Or equivalently:
```
A_t = lambda_1(t) - 2*lambda_1(t-1) + lambda_1(t-2)
```

**Example Calculation (continuing from above):**

| Day  | Velocity | Acceleration |
|------|----------|--------------|
| Day2 | 0.2      | -            |
| Day3 | 0.4      | 0.2          |
| Day4 | 0.5      | 0.1          |

**Normalize:**
```
Accel_Z = Zscore(Acceleration)
```

| Accel_Z | Meaning             |
|---------|---------------------|
| < 0     | crowding easing     |
| 0-1     | stable              |
| 1-2     | crowding building   |
| > 2     | instability/panic   |

**Intuition - Stadium analogy:**
- lambda_1 = how full the stadium is
- Velocity = how fast people are entering
- Acceleration = whether the entry speed is increasing

If acceleration spikes = sudden rush of people = system becomes unstable.

---

## 12. Crowding Score

Combine all eigen signals into one number.

**Formula:**
```
Crowding = Eigen_Z + Spread_Z + Accel_Z
```

| Score | Market         |
|-------|----------------|
| < 1   | dispersed      |
| 1-3   | moderate       |
| > 3   | extreme crowding |

**Example:**
```
Eigen_Z = 1.8, Spread_Z = 2.0, Accel_Z = 1.5
Crowding = 5.3 --> extreme crowding
```

---

## 13. Eigen Rotation

Measures how leadership is changing over time.

**Formula:**
```
Rotation_i = Eigenvector_i(t) - Eigenvector_i(t-k)
```

**Example:**

| Asset  | Old Weight | New Weight | Rotation |
|--------|-----------|------------|----------|
| BN     | 0.60      | 0.45       | -0.15    |
| MC     | 0.55      | 0.42       | -0.13    |
| Nifty  | 0.52      | 0.40       | -0.10    |
| Crude  | 0.20      | 0.35       | +0.15    |
| Gold   | -0.10     | 0.30       | +0.40    |

**Interpretation:** Energy and metals gaining influence. Capital rotating from equities to commodities.

**Normalize:**
```
Rotation_Z = Zscore(Rotation)
```

| Rotation_Z | Meaning                     |
|------------|-----------------------------|
| positive   | asset gaining leadership    |
| negative   | asset losing leadership     |

---

## 14. Rotation Strength Indicator

Measures how much leadership is changing across the entire system.

**Formula:**
```
RotationStrength = sum(|Rotation_i|)
```

**Example Calculation:**

| Asset  | Rotation | |Rotation| |
|--------|----------|-----------|
| BN     | -0.15    | 0.15      |
| MC     | -0.13    | 0.13      |
| Nifty  | -0.12    | 0.12      |
| Crude  | +0.15    | 0.15      |
| Gold   | +0.40    | 0.40      |

```
RotationStrength = 0.15 + 0.13 + 0.12 + 0.15 + 0.40 = 0.95
```

**Normalize:**
```
RotationStrength_Z = Zscore(RotationStrength)
```

| Value  | Meaning            |
|--------|--------------------|
| < 0    | stable market      |
| 0-1    | moderate rotation  |
| > 1.5  | strong rotation    |
| > 2    | regime change      |

**Intuition:** Think of capital moving between assets.
- Small value = same leaders
- Large value = money moving rapidly

---

## 15. TER (Trend Efficiency Ratio)

Measures trend quality for each asset.

**Formula:**
```
TER = Net directional movement / Total movement
```

**Example:**

| Price path    | Net Move | Total Move | TER  |
|---------------|----------|------------|------|
| Smooth trend  | 10       | 12         | 0.83 |
| Choppy        | 5        | 20         | 0.25 |

| TER      | Meaning      |
|----------|--------------|
| > 0.65   | strong trend |
| 0.45-0.65| moderate     |
| < 0.45   | noisy market |

TER measures trend quality - how efficiently price moves in one direction.

---

# PART 3: REGIME DETECTION

---

## 16. Market Regimes

Using Eigen_Z, Spread_Z, RotationStrength, and Accel_Z to define regimes.

### Regime 1 - Trend Market
**Condition:**
```
Eigen_Z < 1
RotationStrength_Z < 1
```
**Meaning:** Assets moving independently, correlations low.
**Strategy:** Trend following.

### Regime 2 - Crowded Trend
**Condition:**
```
Eigen_Z > 1
Spread_Z > 1
```
**Meaning:** Single theme dominating.
**Strategy:** Mean reversion. Fade leaders.

### Regime 3 - Rotation Market
**Condition:**
```
RotationStrength_Z > 1.5
```
**Meaning:** Leadership shifting.
**Strategy:** Long emerging leaders, short fading leaders.

### Regime 4 - Panic
**Condition:**
```
Eigen_Z > 2
Accel_Z > 2
```
**Meaning:** Instability.
**Strategy:** Volatility breakout. Expect violent moves.

---

## 17. TER x Eigen Crowding Interaction

TER tells: how strong the trend is.
Eigen tells: how crowded the market is.

| Case | TER  | Crowding | Meaning             | Strategy          |
|------|------|----------|---------------------|-------------------|
| 1    | High | Low      | Healthy trend       | Trend following   |
| 2    | High | High     | Late stage trend    | Fade leaders      |
| 3    | Low  | Low      | Random market       | Avoid trading     |
| 4    | Low  | High     | Panic/liquidation   | Volatility breakout|

---

## 18. What Eigen_Z=0.5, RotationStrength=0.6, TER=0.7 Means Together

**Eigen_Z = 0.5:** Correlations are normal. Sectors behaving independently. Market not crowded. Momentum strategies work well.

Example environment: banks rising, IT flat, metals rising, pharma falling. Different sectors doing different things. Ideal for stock selection.

**RotationStrength = 0.6:** Sector leadership stable. Banks leading consistently, IT secondary, FMCG weak. Trends persist, leaders keep leading. Perfect for momentum systems.

**TER = 0.7:** Trend is smooth and strong. Price path like 100 -> 102 -> 104 -> 106 -> 108.

**Combined interpretation:** Healthy trending market. Momentum strategy should perform very well.

**Opposite example (bad for momentum):**
```
Eigen_Z = 1.8 (crowding)
RotationStrength = 1.6 (regime shift)
TER = 0.4 (choppy)
```
Unstable market. Momentum strategies usually lose money here.
Action: reduce exposure, increase gold allocation.

---

# PART 4: MOMENTUM PORTFOLIO APPLICATION

---

## 19. Strategy Design

**Universe:** Nifty 500 stocks + Gold + Silver
**Rebalance:** Every 10 days
**Core:** Momentum portfolio with macro risk filters

**Architecture - 4 Layers:**
```
Layer 1: Market Risk Detection
Layer 2: Asset Allocation (Equity vs Gold/Silver)
Layer 3: Sector + Market Cap Allocation
Layer 4: Stock Selection
```

---

## 20. Market Risk Score (Layer 1)

**Formula:**
```
RiskScore = 0.4 * Eigen_Z + 0.3 * RotationStrength_Z + 0.3 * (1 - TER)
```

| RiskScore | Market        |
|-----------|---------------|
| < 0.5     | strong trend  |
| 0.5-1     | moderate      |
| 1-1.5     | unstable      |
| > 1.5     | panic risk    |

**Example - Strong Trend:**
```
Eigen_Z = 0.5, RotationStrength = 0.6, TER = 0.7
RiskScore = 0.4*0.5 + 0.3*0.6 + 0.3*(0.3)
          = 0.20 + 0.18 + 0.09 = 0.47
```

**Example - Crowded Market:**
```
Eigen_Z = 1.4, RotationStrength = 1.2, TER = 0.5
RiskScore = 0.4*1.4 + 0.3*1.2 + 0.3*0.5
          = 0.56 + 0.36 + 0.15 = 1.07
```

---

## 21. Market Score (Inverted Risk)

**Formula:**
```
MarketScore = 0.35*(1-Eigen_Z_norm) + 0.25*TER_norm + 0.25*MomentumBreadth + 0.15*(1-RotationStrength_norm)
```

| MarketScore | Market Regime  |
|-------------|----------------|
| > 0.7       | strong trend   |
| 0.5-0.7     | normal         |
| 0.35-0.5    | unstable       |
| < 0.35      | risk-off       |

---

## 22. Equity vs Gold/Silver Allocation (Layer 2)

**Formula:**
```
EquityWeight = max(0.4, 1 - 0.25 * RiskScore)
```

Or equivalently:
```
EquityWeight = 0.4 + 0.6 * MarketScore
```

**Example Calculations:**

| RiskScore | EquityWeight | Gold+Silver |
|-----------|-------------|-------------|
| 0.47      | 88%         | 12%         |
| 1.07      | 73%         | 27%         |
| 1.50      | 62%         | 38%         |

Using MarketScore version:

| MarketScore | Equity | Gold+Silver |
|-------------|--------|-------------|
| 0.8         | 88%    | 12%         |
| 0.6         | 76%    | 24%         |
| 0.4         | 64%    | 36%         |
| 0.2         | 52%    | 48%         |

**Gold vs Silver split within the non-equity portion:**
```
GoldWeight = (0.6 + 0.2 * Eigen_Z) * (1 - EquityWeight)
SilverWeight = remaining
```
Higher Eigen_Z = more Gold (safety), lower Eigen_Z = more Silver.

---

## 23. Market Cap Allocation (Layer 3a)

### Breadth per Market Cap Bucket

**Momentum Breadth calculation for each bucket:**
```
Breadth_i = Number of stocks with positive momentum / Total stocks in group
```

**Example:**
- Large caps: 65 positive out of 100 = 0.65
- Mid caps: 78 positive out of 150 = 0.52
- Small caps: 84 positive out of 250 = 0.34

### Cap Score

**Formula:**
```
CapScore_i = 0.7 * Breadth_i + 0.3 * Momentum_i
```

**Normalize:**
```
CapWeight_i = CapScore_i / sum(CapScore)
```

**Example:**

| Category | Breadth | Score | Weight |
|----------|---------|-------|--------|
| Large    | 0.70    | 0.67  | 42%    |
| Mid      | 0.55    | 0.53  | 33%    |
| Small    | 0.40    | 0.39  | 25%    |

Sum of scores = 1.59. Large = 0.67/1.59 = 42%, etc.

### SmallCapScore (Alternative formula)

```
SmallCapScore = 0.5*TER + 0.3*(1-Eigen_Z) + 0.2*(1-RotationStrength_Z)
```

**Example - Good for small caps:**
```
TER = 0.65, Eigen_Z = 0.7, Rotation = 0.6
SmallCapScore = 0.5*0.65 + 0.3*(0.3) + 0.2*(0.4)
             = 0.325 + 0.09 + 0.08 = 0.495 (moderate)
```
Result: Large 45%, Mid 35%, Small 20%

**Example - Bad for small caps:**
```
TER = 0.4, Eigen_Z = 1.8, Rotation = 1.4
SmallCapScore = 0.5*0.4 + 0.3*(-0.8) + 0.2*(-0.4)
             = 0.2 - 0.24 - 0.08 = -0.12 (very low)
```
Result: Large 70%, Mid 20%, Small 10%

### Breadth Map (Market Cap)

Track momentum diffusion across caps over time:

**Phase 1 (large caps leading):**

| Category | Breadth |
|----------|---------|
| Large    | 0.70    |
| Mid      | 0.45    |
| Small    | 0.30    |

**Phase 2 (momentum spreading):**

| Category | Breadth |
|----------|---------|
| Large    | 0.75    |
| Mid      | 0.65    |
| Small    | 0.50    |

Increase midcap exposure.

**Phase 3 (fully diffused):**

| Category | Breadth |
|----------|---------|
| Large    | 0.70    |
| Mid      | 0.72    |
| Small    | 0.65    |

Small caps can outperform.

### Breadth Exhaustion (Warning)

| Category | Breadth |
|----------|---------|
| Large    | 0.65    |
| Mid      | 0.40    |
| Small    | 0.20    |

Momentum narrowing. Only few stocks driving the index.
Action: reduce equity exposure, tighten stop losses.

---

## 24. Sector Allocation (Layer 3b)

### Sector Score

**Formula:**
```
SectorScore = 0.4 * SectorMomentum_Z + 0.4 * SectorBreadth + 0.2 * SectorRotation_Z
```

**Normalize:**
```
SectorWeight_i = SectorScore_i / sum(SectorScore)
```

**Example:**

| Sector  | Momentum_Z | Breadth | Rotation_Z | Score |
|---------|-----------|---------|-----------|-------|
| Banks   | 1.5       | 0.75    | 0.8       | 1.06  |
| Energy  | 1.2       | 0.78    | 1.1       | 1.02  |
| IT      | 0.6       | 0.48    | 0.3       | 0.49  |
| Pharma  | -0.3      | 0.40    | -0.2      | 0.00  |

Banks score: 0.4*1.5 + 0.4*0.75 + 0.2*0.8 = 0.60 + 0.30 + 0.16 = 1.06

Sum = 1.06 + 1.02 + 0.49 + 0.00 = 2.57

| Sector  | Weight |
|---------|--------|
| Banks   | 41%    |
| Energy  | 40%    |
| IT      | 19%    |
| Pharma  | 0%     |

### Sector Breadth

```
SectorBreadth = StocksAbove50DMA_sector / TotalStocks_sector
```

| SectorBreadth | Action          |
|---------------|-----------------|
| > 60%         | overweight      |
| 40-60%        | neutral         |
| < 40%         | avoid           |

### Sector Rotation Detection

```
Rotation_i = Eigenvector_i(t) - Eigenvector_i(t-10)
```

**Example:**

| Sector  | Rotation |
|---------|----------|
| Banks   | -0.15    |
| IT      | -0.10    |
| Metals  | +0.20    |
| Energy  | +0.25    |

Money moving into commodities. Strategy: reduce banks, increase metals/energy.

---

## 25. Sector Leadership Cycles

Capital rotates through sectors in repeatable phases:

```
Defensive -> Financials -> Industrials -> Commodities -> Tech -> Consumer -> Defensive
```

### Phase Details:

**Phase 1 - Defensive (Pharma, FMCG, Utilities):**
- Market: weak growth, risk-off
- Breadth: low, Eigen_Z: moderate, TER: weak
- Action: focus on defensive sectors, reduce small caps

**Phase 2 - Financial Leadership (Banks, Financial Services):**
- Reason: economic recovery expectations, credit expansion
- Breadth: improving, RotationStrength: increasing
- Bank stocks become early leaders

**Phase 3 - Industrial Expansion (Capital Goods, Infra, Auto):**
- Market: economic expansion
- Breadth: high, TER: strong, Eigen_Z: low
- Momentum strategies perform very well here

**Phase 4 - Commodity Cycle (Metals, Energy, Mining):**
- Reason: inflation and demand surge
- RotationStrength: high, commodity momentum: strong
- Commodities dominate returns

**Phase 5 - Technology/Growth (IT, Digital):**
- Reason: earnings expansion phase
- Momentum diffusion: high, TER: strong

**Phase 6 - Late Cycle (Consumer, Retail, Speculative):**
- Momentum_Z: extreme, Eigen_Z: high, Breadth: falling
- DANGEROUS for momentum. Crashes often start here.

### Detecting the Phase

**Sector Leadership Indicator:**
```
SectorLeadershipScore = Momentum_Z + Centrality_Z + Rotation_Z
```

Highest scores = current leaders.

**Early rotation signal example:**

| Sector  | Momentum | Rotation |
|---------|----------|----------|
| Banks   | 1.5      | -0.3     |
| Energy  | 0.9      | 1.2      |

Money leaving banks -> entering energy. Energy likely to become next leader.

---

# PART 5: STOCK SELECTION (Layer 4)

---

## 26. Momentum Signal

```
Momentum = 20-day return
Momentum_Z = Zscore(momentum)
```

**CRITICAL CONSTRAINT:**
```
0 < Momentum_Z < 2
```

Reason: Momentum_Z > 2 = trend exhaustion risk (late-stage trend, parabolic moves).

---

## 27. Momentum Quality Score

**Formula:**
```
StockScore = 0.4 * Momentum_Z
           + 0.3 * TER
           + 0.2 * VolatilityExpansion
           + 0.1 * MomentumAcceleration
```

Where:
```
VolatilityExpansion = ATR20 / ATR50
MomentumAcceleration = M20 - M40 (20-day return minus 40-day return)
```

### Volatility Expansion

| Value  | Meaning        |
|--------|----------------|
| > 1.1  | strong move    |
| ~ 1    | normal         |
| < 0.9  | dying trend    |

Momentum works best when volatility expands.

### Momentum Acceleration

| Value    | Meaning              |
|----------|----------------------|
| positive | trend strengthening  |
| negative | trend slowing        |

**Buy Conditions (all must be true):**
```
0 < Momentum_Z < 2
TER > 0.5
VolatilityExpansion > 1
MomentumAcceleration > 0
MomentumScore > 0.8
```

---

## 28. Momentum Decay Filter

Momentum usually fails in a predictable way:
1. Momentum rises
2. Momentum peaks
3. Momentum slows (decay) <-- detect this
4. Reversal happens

### Basic Formula
```
MomentumDecay = M20 - M40
```

| Value    | Meaning                |
|----------|------------------------|
| positive | momentum strengthening |
| near 0   | momentum plateau       |
| negative | momentum weakening     |

### Example Calculation
```
Day0 price = 100, Day20 price = 120, Day40 price = 130
M20 = (130-120)/120 = 8%
M40 = (130-100)/100 = 30%
MomentumDecay = 8% - 30% = -22%
```
Meaning: momentum slowing significantly. Stock is late in the trend cycle.

### Normalized
```
MomentumDecay_Z = Zscore(MomentumDecay)
```

| Value   | Meaning             |
|---------|---------------------|
| > 0     | improving momentum  |
| 0 to -0.5 | mild decay       |
| < -0.5  | strong decay        |
| < -1    | trend collapse risk |

### Decay Exit Rules
```
MomentumDecay_Z < -0.5  -->  reduce position 50%
MomentumDecay_Z < -1    -->  exit position fully
```

### Decay Penalty in Score
```
DecayPenalty = max(0, -MomentumDecay_Z)
AdjustedStockScore = StockScore * (1 - 0.5 * DecayPenalty)
```

This automatically reduces score for decaying momentum stocks.

### Momentum Slope (Alternative)
```
MomentumSlope = Momentum_Z(t) - Momentum_Z(t-5)
```
If negative: decay starting.

---

## 29. Momentum Half-Life

Measures how long a momentum signal remains useful before losing predictive power.

### Concept
Momentum predictive power decays exponentially:
```
Correlation(t) = C0 * e^(-lambda*t)
```

Half-life = time when predictive power drops to 50%:
```
HalfLife = ln(2) / lambda
```

### Full Calculation Example

**Step 1:** Compute momentum signal = 20-day return.

**Step 2:** Measure correlation between momentum today and future returns at different lags:

| Lag      | Correlation |
|----------|-------------|
| 5 days   | 0.18        |
| 10 days  | 0.14        |
| 20 days  | 0.10        |
| 40 days  | 0.05        |

**Step 3:** Estimate decay rate using two points:
```
Correlation at 5 days = 0.18
Correlation at 20 days = 0.10

0.10 = 0.18 * e^(-lambda * 15)
0.10/0.18 = e^(-15*lambda)
0.555 = e^(-15*lambda)
ln(0.555) = -15*lambda
-0.588 = -15*lambda
lambda = 0.039
```

**Step 4:** Compute half-life:
```
HalfLife = ln(2) / 0.039
         = 0.693 / 0.039
         = 17.7 days
```

**Meaning:** Momentum signal loses half its predictive power after ~18 days.

### Signal Decay Over Time

| Signal Age | Predictive Power |
|------------|-----------------|
| 0 days     | 100%            |
| 18 days    | 50%             |
| 36 days    | 25%             |

### Implications for Strategy

| Rebalance | Effect           |
|-----------|------------------|
| 5 days    | too frequent     |
| 10 days   | good             |
| 20 days   | still acceptable |
| 40 days   | too slow         |

10-day rebalance fits well because signal is still strong at rebalance time.

### Half-Life by Market Cap

| Market Cap | Half-Life    |
|------------|-------------|
| Large cap  | 15-25 days  |
| Mid cap    | 20-35 days  |
| Small cap  | 30-50 days  |

Small caps trend longer but are noisier.
Implication: could rebalance large caps more frequently, small caps slower.

### Using Half-Life for Exits
```
Exit if:
  SignalAge > HalfLife
  AND
  MomentumDecay_Z < -0.5
```
This prevents holding aging trends.

---

## 30. Momentum Regime Switching

Switch between fast and slow momentum based on market conditions.

**Two signals:**
```
FastMomentum = 20-day return
SlowMomentum = 60-day return
```

### Trending Regime
**Condition:**
```
Eigen_Z < 1
Breadth > 0.55
TER > 0.6
```
Market has stable trends.
**Use:** Slow momentum (60-day), Rebalance = 20 days.

### Choppy Regime
**Condition:**
```
Eigen_Z > 1
Breadth < 0.5
TER < 0.5
```
Market unstable.
**Use:** Fast momentum (20-day), Rebalance = 10 days.

### Composite Momentum (Professional approach)
```
CompositeMomentum = 0.5 * 20-day + 0.3 * 60-day + 0.2 * 120-day
```
Often produces more stable portfolios.

---

# PART 6: RISK MANAGEMENT

---

## 31. Momentum Crash Protection Filter

Momentum crashes happen when:
1. Market reverses sharply after strong trend
2. Crowded trades unwind
3. Momentum leaders suddenly fall

### Three Warning Signals

**Signal 1 - Breadth Collapse:**
```
MomentumBreadth = Stocks with positive momentum / total stocks
```
Rule: If MomentumBreadth < 0.45, reduce equity exposure and small caps.

**Signal 2 - Correlation Spike:**
```
Eigen_Z > 1.5 --> cut momentum exposure, increase gold
```

**Signal 3 - Leader Momentum Collapse:**
```
LeaderMomentum = average momentum of top 20 momentum stocks
LeaderMomentumChange = Momentum_t - Momentum_t-10
```
Rule: If LeaderMomentumChange < -0.5, take profits and tighten stops.

### Crash Risk Score
```
CrashRisk = 0.4 * Eigen_Z
           + 0.3 * (1 - MomentumBreadth)
           + 0.3 * LeaderMomentumDecay
```

| Score  | Risk            |
|--------|-----------------|
| < 0.5  | safe            |
| 0.5-1  | caution         |
| > 1    | high crash risk |

### Allocation Adjustment

| Crash Risk | Equity |
|------------|--------|
| Low        | 100%   |
| Moderate   | 80%    |
| High       | 60%    |

Remaining goes to gold, silver, cash.

---

## 32. Stop Loss Adjustment

Stop loss tightens when crowding increases.

**Formula:**
```
StopLoss = BaseStop * (1 - Eigen_Z / 3)
```

**Example (BaseStop = 15%):**

| Eigen_Z | StopLoss |
|---------|----------|
| 0.5     | 12.5%    |
| 1.0     | 10.0%    |
| 1.5     | 7.5%     |

---

## 33. Profit Booking Rule

Triggered by crowding + momentum together.

**Formula:**
```
ProfitScore = Momentum_Z * Eigen_Z
```

If ProfitScore > 3: sell 30-50%.

**Example:**
```
Momentum_Z = 1.8, Eigen_Z = 1.5
ProfitScore = 2.7 --> close to trigger
```

---

# PART 7: BREADTH INDICATORS

---

## 34. Market Breadth

### Breadth Indicator 1: % Stocks Above 50DMA
```
Breadth50 = StocksAbove50DMA / TotalStocks
```

| Breadth | Market       |
|---------|--------------|
| > 60%   | strong       |
| 40-60%  | neutral      |
| < 40%   | weak         |

### Breadth Indicator 2: Momentum Breadth
```
MomentumBreadth = Stocks with Momentum_Z > 0 / Total stocks
```

| Value  | Meaning         |
|--------|-----------------|
| > 55%  | healthy         |
| 45-55% | neutral         |
| < 45%  | narrow rally    |

### Breadth Indicator 3: Advance/Decline Ratio
```
ADR = Advancing stocks / Declining stocks
```

| ADR  | Market   |
|------|----------|
| > 1.5| strong   |
| 1-1.5| moderate |
| < 1  | weak     |

### Combined Breadth Score
```
BreadthScore = 0.4 * Breadth50 + 0.4 * MomentumBreadth + 0.2 * ADR_normalized
```

| Score  | Market |
|--------|--------|
| > 0.6  | strong |
| 0.45-0.6 | moderate |
| < 0.45 | weak   |

---

## 35. Momentum Diffusion Indicator

Measures how widely momentum is spreading across the market.

**Formula:**
```
MomentumDiffusion = Stocks with 20d return > 0 / Total stocks
```

**Example:**
```
320 stocks positive out of 500
Diffusion = 320/500 = 0.64
```

| Diffusion | Market              |
|-----------|---------------------|
| > 0.6     | strong momentum     |
| 0.45-0.6  | neutral             |
| < 0.45    | weak momentum       |

**Best momentum environment (all conditions met):**
```
Eigen_Z < 1
RotationStrength < 1
TER > 0.6
MomentumDiffusion > 0.6
```
This combination means: broad healthy trend. Perfect for 10-day rebalance.

---

## 36. Breadth Exhaustion Signal

Momentum rallies end when breadth weakens while index rises.

**Warning condition:**
```
Nifty making new highs
BUT
Breadth50 falling
```

Signal: Momentum Exhaustion
Action: Take partial profits, reduce small caps.

---

# PART 8: COMPLETE PORTFOLIO ALLOCATION FORMULAS

---

## 37. All Variables Summary

### Market Structure
```
Eigen_Z          = Zscore(lambda_1)
RotationStrength = sum(|Rotation_i|), normalized
TER              = net movement / total movement
```

### Breadth
```
MarketBreadth    = stocks with positive momentum / total
LargeBreadth     = same for large cap bucket
MidBreadth       = same for mid cap bucket
SmallBreadth     = same for small cap bucket
SectorBreadth    = same per sector
```

### Momentum
```
Momentum_Z       = Zscore(20-day return)
MomentumScore    = composite stock score
MomentumDecay_Z  = Zscore(M20 - M40)
```

---

## 38. Complete Scoring Model

### Score 1: Market Score
```
MarketScore = 0.35*(1-Eigen_Z_norm) + 0.25*TER_norm + 0.25*MomentumBreadth + 0.15*(1-RotationStrength_norm)
```

### Score 2: Equity Allocation
```
EquityWeight = 0.4 + 0.6 * MarketScore
```

### Score 3: Market Cap Score
```
CapScore_i = 0.7 * Breadth_i + 0.3 * Momentum_i
CapWeight_i = CapScore_i / sum(CapScore)
```

### Score 4: Sector Score
```
SectorScore = 0.4 * SectorMomentum_Z + 0.4 * SectorBreadth + 0.2 * SectorRotation_Z
SectorWeight_i = SectorScore_i / sum(SectorScore)
```

### Score 5: Stock Score
```
StockScore = 0.4*Momentum_Z + 0.3*TER + 0.2*VolatilityExpansion + 0.1*MomentumAcceleration
```

### Score 6: Decay Penalty
```
DecayPenalty = max(0, -MomentumDecay_Z)
AdjustedStockScore = StockScore * (1 - 0.5 * DecayPenalty)
```

### Score 7: Stock Weight
```
StockWeight = AdjustedStockScore / sum(AdjustedStockScore)
```

---

## 39. Final Portfolio Weight Formula

```
FinalWeight = EquityWeight * CapWeight * SectorWeight * StockWeight
```

---

## 40. Complete Worked Example

### Step 1: Market Indicators
```
Eigen_Z = 0.65
RotationStrength_Z = 0.55
TER = 0.72
MomentumBreadth = 0.62
```

### Step 2: MarketScore
```
MarketScore = 0.35*(1-0.65) + 0.25*0.72 + 0.25*0.62 + 0.15*(1-0.55)
            = 0.35*0.35 + 0.25*0.72 + 0.25*0.62 + 0.15*0.45
            = 0.1225 + 0.18 + 0.155 + 0.0675
            = 0.525
```

### Step 3: Equity Allocation
```
EquityWeight = 0.4 + 0.6 * 0.525 = 0.715 = 71.5%
Gold/Silver = 28.5%
```

### Step 4: Market Cap Allocation
Breadth data:

| Category | Breadth | CapScore (0.7*B + 0.3*M) |
|----------|---------|--------------------------|
| Large    | 0.68    | 0.68 (using breadth only)|
| Mid      | 0.55    | 0.55                     |
| Small    | 0.37    | 0.37                     |

Sum = 1.60

| Category | CapWeight |
|----------|-----------|
| Large    | 42.5%     |
| Mid      | 34.4%     |
| Small    | 23.1%     |

### Step 5: Sector Allocation

| Sector  | Mom_Z | Breadth | Rot_Z | Score                          |
|---------|-------|---------|-------|--------------------------------|
| Banks   | 1.5   | 0.75    | 0.8   | 0.4*1.5+0.4*0.75+0.2*0.8=1.06 |
| Energy  | 1.2   | 0.72    | 1.1   | 0.4*1.2+0.4*0.72+0.2*1.1=0.99 |
| Auto    | 0.9   | 0.61    | 0.5   | 0.4*0.9+0.4*0.61+0.2*0.5=0.70 |
| IT      | 0.6   | 0.48    | 0.3   | 0.4*0.6+0.4*0.48+0.2*0.3=0.49 |

Sum = 3.24

| Sector  | Weight |
|---------|--------|
| Banks   | 33%    |
| Energy  | 31%    |
| Auto    | 22%    |
| IT      | 15%    |

### Step 6: Stock Selection (within Banking sector, Large cap)

| Stock     | Mom_Z | TER  | VolExp | MomAccel | Score                                  |
|-----------|-------|------|--------|----------|----------------------------------------|
| HDFC Bank | 1.6   | 0.72 | 1.15   | 0.08     | 0.4*1.6+0.3*0.72+0.2*1.15+0.1*0.08=1.10|
| ICICI     | 1.3   | 0.68 | 1.10   | 0.05     | 0.4*1.3+0.3*0.68+0.2*1.10+0.1*0.05=0.95|
| SBI       | 1.1   | 0.55 | 0.95   | -0.02    | 0.4*1.1+0.3*0.55+0.2*0.95+0.1*(-0.02)=0.79|

Check decay penalty for each:
- HDFC: MomentumDecay_Z = 0.2 (positive, no penalty). AdjustedScore = 1.10
- ICICI: MomentumDecay_Z = -0.3 (mild, no penalty since > -0.5). AdjustedScore = 0.95
- SBI: MomentumDecay_Z = -0.6 (penalty = 0.6). AdjustedScore = 0.79 * (1 - 0.5*0.6) = 0.79 * 0.7 = 0.55

Sum adjusted = 1.10 + 0.95 + 0.55 = 2.60

| Stock     | StockWeight |
|-----------|-------------|
| HDFC Bank | 42%         |
| ICICI     | 37%         |
| SBI       | 21%         |

### Step 7: Final Position Weight for HDFC Bank

```
FinalWeight = EquityWeight * CapWeight * SectorWeight * StockWeight
            = 0.715 * 0.425 * 0.33 * 0.42
            = 0.042 = 4.2% of total portfolio
```

### Step 8: Stop Loss for this position
```
StopLoss = 15% * (1 - 0.65/3) = 15% * 0.783 = 11.7%
```

---

## 41. Rebalance Procedure (Every 10 Days)

```
Step 1:  Calculate eigen metrics (Eigen_Z, Spread_Z, Accel_Z)
Step 2:  Calculate RotationStrength
Step 3:  Compute MarketScore
Step 4:  Determine equity vs gold/silver allocation
Step 5:  Compute breadth by market cap
Step 6:  Allocate large/mid/small
Step 7:  Compute sector breadth and momentum
Step 8:  Allocate sector weights
Step 9:  Compute stock momentum scores
Step 10: Apply momentum decay penalty
Step 11: Check crash protection (CrashRisk score)
Step 12: Allocate portfolio
```

---

## 42. Eigen Layer - Complete Calculation Pipeline

For the eigen signals, the daily pipeline is:

```
Step 1:  Collect price data
Step 2:  Compute log returns
Step 3:  Compute volatility-adjusted returns (return / rolling 20d std)
Step 4:  Build 60-day rolling correlation matrix
Step 5:  Compute eigenvalues
Step 6:  Apply RMT filtering (keep only lambda > lambda_max)
Step 7:  Compute Eigen_Z = Zscore(lambda_1)
Step 8:  Compute Spread = lambda_1 - lambda_2, then Spread_Z
Step 9:  Compute Velocity = lambda_1(t) - lambda_1(t-1)
Step 10: Compute Acceleration = Velocity(t) - Velocity(t-1), then Accel_Z
Step 11: Compute eigenvector of lambda_1
Step 12: Compute Centrality = |eigenvector weight|
Step 13: Compute Rotation = eigenvector(t) - eigenvector(t-k)
Step 14: Compute RotationStrength = sum(|Rotation_i|)
Step 15: Compute Crowding = Eigen_Z + Spread_Z + Accel_Z
```

---

## 43. Quick Reference Tables

### When to Increase Exposure
```
Eigen_Z < 1
RotationStrength < 1
TER > 0.6
MomentumBreadth > 0.6
MomentumDiffusion > 0.6
```
All conditions = broad healthy trend. Full equity exposure.

### When to Reduce Exposure
```
Eigen_Z > 1.5
MomentumBreadth < 0.45
LeaderMomentumChange < -0.5
```
Any condition = reduce equity, increase gold.

### When to Avoid Small Caps
```
Eigen_Z > 1.5
SmallBreadth < 0.35
RotationStrength > 1.5
```

### When to Book Profits
```
Momentum_Z > 1.8 AND Eigen_Z > 1.5
ProfitScore (= Momentum_Z * Eigen_Z) > 3
```
Action: sell 30-50%.

### When to Tighten Stop Loss
```
StopLoss = BaseStop * (1 - Eigen_Z/3)
```

### When NOT to Buy a Stock
```
Momentum_Z > 2 (parabolic)
Momentum_Z < 0 (no trend)
MomentumDecay_Z < -0.5 (decaying)
TER < 0.5 (choppy)
MomentumAcceleration < 0 (slowing)
```

---

## 44. Gold/Silver Allocation Logic

Gold and silver act as momentum crash hedge.

**General rule:** As RiskScore increases, shift capital from equities to gold/silver.

**Gold vs Silver split:**
```
GoldWeight = (0.6 + 0.2 * Eigen_Z) * (1 - EquityWeight)
SilverWeight = remaining non-equity
```

Higher Eigen_Z = more Gold (safety asset).
Lower Eigen_Z = more Silver (industrial/cyclical metal).

---

## 45. Momentum Lifecycle (Complete)

| Stage        | Momentum_Z | Decay    | Action              |
|-------------|-----------|----------|---------------------|
| Early trend  | 0.8       | positive | Buy, full position  |
| Strong trend | 1.5       | positive | Hold, add if room   |
| Peak trend   | 2.0       | zero     | Do NOT buy new      |
| Decay phase  | 1.8       | negative | Tighten stop, reduce|
| Reversal     | 0.5       | very neg | Exit fully          |

The decay filter exits during decay phase, before reversal.

---

## 46. System Philosophy

This strategy combines four types of signals:

| Layer               | Signal             | What it measures         |
|---------------------|--------------------|--------------------------|
| Market structure    | Eigen_Z            | Correlation/crowding     |
| Market participation| Breadth            | How many stocks trend    |
| Sector leadership   | Sector momentum    | Where money flows        |
| Stock selection     | Momentum score     | Individual stock quality |

Most retail momentum systems only use stock momentum.
This framework adds macro structure and breadth filters, which greatly improves stability.

The system is essentially:
```
Market regime score
+ Breadth participation
+ Sector leadership
+ Stock momentum quality
```

This is similar to how systematic momentum funds structure their models.
