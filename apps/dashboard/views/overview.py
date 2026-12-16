"""Обзорная страница панели: сначала то, что требует вмешательства."""

from __future__ import annotations

from typing import Any

from django.conf import settings
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from django.views.generic import TemplateView

from apps.accounts.constants import MANAGE_CONTENT, MANAGE_DATA, MANAGE_TICKETS, MANAGE_USERS

from .. import selectors
from ..navigation import AdminViewMixin

# Раздел, на который ведёт пункт «Требует внимания», — по имени маршрута.
ATTENTION_PERMISSIONS: dict[str, str] = {
    "dashboard:ticket-list": MANAGE_TICKETS,
    "dashboard:quality": MANAGE_DATA,
    "dashboard:data": MANAGE_DATA,
    "dashboard:sources": MANAGE_DATA,
}


class IndexView(AdminViewMixin, TemplateView):
    """Обзор состояния системы: блоки тех разделов, на которые есть права."""

    template_name = "dashboard/index.html"
    section_code = "overview"

    def _health_only(self) -> bool:
        return (
            self.request.headers.get("HX-Target") == "panel-health"
            and MANAGE_DATA in self.current_user.panel_permissions
        )

    def get_template_names(self) -> list[str]:
        if self._health_only():
            return ["dashboard/partials/_health.html"]
        return [self.template_name]

    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        """Собрать сводку по доступным подсистемам."""
        context = super().get_context_data(**kwargs)
        granted = self.current_user.panel_permissions
        context["page_title"] = _("Обзор системы")
        context["can"] = {
            "users": MANAGE_USERS in granted,
            "data": MANAGE_DATA in granted,
            "tickets": MANAGE_TICKETS in granted,
            "content": MANAGE_CONTENT in granted,
        }
        if context["can"]["data"]:
            warehouse = selectors.warehouse_state()
            checks = selectors.system_health(warehouse)
            if not context["can"]["content"]:
                checks["visits"].pop("url", None)
            priority = {"failed": 0, "warning": 1, "stale": 2, "unknown": 3, "ok": 4}
            health = sorted(checks.values(), key=lambda check: priority[check["state"]])
            context.update(
                warehouse=warehouse,
                health=health,
                health_issues=[check for check in health if not check["ok"]],
                external_notice=not checks["collect"]["ok"] or not checks["dataset"]["ok"],
                checked_at=timezone.localtime(),
                version=settings.PROJECT_VERSION,
                build=settings.PROJECT_BUILD,
                expanded=self.request.GET.get("show") == "all",
            )
            if self._health_only():
                return context
        context["metrics"] = selectors.overview_metrics()
        context["attention"] = [
            item
            for item in selectors.attention_items()
            if ATTENTION_PERMISSIONS.get(item["url_name"], MANAGE_DATA) in granted
        ]
        if context["can"]["users"]:
            context["roles"] = selectors.role_distribution()
        if context["can"]["tickets"]:
            context["tickets"] = selectors.ticket_statistics()
        if context["can"]["content"]:
            context["content"] = selectors.content_counts()
        return context
