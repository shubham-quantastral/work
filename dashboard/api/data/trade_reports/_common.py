"""
Shared validation helpers for the Trade Reports views (closed_trades.py,
holding_period.py, period_pnl.py). All three validate the same
account_id/logic_id/date-range shape against the MongoDB-backed Account
Holders / Logics universe before hitting S3, so that logic lives here once.
"""

import pandas as pd
from rest_framework import status
from rest_framework.response import Response

from services import mongo_service
from services.mongo_service import MongoNotConfiguredError

MAX_TRADE_LIFECYCLE_RANGE_DAYS = 180


def validate_date_range(from_date: str, to_date: str, max_days: int | None = None):
    """Returns an error Response if from_date/to_date are invalid, else None."""
    for label, date_str in (("from_date", from_date), ("to_date", to_date)):
        if len(date_str) != 8 or not date_str.isdigit():
            return Response(
                {"error": f"{label} must be in YYYYMMDD format (e.g., 20260130)"},
                status=status.HTTP_400_BAD_REQUEST,
            )
    if from_date > to_date:
        return Response(
            {"error": "from_date must not be after to_date"},
            status=status.HTTP_400_BAD_REQUEST,
        )
    if max_days is not None:
        range_days = (
            pd.to_datetime(to_date, format="%Y%m%d") - pd.to_datetime(from_date, format="%Y%m%d")
        ).days
        if range_days > max_days:
            return Response(
                {"error": f"Date range too wide — max {max_days} days per request."},
                status=status.HTTP_400_BAD_REQUEST,
            )
    return None


def resolve_holder_and_logic(account_id: str, logic_id: str):
    """
    Looks up the Account Holder and Logic (MongoDB-backed) for a report
    request. Returns (holder, logic, error_response) — on failure holder
    and/or logic are None and error_response is a ready-to-return Response.
    """
    try:
        holders = mongo_service.list_account_holders()
        logics = mongo_service.list_logics()
    except MongoNotConfiguredError as e:
        return None, None, Response({"error": str(e)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)

    holder = next((h for h in holders if h["account_id"] == account_id), None)
    if holder is None:
        return None, None, Response(
            {"error": f"Account '{account_id}' not found in Account Holders."},
            status=status.HTTP_404_NOT_FOUND,
        )

    logic = next(
        (l for l in logics if l.get("logic_id") == logic_id and account_id in (l.get("account_ids") or [])),
        None,
    )
    if logic is None:
        return holder, None, Response(
            {"error": f"Logic '{logic_id}' not found (or not mapped to account '{account_id}')."},
            status=status.HTTP_404_NOT_FOUND,
        )

    return holder, logic, None
