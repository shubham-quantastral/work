"""
Dropdown options (accounts + logics) shared by all three Trade Reports.
"""

from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import HasAccountPnlAccess
from services import mongo_service
from services.mongo_service import MongoNotConfiguredError


class AccountPnlOptionsView(APIView):
    """
    GET /api/data/trade-reports/options/

    Lists the account holders + logics that the Closed Trades / Avg
    Holding Period / Period PnL reports draw from — i.e. the same
    MongoDB-backed universe those views validate account_id/logic_id
    against (mongo_service), NOT the Django TradingAccount table used by
    the generic FEATURE_REGISTRY sidebar.

    Gated by HasAccountPnlAccess (not IsAdminUser, unlike the views in
    data/admin_api/) so any user granted the 'pnl_account_wise' feature —
    staff or not — can populate these reports' account/logic dropdowns.
    """

    permission_classes = [IsAuthenticated, HasAccountPnlAccess]

    def get(self, request):
        try:
            holders = mongo_service.list_account_holders()
            logics = mongo_service.list_logics()
        except MongoNotConfiguredError as e:
            return Response({"error": str(e)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        return Response({"accounts": holders, "logics": logics})
