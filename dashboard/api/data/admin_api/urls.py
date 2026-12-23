from django.urls import path

from . import views

urlpatterns = [
    path("account-holders/", views.AccountHolderListCreateView.as_view(), name="account_holders"),
    path("account-holders/<str:holder_id>/", views.AccountHolderDetailView.as_view(), name="account_holder_detail"),
    path("logics/", views.LogicListCreateView.as_view(), name="logics"),
    path("logics/<str:doc_id>/", views.LogicDetailView.as_view(), name="logic_detail"),
]
