from django.apps import AppConfig


class DataConfig(AppConfig):
    default_auto_field = "django_mongodb_backend.fields.ObjectIdAutoField"
    name = "data"
    verbose_name = "Data API"
