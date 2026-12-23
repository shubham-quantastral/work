from django.contrib import admin, messages
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.contrib.auth.models import User
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls import path, reverse
from django import forms

from features.registry import FEATURE_REGISTRY
from .models import FeaturePermission, PermissionPolicy, TradingAccount, UserAccountAccess, UserProfile


# ---------------------------------------------------------------------------
# Dynamic Feature Dropdown Form (used in inline fallback)
# ---------------------------------------------------------------------------
class FeaturePermissionForm(forms.ModelForm):
    feature_key = forms.ChoiceField(
        choices=[(k, f"{v['label']}  ({k})") for k, v in FEATURE_REGISTRY.items()],
        help_text="Select the feature to grant access to.",
    )

    class Meta:
        model = FeaturePermission
        fields = '__all__'


# ---------------------------------------------------------------------------
# Inline editors — attached to User admin (kept as fallback)
# ---------------------------------------------------------------------------
class UserAccountAccessInline(admin.TabularInline):
    model = UserAccountAccess
    extra = 1
    autocomplete_fields = ["account"]


class FeaturePermissionInline(admin.TabularInline):
    model = FeaturePermission
    form = FeaturePermissionForm
    extra = 1


class UserProfileInline(admin.StackedInline):
    model = UserProfile
    extra = 0
    can_delete = False


