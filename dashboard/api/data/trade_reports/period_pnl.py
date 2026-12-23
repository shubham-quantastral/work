"""
Period PnL report — one of the three Trade Reports (alongside Closed
Trades and Avg Holding Period).
"""

import logging
from datetime import datetime, timedelta

from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import HasAccountPnlAccess
from services import pnl_service
from services.s3_service import S3DataService

from ._common import resolve_holder_and_logic, validate_date_range

logger = logging.getLogger(__name__)

# How far back to look for the baseline report before from_date — covers
# weekends plus the longest market holiday runs.
BASELINE_LOOKBACK_DAYS = 10


def _fetch_baseline_report(svc, account_id, from_date, broker):
    """
    Latest daily_report_sw strictly before from_date, as (date_str, df).
    Returns (None, None) if none exists within the lookback window, e.g. the
    account's first report is on/after from_date.
    """
    day = datetime.strptime(from_date, "%Y%m%d")
    for _ in range(BASELINE_LOOKBACK_DAYS):
        day -= timedelta(days=1)
        date_str = day.strftime("%Y%m%d")
        df = svc.fetch_raw_for_account("daily_report_sw", account_id, date_str, broker)
        if df is not None:
            return date_str, df
    return None, None


class AccountLogicPnlRangeView(APIView):
    """
    GET /api/data/trade-reports/period-pnl/{account_id}/{logic_id}/{from_date}/{to_date}/

    Period PnL for one logic in one account over [from_date, to_date], both
    inclusive. Realized = realized booked in the window (to_date report
    minus the last report before from_date, since the columns are
    cumulative-to-date per symbol — see services/pnl_service.py);
    Unrealized = open exposure as of to_date; Total = the two summed. A symbol whose
    opening_quantity is 0 in the to_date snapshot has no open position left,
    i.e. it's been squared off.
    """

    permission_classes = [IsAuthenticated, HasAccountPnlAccess]

    def get(self, request, account_id, logic_id, from_date, to_date):
        account_id = account_id.strip()
        logic_id = logic_id.strip()

        error = validate_date_range(from_date, to_date)
        if error:
            return error

        holder, logic, error = resolve_holder_and_logic(account_id, logic_id)
        if error:
            return error
        broker = holder["broker"]

        try:
            svc = S3DataService()
            baseline_date, from_report_df = _fetch_baseline_report(svc, account_id, from_date, broker)
            to_report_df = svc.fetch_raw_for_account("daily_report_sw", account_id, to_date, broker)
        except Exception as e:
            logger.exception("Error fetching report data for account %s", account_id)
            return Response(
                {"error": "Failed to fetch account data", "detail": str(e)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        if to_report_df is None:
            return Response(
                {"error": f"No report data found for account '{account_id}' on {to_date}."},
                status=status.HTTP_404_NOT_FOUND,
            )

        result = pnl_service.build_logic_pnl_range(
            account_id=account_id,
            logic_id=logic_id,
            logic_name=logic.get("logic_name"),
            broker=broker,
            from_date=from_date,
            to_date=to_date,
            baseline_date=baseline_date,
            from_report_df=from_report_df,
            to_report_df=to_report_df,
        )
        result["account_holder_name"] = holder.get("account_holder_name")
        return Response(result)
