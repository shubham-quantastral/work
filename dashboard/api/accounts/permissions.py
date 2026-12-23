from rest_framework.permissions import BasePermission

from features.registry import FEATURE_REGISTRY

from .models import FeaturePermission, UserAccountAccess


class HasFeatureAccess(BasePermission):
    """
    DRF permission that checks:
    1. The requested feature_key exists in the registry
    2. The user has that feature enabled
    3. The user has access to all requested accounts
    
    Expects `feature_key` in view.kwargs and `accounts` in query params.
    """

    def has_permission(self, request, view):
        user = request.user
        if not user or not user.is_authenticated:
            return False

        # Superusers bypass all checks
        if user.is_superuser:
            return True

        feature_key = view.kwargs.get("feature_key", "")

        # 1. Feature must exist in registry
        if feature_key not in FEATURE_REGISTRY:
            return False

        # 2. User must have this feature enabled
        has_feature = FeaturePermission.objects.filter(
            user=user, feature_key=feature_key, is_enabled=True
        ).exists()
        if not has_feature:
            return False

        # 3. User must have access to all requested accounts
        requested_accounts = request.query_params.get("accounts", "")
        if not requested_accounts:
            return False

        account_ids = [a.strip() for a in requested_accounts.split(",") if a.strip()]
        if not account_ids:
            return False

        allowed_count = UserAccountAccess.objects.filter(
            user=user,
            account__account_id__in=account_ids,
            account__is_active=True,
        ).count()

        return allowed_count == len(account_ids)


class HasAccountPnlAccess(BasePermission):
    """
    Permission for the account-wise, logic-wise PnL endpoint.

    This does NOT check UserAccountAccess — that
    table models a different set of accounts (TradingAccount) than the
    Account Holders (MongoDB) collection this endpoint validates against.
    Account-level validation is done inside the view.
    """

    def has_permission(self, request, view):
        user = request.user
        if not user or not user.is_authenticated:
            return False
        if user.is_superuser:
            return True
        return FeaturePermission.objects.filter(
            user=user, feature_key="pnl_account_wise", is_enabled=True
        ).exists()
