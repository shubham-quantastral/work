"""
Avg Holding Period report — one of the three Trade Reports (alongside
Closed Trades and Period PnL). It reconstructs the same round-trip trade
ledger as Closed Trades (see data/trade_reports/closed_trades.py) via
trade_lifecycle_service.build_closed_trades, which returns a
holding_period_summary (average/median/quantity-weighted holding days)
alongside the trade list in one pass. Kept as its own view/route because
it's a separate item in the Trade Reports dropdown.
"""

import logging

from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import HasAccountPnlAccess
from services import trade_lifecycle_service
from services.s3_service import S3DataService

from ._common import MAX_TRADE_LIFECYCLE_RANGE_DAYS, resolve_holder_and_logic, validate_date_range

logger = logging.getLogger(__name__)


class AccountLogicHoldingPeriodView(APIView):
    """
    GET /api/data/trade-reports/holding-period/{account_id}/{logic_id}/{from_date}/{to_date}/

    Avg Holding Period report for one account+logic — the closed-trade
    ledger plus a holding_period_summary stats banner (average, median,
    quantity-weighted, min/max holding days). See
    services/trade_lifecycle_service.py for the full algorithm.
    """

    permission_classes = [IsAuthenticated, HasAccountPnlAccess]

    def get(self, request, account_id, logic_id, from_date, to_date):
        account_id = account_id.strip()
        logic_id = logic_id.strip()

        error = validate_date_range(from_date, to_date, max_days=MAX_TRADE_LIFECYCLE_RANGE_DAYS)
        if error:
            return error

        holder, logic, error = resolve_holder_and_logic(account_id, logic_id)
        if error:
            return error
        broker = holder["broker"]

        try:
            svc = S3DataService()
            orders_df = svc.fetch_orders_range(account_id, broker, from_date, to_date)
            opening_report_df = svc.fetch_raw_for_account("daily_report_sw", account_id, from_date, broker)
        except Exception as e:
            logger.exception("Error fetching order/report data for account %s", account_id)
            return Response(
                {"error": "Failed to fetch account data", "detail": str(e)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        if orders_df is None and opening_report_df is None:
            return Response(
                {"error": f"No order or report data found for account '{account_id}' between {from_date} and {to_date}."},
                status=status.HTTP_404_NOT_FOUND,
            )

        result = trade_lifecycle_service.build_closed_trades(
            account_id=account_id,
            logic_id=logic_id,
            logic_name=logic.get("logic_name"),
            broker=broker,
            from_date=from_date,
            to_date=to_date,
            orders_df=orders_df,
            opening_report_df=opening_report_df,
        )
        result["account_holder_name"] = holder.get("account_holder_name")
        return Response(result)
