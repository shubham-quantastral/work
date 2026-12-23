"""
Cash & Holdings — per-client cash balance and holdings value on one date,
for every Zerodha account in the Account Holders table (other brokers to
follow).

  * Cash    — `opening_balance` row, `available` column of
              customer_accounts_balance/{broker}|{account}_balance_{date}
  * Holding — sum(opening_quantity * close_price) over
              customer_accounts_holding/{broker}|{account}_holding_{date}

A missing file is reported per client in `remarks` rather than failing the
whole request.
"""

import logging
from concurrent.futures import ThreadPoolExecutor

import pandas as pd
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import HasAccountPnlAccess
from services import mongo_service
from services.mongo_service import MongoNotConfiguredError
from services.s3_service import S3DataService

logger = logging.getLogger(__name__)

SUPPORTED_BROKERS = ("zerodha",)


def _cash_from_balance(df: pd.DataFrame | None) -> float | None:
    if df is None or "opening_balance" not in df.index or "available" not in df.columns:
        return None
    value = pd.to_numeric(df.loc["opening_balance", "available"], errors="coerce")
    return None if pd.isna(value) else float(value)


def _holding_amount(df: pd.DataFrame | None) -> float | None:
    if df is None or not {"opening_quantity", "close_price"} <= set(df.columns):
        return None
    qty = pd.to_numeric(df["opening_quantity"], errors="coerce").fillna(0.0)
    price = pd.to_numeric(df["close_price"], errors="coerce").fillna(0.0)
    return float((qty * price).sum())


def _client_row(svc: S3DataService, holder: dict, date_str: str) -> dict:
    account_id = holder["account_id"]
    broker = holder["broker"]
    balance_df = svc.fetch_raw_for_account("balance", account_id, date_str, broker, index_col=0)
    holding_df = svc.fetch_raw_for_account("holdings", account_id, date_str, broker)

    remarks = []
    if balance_df is None:
        remarks.append("Balance file not present")
    elif _cash_from_balance(balance_df) is None:
        remarks.append("opening_balance/available not found in balance file")
    if holding_df is None:
        remarks.append("Holding file not present")
    elif _holding_amount(holding_df) is None:
        remarks.append("opening_quantity/close_price not found in holding file")

    return {
        "account_id": account_id,
        "account_holder_name": holder.get("account_holder_name"),
        "broker": broker,
        "cash": _cash_from_balance(balance_df),
        "holding_amount": _holding_amount(holding_df),
        "remarks": "; ".join(remarks),
        "balance_file_present": balance_df is not None,
        "holding_file_present": holding_df is not None,
    }


class CashHoldingsView(APIView):
    """
    GET /api/data/trade-reports/cash-holdings/{date}/

    One row per Zerodha account holder with cash and holding amount on
    `date` (YYYYMMDD).
    """

    permission_classes = [IsAuthenticated, HasAccountPnlAccess]

    def get(self, request, date):
        if len(date) != 8 or not date.isdigit():
            return Response(
                {"error": "date must be in YYYYMMDD format (e.g., 20261107)"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            holders = mongo_service.list_account_holders()
        except MongoNotConfiguredError as e:
            return Response({"error": str(e)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        holders = [h for h in holders if str(h.get("broker", "")).lower() in SUPPORTED_BROKERS]

        svc = S3DataService()
        try:
            # Two S3 GETs per client — run clients concurrently.
            with ThreadPoolExecutor(max_workers=8) as pool:
                rows = list(pool.map(lambda h: _client_row(svc, h, date), holders))
        except Exception as e:
            logger.exception("Error fetching cash/holdings for %s", date)
            return Response(
                {"error": "Failed to fetch cash/holdings data", "detail": str(e)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        return Response({
            "date": date,
            "brokers": list(SUPPORTED_BROKERS),
            "total_cash": sum(r["cash"] or 0.0 for r in rows),
            "total_holding_amount": sum(r["holding_amount"] or 0.0 for r in rows),
            "client_count": len(rows),
            "missing_balance_files": sum(not r["balance_file_present"] for r in rows),
            "missing_holding_files": sum(not r["holding_file_present"] for r in rows),
            "rows": rows,
        })
