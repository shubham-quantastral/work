from django.contrib import admin
from django.urls import include, path

from data.views import AccountPnlView

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/auth/", include("accounts.urls")),
    path("api/data/", include("data.urls")),
    path(
        "api/getPnl-account-wise/<str:account_id>/<str:date_str>/",
        AccountPnlView.as_view(),
        name="pnl_account_wise",
    ),
    path("api-auth/", include("rest_framework.urls")),
]
