from django.apps import AppConfig


class AccountsConfig(AppConfig):
    default_auto_field = "django_mongodb_backend.fields.ObjectIdAutoField"
    name = "accounts"
    verbose_name = "User Accounts & Permissions"

    def ready(self):
        import accounts.signals  # noqa: F401
