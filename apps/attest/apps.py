"""Конфигурация приложения ``attest``."""

from __future__ import annotations

from django.apps import AppConfig


class AttestConfig(AppConfig):
    """Подпись и проверка выгрузок."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.attest"
    verbose_name = "Подлинность документов"
