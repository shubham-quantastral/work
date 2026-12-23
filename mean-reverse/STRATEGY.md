**Mean Reversion + Momentum Backtest Strategy**  
**Overview**  
Hourly (1H) timeframe backtest on NSE stocks using a dual-bucket approach — Mean Reversion and Momentum — with volatility-based position sizing and ATR-based risk management.  
![](data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAnEAAAACCAYAAAA3pIp+AAAABmJLR0QA/wD/AP+gvaeTAAAACXBIWXMAAA7EAAAOxAGVKw4bAAAAMUlEQVR4nO3WAQkAIBAEsBPMYs4PZhMDWMAA5njYUmxU1UqyAwBAF2cmeZE4AIBO7gentgXapSWpbgAAAABJRU5ErkJggg==)  
**Capital & Timeline**  
- **Initial Capital**: 1,00,00,000 (1 Crore)  
- **Start Date**: 01-01-2023  
- **Timeframe**: 1 Hour (resampled from 5-minute data)  
- **Market Hours**: 9:15 AM to 3:30 PM IST  
- **Universe**: Nifty stock universe (~751 stocks)  
![](data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAnEAAAACCAYAAAA3pIp+AAAABmJLR0QA/wD/AP+gvaeTAAAACXBIWXMAAA7EAAAOxAGVKw4bAAAANUlEQVR4nO3OMQ2AABAAsSNBCUpfEJ5YGBDBgAU2QtIq6DIzW7UHAMBfHGt1V+fXEwAAXrseHDYF+yOk59sAAAAASUVORK5CYII=)  
**Data Pipeline (**main_1h.py **)**  
1. Download 5-minute OHLCV parquet files per stock from S3  
2. Resample to 1-hour bars (aligned to 9:15, 10:15, ... 15:15)  
3. Calculate indicators:  
- **200MA** — 200-period Moving Average of close  
- **50MA** — 50-period Moving Average of close  
- **RSI_21** — RSI with 21-period  //== rsi of moving average  
- **RSI_200MA** — 200-period Moving Average of RSI_21  
- **RSI_50MA** — 50-period Moving Average of RSI_21  
- **ATR_14** — Average True Range (14-period)  
- **VOL_10H** — 10-hour rolling volatility (std of % returns)  
- **DIST_CLOSE_200MA** — % distance between close and 200MA  
- **RSI_200MA_SLOPE** — Rate of change of RSI_200MA (diff)  
4. Save each stock as CSV in stock_data_1h/  
![](data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAnEAAAACCAYAAAA3pIp+AAAABmJLR0QA/wD/AP+gvaeTAAAACXBIWXMAAA7EAAAOxAGVKw4bAAAANUlEQVR4nO3OMQ2AABAAsSNhQAQ60PcrIhnxgQU2QtIq6DIze3UGAMBf3Gu1VcfXEwAAXrseS14EKxPCORkAAAAASUVORK5CYII=)  
**Bucket 1 — Mean Reversion (50% Capital)**  
**Condition**  
200MA < close < 50MA  
   
Stock is above long-term support (200MA) but below short-term average (50MA) — pullback zone.  
**Filters**  
- 10 < RSI_200MA < 30 — RSI is in oversold zone on long-term basis  
- RSI_200MA_SLOPE >= 10 — RSI is recovering (slope turning up)  
 //  RSI should be greater than its MA  
**Ranking**  
- Sort by DIST_CLOSE_200MA ascending (A to Z)  
- Stocks closest to 200MA get priority (higher mean reversion potential)  
![](data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAnEAAAACCAYAAAA3pIp+AAAABmJLR0QA/wD/AP+gvaeTAAAACXBIWXMAAA7EAAAOxAGVKw4bAAAANklEQVR4nO3OMQ2AABAAsSNBCkLfFR7wwIgHRiywEZJWQZeZ2ao9AAD+4lyruzq+ngAA8Nr1AOIEBeX8aGZPAAAAAElFTkSuQmCC)  
**Bucket 2 — Momentum (50% Capital)**  
**Condition**  
200MA < 50MA < close  
   
Stock is in strong uptrend — close above both MAs, and 50MA above 200MA.  
**Filters**  
- 30 < RSI_200MA < 75 — Not overbought, healthy momentum  
- RSI slope should be positive. ///===  
 RSI should be greater than its MA  
**Ranking**  
- Sort by RSI_200MA ascending (lower RSI gets priority — more room to run)  
![](data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAnEAAAACCAYAAAA3pIp+AAAABmJLR0QA/wD/AP+gvaeTAAAACXBIWXMAAA7EAAAOxAGVKw4bAAAANElEQVR4nO3OQQmAUBBAwSd8bOHVnBvBkAaxgjcRZhLMNjNHdQUAwF/cq9qr8+sJAACvrQctgQNH4A++9QAAAABJRU5ErkJggg==)  
**Stock Selection**  
- Stocks from both buckets are combined  
- Deduplicated (if a stock appears in both, Bucket 1 gets priority)  
- **Top 10 stocks** are selected overall  
![](data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAnEAAAACCAYAAAA3pIp+AAAABmJLR0QA/wD/AP+gvaeTAAAACXBIWXMAAA7EAAAOxAGVKw4bAAAANUlEQVR4nO3OQQmAABRAsSd4NIGhrOTvaQBrWMGbCFuCLTOzV2cAAPzFvVZbdXw9AQDgtesBhYQEO+64Y8AAAAAASUVORK5CYII=)  
**Capital Allocation (Inverse Volatility)**  
- **50% capital** allocated to Bucket 1 stocks  
- **50% capital** allocated to Bucket 2 stocks  
- If one bucket has no stocks, full capital goes to the other bucket  
- Within each bucket, allocation is **inverse of VOL_10H**:  
- Higher volatility stock → Lower capital allocation  
- Lower volatility stock → Higher capital allocation  
- Formula: weight = (1/VOL_10H) / sum(1/VOL_10H)  
![](data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAnEAAAACCAYAAAA3pIp+AAAABmJLR0QA/wD/AP+gvaeTAAAACXBIWXMAAA7EAAAOxAGVKw4bAAAANklEQVR4nO3OYQ1AABSAwc8mi5wvlAB6CKCAACr4Z7a7BLfMzFYdAQDwF+da3dX+9QQAgNeuB6fWBdZMUxZ2AAAAAElFTkSuQmCC)  
**Risk Management**  
**Target**  
Target Price = Entry Price + (3 x ATR_14)  
   