# ---------------------------------------------------------------------------
# PermissionPolicy admin
# ---------------------------------------------------------------------------
class PermissionPolicyForm(forms.ModelForm):
    """Custom form with checkboxes for features and accounts."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Override feature_keys to be a MultipleChoiceField with checkboxes
        feature_choices = [(k, f"{v['label']} ({k})") for k, v in FEATURE_REGISTRY.items()]
        current_feature_keys = []
        if self.instance and self.instance.pk:
            current_feature_keys = self.instance.get_feature_keys()
        self.fields['feature_keys'] = forms.MultipleChoiceField(
            choices=feature_choices,
            required=False,
            initial=current_feature_keys,
            widget=forms.CheckboxSelectMultiple,
            help_text="Features granted by this policy.",
        )
        # Account IDs multi-choice
        account_choices = [
            (a.account_id, f"{a.account_id} — {a.label or a.broker}")
            for a in TradingAccount.objects.filter(is_active=True).order_by("account_id")
        ]
        current_account_ids = []
        if self.instance and self.instance.pk:
            current_account_ids = self.instance.get_account_ids()
        self.fields['account_ids'] = forms.MultipleChoiceField(
            choices=account_choices,
            required=False,
            initial=current_account_ids,
            widget=forms.CheckboxSelectMultiple,
            help_text="Accounts granted by this policy. Leave empty to not affect account access.",
        )

    class Meta:
        model = PermissionPolicy
        fields = ['name', 'description', 'feature_keys', 'account_ids']

    def clean_feature_keys(self):
        return list(self.cleaned_data.get('feature_keys', []))

    def clean_account_ids(self):
        return list(self.cleaned_data.get('account_ids', []))


@admin.register(PermissionPolicy)
class PermissionPolicyAdmin(admin.ModelAdmin):
    form = PermissionPolicyForm
    list_display = ("name", "description", "feature_count", "account_count", "updated_at")
    search_fields = ("name", "description")

    class Media:
        css = {'all': ('admin/css/policy_admin.css',)}
        js = ('admin/js/policy_admin.js',)

    def feature_count(self, obj):
        return len(obj.get_feature_keys())
    feature_count.short_description = "Features"

    def account_count(self, obj):
        return len(obj.get_account_ids())
    account_count.short_description = "Accounts"

    def get_form(self, request, obj=None, **kwargs):
        form = super().get_form(request, obj, **kwargs)
        return form


# ---------------------------------------------------------------------------
# Custom User Permissions management page
# ---------------------------------------------------------------------------

def user_permissions_view(request, user_id):
    """
    Custom admin view: /admin/accounts/user-permissions/<user_id>/
    Full-featured permissions management: features, accounts, policy apply, migrate.
    """
    target_user = get_object_or_404(User, pk=user_id)
    all_features = list(FEATURE_REGISTRY.items())
    all_accounts = TradingAccount.objects.filter(is_active=True).order_by("account_id")
    all_policies = PermissionPolicy.objects.all().order_by("name")
    all_users = User.objects.exclude(pk=user_id).order_by("username")

    if request.method == "POST":
        action = request.POST.get("action", "save")

        if action == "apply_policy":
            policy_id = request.POST.get("policy_id")
            if policy_id:
                try:
                    policy = PermissionPolicy.objects.get(pk=policy_id)
                    # Apply feature permissions from policy
                    for key in policy.get_feature_keys():
                        FeaturePermission.objects.update_or_create(
                            user=target_user, feature_key=key,
                            defaults={"is_enabled": True}
                        )
                    # Apply account access from policy
                    for account_id in policy.get_account_ids():
                        try:
                            account = TradingAccount.objects.get(account_id=account_id)
                            UserAccountAccess.objects.get_or_create(
                                user=target_user, account=account
                            )
                        except TradingAccount.DoesNotExist:
                            pass
                    messages.success(request, f"Policy '{policy.name}' applied to {target_user.username}.")
                except PermissionPolicy.DoesNotExist:
                    messages.error(request, "Policy not found.")
            return HttpResponseRedirect(request.get_full_path())

        elif action == "migrate_from_user":
            source_user_id = request.POST.get("source_user_id")
            if source_user_id:
                try:
                    source_user = User.objects.get(pk=source_user_id)
                    # Copy feature permissions
                    source_features = FeaturePermission.objects.filter(user=source_user)
                    for fp in source_features:
                        FeaturePermission.objects.update_or_create(
                            user=target_user, feature_key=fp.feature_key,
                            defaults={"is_enabled": fp.is_enabled}
                        )
                    # Copy account access
                    source_accounts = UserAccountAccess.objects.filter(user=source_user)
                    for uaa in source_accounts:
                        UserAccountAccess.objects.get_or_create(
                            user=target_user, account=uaa.account
                        )
                    messages.success(
                        request,
                        f"Settings migrated from '{source_user.username}' to '{target_user.username}'."
                    )
                except User.DoesNotExist:
                    messages.error(request, "Source user not found.")
            return HttpResponseRedirect(request.get_full_path())

        elif action == "save":
            # Save feature permissions
            enabled_features = set(request.POST.getlist("features"))
            # Remove all existing feature permissions, re-create from form
            FeaturePermission.objects.filter(user=target_user).delete()
            for key in enabled_features:
                if key in FEATURE_REGISTRY:
                    FeaturePermission.objects.create(
                        user=target_user, feature_key=key, is_enabled=True
                    )
            # Save account access
            enabled_accounts = set(request.POST.getlist("accounts"))
            UserAccountAccess.objects.filter(user=target_user).delete()
            for account_id in enabled_accounts:
                try:
                    account = TradingAccount.objects.get(account_id=account_id)
                    UserAccountAccess.objects.create(user=target_user, account=account)
                except TradingAccount.DoesNotExist:
                    pass
            messages.success(request, f"Permissions saved for {target_user.username}.")
            return HttpResponseRedirect(request.get_full_path())

    # Build current state
    current_features = set(
        FeaturePermission.objects.filter(user=target_user, is_enabled=True)
        .values_list("feature_key", flat=True)
    )
    current_account_ids = set(
        UserAccountAccess.objects.filter(user=target_user)
        .values_list("account__account_id", flat=True)
    )

    context = {
        **admin.site.each_context(request),
        "title": f"Manage Permissions — {target_user.username}",
        "target_user": target_user,
        "all_features": all_features,
        "all_accounts": all_accounts,
        "all_policies": all_policies,
        "all_users": all_users,
        "current_features": current_features,
        "current_account_ids": current_account_ids,
        "opts": User._meta,
    }
    return render(request, "admin/user_permissions.html", context)


# ---------------------------------------------------------------------------
# Extend built-in User admin — add custom permissions button
# ---------------------------------------------------------------------------
class UserAdmin(BaseUserAdmin):
    inlines = [UserProfileInline, UserAccountAccessInline, FeaturePermissionInline]
    list_display = BaseUserAdmin.list_display + ("manage_permissions_link",)

    def get_urls(self):
        urls = super().get_urls()
        custom_urls = [
            path(
                "user-permissions/<str:user_id>/",  # ObjectId
                self.admin_site.admin_view(user_permissions_view),
                name="user_permissions",
            ),
        ]
        return custom_urls + urls

    def manage_permissions_link(self, obj):
        from django.utils.html import format_html
        url = reverse("admin:user_permissions", args=[obj.pk])
        return format_html(
            '<a href="{}" style="background:#1d4ed8;color:#fff;padding:4px 10px;border-radius:4px;font-size:12px;text-decoration:none;">⚡ Manage Permissions</a>',
            url,
        )
    manage_permissions_link.short_description = "Permissions"
    manage_permissions_link.allow_tags = True


admin.site.unregister(User)
admin.site.register(User, UserAdmin)


# ---------------------------------------------------------------------------
# Trading Account admin
# ---------------------------------------------------------------------------
@admin.register(TradingAccount)
class TradingAccountAdmin(admin.ModelAdmin):
    list_display = ("account_id", "broker", "label", "is_active", "created_at")
    list_filter = ("broker", "is_active")
    search_fields = ("account_id", "label")
    readonly_fields = ("broker",)
