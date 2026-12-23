"""
Allocation reports — current capital allocation sourced from
s3://<bucket>/trading/allocation/{logic_id}/current_allocation.csv
(one row per allocation change; columns id / strategy / allocation / date).

Two views, matching two items in the Trade Reports dropdown:
  * LogicAllocationView   — one logic, broken down by account
  * AccountAllocationView — one account, broken down by logic

Only logics / accounts present in the MongoDB-backed Logics and Account
Holders tables are ever shown — the same universe the other Trade Reports
(see _common.resolve_holder_and_logic) validate against.
"""

import logging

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

_ALLOC_COLUMNS = ["id", "strategy", "allocation", "date"]


def _fmt_date(yyyymmdd) -> str | None:
    """20260902 / '20260902' -> '2026-09-02'."""
    if yyyymmdd is None:
        return None
    s = str(int(yyyymmdd))
    return f"{s[:4]}-{s[4:6]}-{s[6:8]}" if len(s) == 8 else s


def _latest_allocation(df: pd.DataFrame | None, key_col: str) -> pd.DataFrame:
    """
    Collapse the allocation-history CSV down to the most recent allocation
    per `key_col` value (the row with the largest `date`). Returns a
    DataFrame ordered by allocation desc.
    """
    if df is None or df.empty or key_col not in df.columns:
        return pd.DataFrame(columns=_ALLOC_COLUMNS)
    df = df.copy()
    df["date"] = pd.to_numeric(df["date"], errors="coerce")
    df["allocation"] = pd.to_numeric(df["allocation"], errors="coerce")
    df = df.dropna(subset=["date", key_col])
    df = df.sort_values("date")
    latest = df.drop_duplicates(subset=[key_col], keep="last")
    return latest.sort_values("allocation", ascending=False)


def _mongo_universe():
    """(logics, holders, error_response) — error_response set if Mongo is unconfigured."""
    try:
        return mongo_service.list_logics(), mongo_service.list_account_holders(), None
    except MongoNotConfiguredError as e:
        return None, None, Response({"error": str(e)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)


class LogicAllocationView(APIView):
    """
    GET /api/data/trade-reports/allocation/by-logic/{logic_id}/

    Current allocation for one logic, one row per account. Rows for
    accounts that are not in the Account Holders table are dropped.
    """

    permission_classes = [IsAuthenticated, HasAccountPnlAccess]

    def get(self, request, logic_id):
        logic_id = logic_id.strip()

        logics, holders, error = _mongo_universe()
        if error:
            return error

        logic = next((l for l in logics if l.get("logic_id") == logic_id), None)
        if logic is None:
            return Response(
                {"error": f"Logic '{logic_id}' not found in Logics."},
                status=status.HTTP_404_NOT_FOUND,
            )

        holders_by_id = {h["account_id"]: h for h in holders}

        try:
            df = S3DataService().fetch_allocation(logic_id)
        except Exception as e:
            logger.exception("Error fetching allocation for logic %s", logic_id)
            return Response(
                {"error": "Failed to fetch allocation data", "detail": str(e)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        rows = []
        for rec in _latest_allocation(df, "id").to_dict(orient="records"):
            account_id = str(rec["id"]).strip()
            holder = holders_by_id.get(account_id)
            if holder is None:
                continue  # only accounts from the Account Holders table
            rows.append({
                "account_id": account_id,
                "account_holder_name": holder.get("account_holder_name"),
                "broker": holder.get("broker"),
                "allocation": int(rec["allocation"]) if pd.notnull(rec["allocation"]) else None,
                "date": int(rec["date"]),
            })

        as_of = max((r["date"] for r in rows), default=None)
        for r in rows:
            r["date"] = _fmt_date(r["date"])
        return Response({
            "logic_id": logic_id,
            "logic_name": logic.get("logic_name"),
            "as_of_date": _fmt_date(as_of),
            "total_allocation": sum(r["allocation"] or 0 for r in rows),
            "rows": rows,
        })


class AccountAllocationView(APIView):
    """
    GET /api/data/trade-reports/allocation/by-account/{account_id}/

    Current allocation for one account, one row per logic. Only logics in
    the Logics table that are mapped to this account are scanned.
    """

    permission_classes = [IsAuthenticated, HasAccountPnlAccess]

    def get(self, request, account_id):
        account_id = account_id.strip()

        logics, holders, error = _mongo_universe()
        if error:
            return error

        holder = next((h for h in holders if h["account_id"] == account_id), None)
        if holder is None:
            return Response(
                {"error": f"Account '{account_id}' not found in Account Holders."},
                status=status.HTTP_404_NOT_FOUND,
            )

        svc = S3DataService()
        rows = []
        for logic in logics:
            logic_id = logic.get("logic_id")
            if not logic_id or account_id not in (logic.get("account_ids") or []):
                continue
            try:
                df = svc.fetch_allocation(logic_id)
            except Exception:
                logger.exception("Error fetching allocation for logic %s", logic_id)
                continue
            latest = _latest_allocation(df, "id")
            match = latest[latest["id"].astype(str).str.strip() == account_id]
            if match.empty:
                continue
            rec = match.iloc[0]
            rows.append({
                "logic_id": logic_id,
                "logic_name": logic.get("logic_name"),
                "allocation": int(rec["allocation"]) if pd.notnull(rec["allocation"]) else None,
                "date": int(rec["date"]),
            })

        rows.sort(key=lambda r: r["allocation"] or 0, reverse=True)
        as_of = max((r["date"] for r in rows), default=None)
        for r in rows:
            r["date"] = _fmt_date(r["date"])
        return Response({
            "account_id": account_id,
            "account_holder_name": holder.get("account_holder_name"),
            "broker": holder.get("broker"),
            "as_of_date": _fmt_date(as_of),
            "total_allocation": sum(r["allocation"] or 0 for r in rows),
            "rows": rows,
        })