**Stoploss**  
Stoploss Price = Entry Price - (1.5 x ATR_14)  
   
**Risk-Reward Ratio**  
- **1:2** (risking 1.5x ATR to gain 3x ATR)  
![](data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAnEAAAACCAYAAAA3pIp+AAAABmJLR0QA/wD/AP+gvaeTAAAACXBIWXMAAA7EAAAOxAGVKw4bAAAAM0lEQVR4nO3KsQ0AIRAEsUW6Qij1KvnevhMSYmKQ7GiCGd09k3wBAOAVf+2o4wYAwE1qAdYuAy151mgcAAAAAElFTkSuQmCC)  
**Rebalancing**  
- **Every 10 trading days** at market open (9:15 AM)  
- On rebalance day:  
1. Close ALL existing positions at current price  
2. Re-screen stocks using latest indicator values  
3. Re-allocate capital to new top 10 stocks  
- Between rebalances: only target/stoploss exits happen  
- Capital from SL/Target exits **stays in cash** until next rebalance  
![](data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAnEAAAACCAYAAAA3pIp+AAAABmJLR0QA/wD/AP+gvaeTAAAACXBIWXMAAA7EAAAOxAGVKw4bAAAANUlEQVR4nO3OQQmAABRAsSd4NIGBzPXBmAawhhW8ibAl2DIze3UGAMBf3Gu1VcfXEwAAXrsehaQEN+8fLHEAAAAASUVORK5CYII=)  
**Slippage**  
- **0.25%** applied on every transaction  
- Buy: price x 1.0025 (pay more)  
- Sell: price x 0.9975 (receive less)  
![](data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAnEAAAACCAYAAAA3pIp+AAAABmJLR0QA/wD/AP+gvaeTAAAACXBIWXMAAA7EAAAOxAGVKw4bAAAANklEQVR4nO3OQQmAABRAsScYxpg/i2XMYARvRrCCNxG2BFtmZquOAAD4i3Ot7mr/egIAwGvXA22YBcnkstSpAAAAAElFTkSuQmCC)  
**Reports Generated (**backtest_reports/ **)**  
**CSV Files**  
| | |  
|-|-|  
| **File** | **Description** |   
| summary.csv | All performance metrics |   
| trade_log.csv | Every trade with entry/exit/PnL |   
| equity_curve.csv | Hourly equity tracking |   
| rebalance_log.csv | What happened at each rebalance |   
| bucket_stats.csv | Per-bucket performance |   
| exit_reason_stats.csv | TARGET vs STOPLOSS vs REBALANCE |   
| monthly_returns.csv | Monthly return percentages |   
   
**PDF Report (**backtest_report.pdf **) — 10 Pages**  
1. Summary table (all metrics)  
2. Equity curve + drawdown chart  
3. Monthly returns heatmap  
4. PnL distribution + exit reason breakdown  
5. Cumulative PnL by bucket + total PnL comparison  
6. Win rate pie chart + avg win vs loss  
7. Rolling 30-day Sharpe ratio  
8. Top 10 winners & losers table  
9. Number of open positions over time  
10. Cash vs deployed capital (stacked area)  
**Log File**  
- backtest.log — Detailed debug log with every trade entry/exit  
![](data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAnEAAAACCAYAAAA3pIp+AAAABmJLR0QA/wD/AP+gvaeTAAAACXBIWXMAAA7EAAAOxAGVKw4bAAAANUlEQVR4nO3OsQ1AABRAwSdRaPXGMOCv7WkPK+hEcjfBLTNzVFcAAPzFvVZbdX49AQDgtf0BSpoDXv5TGXgAAAAASUVORK5CYII=)  
**Config Parameters (**config.py **)**  
| | | |  
|-|-|-|  
| **Parameter** | **Value** | **Description** |   
| INITIAL_CAPITAL | 1,00,00,000 | Starting capital |   
| BACKTEST_START | 2023-01-01 | Backtest start date |   
| TOP_STOCKS | 10 | Max stocks to hold |   
| REBALANCE_DAYS | 10 | Rebalance every N trading days |   
| BUCKET1_CAPITAL_PCT | 0.50 | 50% to mean reversion |   
| BUCKET1_RSI200_MIN | 10 | RSI_200MA lower bound |   
| BUCKET1_RSI200_MAX | 30 | RSI_200MA upper bound |   
| BUCKET1_RSI200_SLOPE_MIN | 10 | Min slope for recovery |   
| BUCKET2_CAPITAL_PCT | 0.50 | 50% to momentum |   
| BUCKET2_RSI200_MIN | 30 | RSI_200MA lower bound |   
| BUCKET2_RSI200_MAX | 75 | RSI_200MA upper bound |   
| TARGET_ATR_MULTIPLE | 3.0 | Target = 3x ATR |   
| STOPLOSS_ATR_MULTIPLE | 1.5 | Stoploss = 1.5x ATR |   
| SLIPPAGE_PCT | 0.0025 | 0.25% slippage |   
   
