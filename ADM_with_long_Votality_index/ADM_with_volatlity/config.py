config = {
    "s3_bucket": "your-s3-bucket",
    # "S3_SOURCE_FILE_PATH": "userwise/strategy/shubham/ADM_with_long_votality_index/index/",
    "S3_SOURCE_FILE_PATH": "userwise/strategy/shubham/ADM_with_long_votality_index/etf/",
    "S3_SOURCE_FILE_PATH_EQ": "userwise/strategy/shubham/ADM_with_long_votality_index/eq/",
    "S3_PREFIX_CONSTITUENT": "userwise/strategy/shubham/constituent/",
    "CONSTITUENT_SYMBOL_COL_EQ": "Symbol",
    "CONSTITUENT_SYMBOL_COL_ETF": "index_name",
    "n_eq_per_etf": 5,

    # "SYMBOL_REFERANCE_FILE": "index_list.csv",
    "SYMBOL_REFERANCE_FILE": "etf_list.csv",
    "initial_capital": 10000000,
    "n_index": 10,
    "rebalance_days": 30,
    "stop_loss_pct": 0.15,
    "use_fixed_stop": True,
    "use_trailing_stop": True,
    "trailing_stop_pct": 0.15,
    "partial_exit_on_fixed_stop": False,
    "partial_exit_on_trailing_stop": True,
    "fixed_stop_exit_pct": 1,
    "trailing_stop_exit_pct": 1,
    "profit_take_pct": 0.30,
    "profit_take_sell_pct": 0.30,
    "cash_reserve_pct": 0.00,
    "vol_guard_deploy_pct": 0.70,
    "slippage_pct": 0.005,
    "start_date": "2018-01-01",
    "end_date": "2026-02-26",
    "n_realloc_targets": 3,       # after any exit, distribute freed cash across top N stocks
    "min_realloc_candidates": 3,   # if fewer than this many stocks pass realloc filters, keep cash instead
    "max_realloc_weight": 0.40,    # cap max weight per stock in realloc to 25%, excess redistributed to others
    "range_con_col": "range_con_31",   # column name for range condition filter (change to range_con_52 to test)
    "portfolio_trailing_stop_pct": 0.80,
    "portfolio_stop_sell_pct": 1.0,
    "strategy_name": "Allocation on the base of Inverse Volatility",
}
