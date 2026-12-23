from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from features.registry import FEATURE_REGISTRY

from .models import FeaturePermission, TradingAccount, UserAccountAccess


class UserInfoView(APIView):
    """
    GET /api/auth/me/
    Returns current user's profile, permitted accounts, and enabled features.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        user = request.user

        if user.is_superuser:
            # Superusers bypass all permission checks (see HasFeatureAccess) —
            # mirror that here so the sidebar/account list isn't empty.
            accounts = [
                {
                    "account_id": acc.account_id,
                    "broker": acc.broker,
                    "label": acc.label,
                }
                for acc in TradingAccount.objects.filter(is_active=True)
            ]
            features = list(FEATURE_REGISTRY.keys())
        else:
            # Accounts this user can access
            account_access = UserAccountAccess.objects.filter(user=user).select_related(
                "account"
            )
            accounts = [
                {
                    "account_id": ua.account.account_id,
                    "broker": ua.account.broker,
                    "label": ua.account.label,
                }
                for ua in account_access
                if ua.account.is_active
            ]

            # Features this user has enabled
            features = list(
                FeaturePermission.objects.filter(user=user, is_enabled=True).values_list(
                    "feature_key", flat=True
                )
            )

        return Response(
            {
                "id": str(user.id),  # ObjectId → JSON string
                "username": user.username,
                "email": user.email,
                "is_staff": user.is_staff,
                "role": getattr(getattr(user, "profile", None), "role", None),
                "accounts": accounts,
                "features": features,
            }
        )


class ChangePasswordView(APIView):
    """
    POST /api/auth/change-password/
    Allows an authenticated user to change their own password.
    Body: { old_password, new_password, confirm_password }
    """

    permission_classes = [IsAuthenticated]

    def post(self, request):
        user = request.user
        old_password = request.data.get("old_password", "")
        new_password = request.data.get("new_password", "")
        confirm_password = request.data.get("confirm_password", "")

        if not old_password or not new_password or not confirm_password:
            return Response(
                {"error": "All fields are required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if not user.check_password(old_password):
            return Response(
                {"error": "Current password is incorrect."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if new_password != confirm_password:
            return Response(
                {"error": "New passwords do not match."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if len(new_password) < 8:
            return Response(
                {"error": "New password must be at least 8 characters."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        user.set_password(new_password)
        user.save()

        return Response({"message": "Password changed successfully."}, status=status.HTTP_200_OK)
