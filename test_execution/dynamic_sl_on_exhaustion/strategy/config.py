from datetime import date

config = {
    "s3_bucket": "your-s3-bucket",
    # "S3_SOURCE_FILE_PATH": "userwise/strategy/shubham/dynamic_sl_on_exhaustion/index/",
    "S3_SOURCE_FILE_PATH": "userwise/strategy/shubham/dynamic_sl_on_exhaustion/etf/",
    "S3_ROLLING_CORRELATION_FILE_PATH": "userwise/strategy/shubham/dynamic_sl_on_exhaustion/aux/rolling_correlation_eigenvalue.csv",
    "S3_PAIR_CORRELATION_FILE_PATH": "userwise/strategy/shubham/dynamic_sl_on_exhaustion/aux/pairwise_correlation.csv",
    "S3_AUX_FILE_PATH": "userwise/strategy/shubham/dynamic_sl_on_exhaustion/aux/",
    # "SYMBOL_REFERANCE_FILE": "index_list.csv",
    "SYMBOL_REFERANCE_FILE": "../etf_list.csv",
    "initial_capital": 10000000,
    "n_index": 10,
    "rebalance_days": 45,
    "stop_loss_pct": 0.15,
    "use_fixed_stop": False,
    "use_trailing_stop": False,
    "trailing_stop_pct": 0.15,
    "partial_exit_on_fixed_stop": False,
    "partial_exit_on_trailing_stop": True,
    "fixed_stop_exit_pct": 1,
    "trailing_stop_exit_pct": 1,
    "cash_reserve_pct": 0.00,
    "vol_guard_deploy_pct": 0.70,
    "slippage_pct": 0.0025,
    "start_date": "2018-01-01",
    "end_date": date.today().strftime("%Y-%m-%d"),
    "n_realloc_targets": 7,       # after any exit, distribute freed cash across top N stocks
    "min_realloc_candidates": 3,   # if fewer than this many stocks pass realloc filters, keep cash instead
    "max_realloc_weight": 0.40,    # cap max weight per stock in realloc to 25%, excess redistributed to others
    "portfolio_trailing_stop_pct": 0.80,
    "portfolio_stop_sell_pct": 1.0,
    # Exhaustion-based dynamic stop loss
    "use_exhaustion_exit": True,
    "exhaustion_threshold": 2.0,       # activate when exhaustion_score > this
    "exhaustion_seg_a_pct": 0.20,      # sell 20% of position when close < MA10
    "exhaustion_seg_b_pct": 0.20,      # sell 20% of position when close < MA25
    # remaining 60% exits when close < supertrend(22,4) via existing supertrend exit
    # Range consolidation filter (applied before ranking)
    "use_range_filter": True,
    "range_filter_column": "range_con_31",   # change to "range_con_52" etc. to test
    "realloc_corr_threshold": 0.5,    # only reallocate to stocks with correlation < this to exited stock
    "min_invested_pct": 1.0,          # skip buying if allocated weight is below this % of portfolio
    "strategy_name": "Allocation on the base of Final Allocation",
}
