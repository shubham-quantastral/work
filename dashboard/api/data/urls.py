from django.urls import include, path

from . import views

urlpatterns = [
    path("features/", views.FeatureListView.as_view(), name="feature_list"),
    # Admin-only endpoints (Account Holders / Logics CRUD) — kept in their
    # own folder/module, separate from the user-facing API views below.
    path("admin/", include("data.admin_api.urls")),
    # Trade Reports — Closed Trades / Avg Holding Period / Period PnL —
    # each with its own file and route, grouped under one module.
    path("trade-reports/", include("data.trade_reports.urls")),
    # Generic feature data endpoint (catch-all — must stay last)
    path("<str:feature_key>/", views.FeatureDataView.as_view(), name="feature_data"),
]
