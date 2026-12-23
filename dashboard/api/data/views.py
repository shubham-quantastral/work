"""
Data API views — single generic endpoint for all features.

GET /api/data/{feature_key}/
    ?accounts=LI7971,ACC002      (required — comma-separated)
    &date=20260130               (required — YYYYMMDD)
    &strategy=logic3             (optional — filter by strategy)
    &aggregate=true              (optional — combine across accounts)
"""

import logging

from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import HasAccountPnlAccess, HasFeatureAccess
from features.registry import FEATURE_REGISTRY, list_features
from services import mongo_service, pnl_service
from services.mongo_service import MongoNotConfiguredError
from services.s3_service import S3DataService

logger = logging.getLogger(__name__)


class FeatureListView(APIView):
    """
    GET /api/data/features/
    Returns all available features (for building the sidebar).
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response({"features": list_features()})


class FeatureDataView(APIView):
    """
    GET /api/data/{feature_key}/
    Generic endpoint that works for ANY registered feature.
    """

    permission_classes = [IsAuthenticated, HasFeatureAccess]

    def get(self, request, feature_key):
        # --- Validate feature exists ---
        if feature_key not in FEATURE_REGISTRY:
            return Response(
                {"error": f"Unknown feature: {feature_key}"},
                status=status.HTTP_404_NOT_FOUND,
            )

        # --- Parse query params ---
        accounts_param = request.query_params.get("accounts", "")
        date_str = request.query_params.get("date", "")
        strategy = request.query_params.get("strategy", None)
        aggregate = request.query_params.get("aggregate", "").lower() in (
            "true",
            "1",
            "yes",
        )

        # Validate required params
        if not accounts_param:
            return Response(
                {"error": "Missing required parameter: accounts"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not date_str:
            return Response(
                {"error": "Missing required parameter: date"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        account_ids = [a.strip() for a in accounts_param.split(",") if a.strip()]
        if not account_ids:
            return Response(
                {"error": "No valid account IDs provided"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Validate date format (YYYYMMDD)
        if len(date_str) != 8 or not date_str.isdigit():
            return Response(
                {"error": "Date must be in YYYYMMDD format (e.g., 20260130)"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # --- Fetch data ---
        try:
            svc = S3DataService()
            result = svc.fetch_feature_data(
                feature_key=feature_key,
                account_ids=account_ids,
                date_str=date_str,
                strategy=strategy,
                aggregate=aggregate,
            )
            return Response(result)

        except Exception as e:
            logger.exception("Error fetching data for %s", feature_key)
            return Response(
                {"error": "Internal error fetching data", "detail": str(e)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


# ============================================================
# Account-wise PnL — daily_report_sw / orders split by logic
# ============================================================

class AccountPnlView(APIView):
    """
    GET /api/getPnl-account-wise/{account_id}/{date}/

    Validates account_id against the Account Holders (MongoDB) collection to
    resolve the broker, then returns PnL + order info split logic-wise for
    each Logic mapped to this account. PnL comes from daily_report_sw
    (strategy column == logic_id); order counts/turnover come from raw
    orders (tag column == logic_id). Raw positions/holdings are included as
    account-level context (see services/pnl_service.py for why they can't
    be split per logic).
    """

    permission_classes = [IsAuthenticated, HasAccountPnlAccess]

    def get(self, request, account_id, date_str):
        account_id = account_id.strip()

        if len(date_str) != 8 or not date_str.isdigit():
            return Response(
                {"error": "date must be in YYYYMMDD format (e.g., 20260130)"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            holders = mongo_service.list_account_holders()
            logics = mongo_service.list_logics()
        except MongoNotConfiguredError as e:
            return Response({"error": str(e)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)

        holder = next((h for h in holders if h["account_id"] == account_id), None)
        if holder is None:
            return Response(
                {"error": f"Account '{account_id}' not found in Account Holders."},
                status=status.HTTP_404_NOT_FOUND,
            )
        broker = holder["broker"]

        try:
            svc = S3DataService()
            # daily_report_sw carries the pre-computed, strategy-wise
            # realized/unrealized/total PnL (strategy == logic_id); raw
            # positions/holdings have no per-row logic tag, so they're
            # fetched only for account-level context.
            daily_report_sw_df = svc.fetch_raw_for_account("daily_report_sw", account_id, date_str, broker)
            orders_df = svc.fetch_raw_for_account("orders", account_id, date_str, broker)
            positions_df = svc.fetch_raw_for_account("positions", account_id, date_str, broker)
            holdings_df = svc.fetch_raw_for_account("holdings", account_id, date_str, broker)
        except Exception as e:
            logger.exception("Error fetching raw data for account %s", account_id)
            return Response(
                {"error": "Failed to fetch account data", "detail": str(e)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        if daily_report_sw_df is None and orders_df is None and positions_df is None and holdings_df is None:
            return Response(
                {"error": f"No data found for account '{account_id}' on {date_str}."},
                status=status.HTTP_404_NOT_FOUND,
            )

        result = pnl_service.build_logic_wise_pnl(
            account_id=account_id,
            broker=broker,
            date_str=date_str,
            daily_report_sw_df=daily_report_sw_df,
            orders_df=orders_df,
            positions_df=positions_df,
            holdings_df=holdings_df,
            logics=logics,
        )
        result["account_holder_name"] = holder.get("account_holder_name")
        return Response(result)

