import json
from django.contrib.auth.models import User
from django.db import models


class TradingAccount(models.Model):
    """
    A brokerage account (Zerodha / Dhan).
    Broker is auto-detected from the account_id prefix.
    """

    BROKER_ZERODHA = "zerodha"
    BROKER_DHAN = "dhan"
    BROKER_CHOICES = [
        (BROKER_ZERODHA, "Zerodha"),
        (BROKER_DHAN, "Dhan"),
    ]

    account_id = models.CharField(max_length=32, unique=True, db_index=True)
    broker = models.CharField(max_length=16, choices=BROKER_CHOICES, editable=False)
    label = models.CharField(
        max_length=128, blank=True, help_text="Human-readable name (optional)"
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["account_id"]

    def __str__(self):
        return f"{self.account_id} ({self.broker})"

    def save(self, *args, **kwargs):
        # Auto-detect broker from account_id
        if not self.broker:
            self.broker = (
                self.BROKER_DHAN
                if self.account_id.startswith("11")
                else self.BROKER_ZERODHA
            )
        super().save(*args, **kwargs)


class UserProfile(models.Model):
    """
    Extends Django's built-in User with a role label.
    Created automatically for every user (see accounts/signals.py).
    """

    ROLE_SUPER_ADMIN = "SUPER_ADMIN"
    ROLE_ADMIN = "ADMIN"
    ROLE_USER = "USER"
    ROLE_CHOICES = [
        (ROLE_SUPER_ADMIN, "Super Admin"),
        (ROLE_ADMIN, "Admin"),
        (ROLE_USER, "User"),
    ]

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="profile")
    role = models.CharField(max_length=32, choices=ROLE_CHOICES, default=ROLE_USER)

    def __str__(self):
        return f"{self.user.username} [{self.role}]"


class UserAccountAccess(models.Model):
    """
    Maps which users can access which trading accounts.
    """

    user = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name="account_access"
    )
    account = models.ForeignKey(
        TradingAccount, on_delete=models.CASCADE, related_name="user_access"
    )

    class Meta:
        unique_together = ("user", "account")
        verbose_name = "User ↔ Account Access"
        verbose_name_plural = "User ↔ Account Access"

    def __str__(self):
        return f"{self.user.username} → {self.account.account_id}"


class FeaturePermission(models.Model):
    """
    Per-user feature access control.
    Feature keys must match entries in features.registry.FEATURE_REGISTRY.
    """

    user = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name="feature_permissions"
    )
    feature_key = models.CharField(
        max_length=64,
        db_index=True,
        help_text="Must match a key in FEATURE_REGISTRY (e.g. pnl_detailed)",
    )
    is_enabled = models.BooleanField(default=True)

    class Meta:
        unique_together = ("user", "feature_key")
        verbose_name = "Feature Permission"

    def __str__(self):
        status = "✓" if self.is_enabled else "✗"
        return f"{self.user.username} | {self.feature_key} [{status}]"


class PermissionPolicy(models.Model):
    """
    AWS IAM-style reusable permission policy.
    Stores a named set of feature keys and account IDs that can be
    applied to any user in bulk, instead of configuring each user manually.
    """

    name = models.CharField(max_length=128, unique=True, db_index=True)
    description = models.TextField(blank=True, help_text="What is this policy for?")
    # JSON list of feature_keys, e.g. ["pnl_detailed", "positions"]
    feature_keys = models.JSONField(
        default=list,
        blank=True,
        help_text="List of feature keys granted by this policy",
    )
    # JSON list of account_ids, e.g. ["ZE0001", "11000001"]. Empty = no account access granted.
    account_ids = models.JSONField(
        default=list,
        blank=True,
        help_text="List of account IDs granted by this policy. Leave empty to not affect account access.",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "Permission Policy"
        verbose_name_plural = "Permission Policies"

    def __str__(self):
        return self.name

    def get_feature_keys(self):
        """Return feature keys as a Python list."""
        if isinstance(self.feature_keys, list):
            return self.feature_keys
        return json.loads(self.feature_keys) if self.feature_keys else []

    def get_account_ids(self):
        """Return account IDs as a Python list."""
        if isinstance(self.account_ids, list):
            return self.account_ids
        return json.loads(self.account_ids) if self.account_ids else []

