"""
Feature Registry — the single source of truth for all data features.

To add a new feature:
  1. Add an entry to FEATURE_REGISTRY below
  2. If custom processing is needed, add a processor in processors.py
  3. Add a FeaturePermission row for each user who should access it
  4. Done — no view/url changes required

Each entry maps:
  - label:               Human-readable name (for frontend/admin)
  - s3_source:           "reports" or "raw" (determines S3 prefix)
  - file_pattern:        Python format string with {broker}, {account}, {date}
  - processor:           Name of function in processors.py to apply
  - supports_aggregation: Whether this feature can combine data across accounts
  - aggregation_columns:  Which numeric columns to sum when aggregating
  - description:         Short description shown in admin/docs
"""

FEATURE_REGISTRY = {
    # ------------------------------------------------------------------
    #  Reports-based features (derived / processed data)
    #
    #  NOTE: daily_report_sw is no longer exposed as a sidebar feature — it
    #  is kept here because the Trade Reports endpoints (data/trade_reports/)
    #  and pnl_service fetch it internally via features.registry.get_feature().
    # ------------------------------------------------------------------
    "daily_report_sw": {
        "label": "Daily Report (Strategy-wise)",
        "s3_source": "reports",
        "file_pattern": "{broker}_{account}_dailyreport_sw_{date}.csv",
        "processor": "passthrough",
        "supports_aggregation": True,
        "aggregation_columns": [
            "realized_pnl",
            "unrealized_pnl",
            "total_pnl",
        ],
        "description": "Strategy-wise daily breakdown with PnL and portfolio %",
    },
    # ------------------------------------------------------------------
    #  Raw data features
    #
    #  NOTE: these are no longer exposed as sidebar features — they are kept
    #  because pnl_service / trade_lifecycle_service fetch them internally
    #  via features.registry.get_feature().
    # ------------------------------------------------------------------
    "positions": {
        "label": "Positions",
        "s3_source": "raw",
        "file_pattern": "customer_accounts_positions/{broker}|{account}_positions_{date}",
        "processor": "passthrough",
        "supports_aggregation": False,
        "aggregation_columns": [],
        "description": "Open positions (F&O and equity)",
    },
    "holdings": {
        "label": "Holdings",
        "s3_source": "raw",
        "file_pattern": "customer_accounts_holding/{broker}|{account}_holding_{date}",
        "processor": "passthrough",
        "supports_aggregation": False,
        "aggregation_columns": [],
        "description": "Long-term equity holdings",
    },
    "balance": {
        "label": "Balance",
        "s3_source": "raw",
        "file_pattern": "customer_accounts_balance/{broker}|{account}_balance_{date}",
        "processor": "passthrough",
        "supports_aggregation": False,
        "aggregation_columns": [],
        "description": "Funds/margin snapshot (opening_balance, cash, ...)",
    },
    "orders": {
        "label": "Orders",
        "s3_source": "raw",
        "file_pattern": "customer_accounts_orders/{broker}|{account}_orders_{date}",
        "processor": "passthrough",
        "supports_aggregation": False,
        "aggregation_columns": [],
        "description": "Order book for the day",
    },
    # ------------------------------------------------------------------
    #  Account-wise PnL — combines holdings/orders/positions, split by logic
    # ------------------------------------------------------------------
    "pnl_account_wise": {
        "label": "PnL (Account & Logic-wise)",
        "s3_source": "raw",
        "file_pattern": "",          # unused — combines holdings/orders/positions in pnl_service
        "processor": "passthrough",
        "supports_aggregation": False,
        "aggregation_columns": [],
        "description": "Per-account PnL and order/position info, broken down by logic",
    },
}


def get_feature(feature_key: str) -> dict | None:
    """Look up a feature config by key. Returns None if not found."""
    return FEATURE_REGISTRY.get(feature_key)


def list_features() -> list[dict]:
    """Return all features with their keys and labels (for frontend sidebar)."""
    return [
        {"key": k, "label": v["label"], "description": v["description"]}
        for k, v in FEATURE_REGISTRY.items()
    ]
