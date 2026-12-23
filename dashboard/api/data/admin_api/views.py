"""
Admin-only data API views — Account Holders and Logics CRUD.

These back the MongoDB-stored Account Holders / Logics universe that the
Trade Reports feature (see data/trade_reports/) validates account_id/logic_id
against. Gated by IsAdminUser, unlike the report views themselves.

GET/POST   /api/data/admin/account-holders/
PUT/DELETE /api/data/admin/account-holders/{holder_id}/
GET/POST   /api/data/admin/logics/
PUT/DELETE /api/data/admin/logics/{doc_id}/
"""

from rest_framework import status
from rest_framework.permissions import IsAdminUser, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from services import mongo_service
from services.mongo_service import MongoNotConfiguredError


class AccountHolderListCreateView(APIView):
    """
    GET  /api/data/admin/account-holders/ — list all account holders
    POST /api/data/admin/account-holders/ — create one
         Body: {account_holder_name, account_id, broker}
    """

    permission_classes = [IsAuthenticated, IsAdminUser]

    def get(self, request):
        try:
            holders = mongo_service.list_account_holders()
        except MongoNotConfiguredError as e:
            return Response({"error": str(e)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        return Response({"account_holders": holders})

    def post(self, request):
        name = str(request.data.get("account_holder_name", "")).strip()
        account_id = str(request.data.get("account_id", "")).strip()
        broker = str(request.data.get("broker", "")).strip().lower()

        if not name or not account_id or not broker:
            return Response(
                {"error": "account_holder_name, account_id, and broker are all required."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if broker not in mongo_service.BROKER_CHOICES:
            return Response(
                {"error": f"broker must be one of: {', '.join(mongo_service.BROKER_CHOICES)}"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            holder = mongo_service.create_account_holder(name, account_id, broker)
        except MongoNotConfiguredError as e:
            return Response({"error": str(e)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        return Response(holder, status=status.HTTP_201_CREATED)


class AccountHolderDetailView(APIView):
    """
    PUT    /api/data/admin/account-holders/{holder_id}/ — update one or more fields
    DELETE /api/data/admin/account-holders/{holder_id}/ — remove
    """

    permission_classes = [IsAuthenticated, IsAdminUser]

    def put(self, request, holder_id):
        fields = {}
        if "account_holder_name" in request.data:
            fields["account_holder_name"] = str(request.data["account_holder_name"]).strip()
        if "account_id" in request.data:
            fields["account_id"] = str(request.data["account_id"]).strip()
        if "broker" in request.data:
            broker = str(request.data["broker"]).strip().lower()
            if broker not in mongo_service.BROKER_CHOICES:
                return Response(
                    {"error": f"broker must be one of: {', '.join(mongo_service.BROKER_CHOICES)}"},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            fields["broker"] = broker

        if not fields:
            return Response(
                {"error": "Provide at least one of: account_holder_name, account_id, broker."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            holder = mongo_service.update_account_holder(holder_id, fields)
        except MongoNotConfiguredError as e:
            return Response({"error": str(e)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        except ValueError as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)

        if holder is None:
            return Response({"error": "Account holder not found."}, status=status.HTTP_404_NOT_FOUND)
        return Response(holder)

    def delete(self, request, holder_id):
        try:
            deleted = mongo_service.delete_account_holder(holder_id)
        except MongoNotConfiguredError as e:
            return Response({"error": str(e)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        except ValueError as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)

        if not deleted:
            return Response({"error": "Account holder not found."}, status=status.HTTP_404_NOT_FOUND)
        return Response(status=status.HTTP_204_NO_CONTENT)


def _validate_logic_account_ids(account_ids) -> str | None:
    """Returns an error message if any account_id isn't a known Account Holder."""
    if not isinstance(account_ids, list) or not account_ids:
        return "account_ids must be a non-empty list."
    try:
        holders = mongo_service.list_account_holders()
    except MongoNotConfiguredError as e:
        return str(e)
    valid_ids = {h["account_id"] for h in holders}
    unknown = sorted(set(account_ids) - valid_ids)
    if unknown:
        return f"Unknown account_id(s) (not found in Account Holders): {', '.join(unknown)}"
    return None


class LogicListCreateView(APIView):
    """
    GET  /api/data/admin/logics/ — list all logics
    POST /api/data/admin/logics/ — create one
         Body: {logic_id, logic_name, description, account_ids: [...]}
    """

    permission_classes = [IsAuthenticated, IsAdminUser]

    def get(self, request):
        try:
            logics = mongo_service.list_logics()
        except MongoNotConfiguredError as e:
            return Response({"error": str(e)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        return Response({"logics": logics})

    def post(self, request):
        logic_id = str(request.data.get("logic_id", "")).strip()
        logic_name = str(request.data.get("logic_name", "")).strip()
        description = str(request.data.get("description", "")).strip()
        account_ids = request.data.get("account_ids", [])

        if not logic_id or not logic_name:
            return Response(
                {"error": "logic_id and logic_name are required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        error = _validate_logic_account_ids(account_ids)
        if error:
            return Response({"error": error}, status=status.HTTP_400_BAD_REQUEST)

        try:
            logic = mongo_service.create_logic(logic_id, logic_name, description, account_ids)
        except MongoNotConfiguredError as e:
            return Response({"error": str(e)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        except ValueError as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(logic, status=status.HTTP_201_CREATED)


class LogicDetailView(APIView):
    """
    PUT    /api/data/admin/logics/{doc_id}/ — update one or more fields
    DELETE /api/data/admin/logics/{doc_id}/ — remove
    """

    permission_classes = [IsAuthenticated, IsAdminUser]

    def put(self, request, doc_id):
        fields = {}
        if "logic_id" in request.data:
            fields["logic_id"] = str(request.data["logic_id"]).strip()
        if "logic_name" in request.data:
            fields["logic_name"] = str(request.data["logic_name"]).strip()
        if "description" in request.data:
            fields["description"] = str(request.data["description"]).strip()
        if "account_ids" in request.data:
            account_ids = request.data["account_ids"]
            error = _validate_logic_account_ids(account_ids)
            if error:
                return Response({"error": error}, status=status.HTTP_400_BAD_REQUEST)
            fields["account_ids"] = account_ids

        if not fields:
            return Response(
                {"error": "Provide at least one of: logic_id, logic_name, description, account_ids."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            logic = mongo_service.update_logic(doc_id, fields)
        except MongoNotConfiguredError as e:
            return Response({"error": str(e)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        except ValueError as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)

        if logic is None:
            return Response({"error": "Logic not found."}, status=status.HTTP_404_NOT_FOUND)
        return Response(logic)

    def delete(self, request, doc_id):
        try:
            deleted = mongo_service.delete_logic(doc_id)
        except MongoNotConfiguredError as e:
            return Response({"error": str(e)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        except ValueError as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)

        if not deleted:
            return Response({"error": "Logic not found."}, status=status.HTTP_404_NOT_FOUND)
        return Response(status=status.HTTP_204_NO_CONTENT)
