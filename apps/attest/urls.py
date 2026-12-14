"""Проверка выгрузок."""

from django.urls import path

from . import views

app_name = "attest"
urlpatterns = [
    path("", views.check_file, name="verify"),
    path("keys/<str:identifier>.pem", views.public_key, name="public-key"),
]
