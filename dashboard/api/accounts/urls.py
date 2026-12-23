from django.urls import path
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from . import views

urlpatterns = [
    path("login/", TokenObtainPairView.as_view(), name="token_obtain"),
    path("refresh/", TokenRefreshView.as_view(), name="token_refresh"),
    path("me/", views.UserInfoView.as_view(), name="user_info"),
    path("change-password/", views.ChangePasswordView.as_view(), name="change_password"),
]
