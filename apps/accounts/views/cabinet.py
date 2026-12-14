"""Обзор кабинета и сохранение профиля."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from django.contrib import messages
from django.db.models import QuerySet
from django.forms import ModelForm
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from django.views.generic import TemplateView, UpdateView

from apps.warehouse.duckdb_client import WarehouseNotBuiltError

from ..cabinet import CabinetViewMixin, settings_url
from ..forms import PreferencesForm, ProfileForm
from ..library import change_pin, library, update_preferences
from ..models import User
from ..region import my_region, region_choices, write_cookie
from .settings import SettingsContextMixin

# Граница «нового по сохранённому» на время сеанса: обновление страницы её не сдвигает.
UPDATES_SINCE_SESSION_KEY = "cabinet:updates-since"


class CabinetOverviewView(CabinetViewMixin, TemplateView):
    """Обзор кабинета — «мой стол»: мой регион, продолжить начатое, новое по сохранённому."""

    template_name = "accounts/overview.html"
    section_code = "overview"

    def post(self, request: HttpRequest) -> HttpResponse:
        """Применить или сбросить только свои настройки интерфейса."""
        action = request.POST.get("action")
        if action in {"pin", "unpin"}:
            error = change_pin(self.current_user, request.POST.get("work", ""), pin=action == "pin")
            if error:
                messages.error(request, error)
            else:
                messages.success(
                    request, _("Работа закреплена") if action == "pin" else _("Работа откреплена")
                )
            filters = request.GET.copy()
            if action == "pin":
                filters.pop("page", None)
            return redirect(
                reverse("accounts:dashboard", query=filters, fragment="overview-continue")
            )
        form = PreferencesForm(request.POST)
        reset = request.POST.get("action") == "reset"
        if not reset and not form.is_valid():
            return self.render_to_response(self.get_context_data(preferences_form=form))
        update_preferences(self.current_user, {} if reset else form.cleaned_data)
        messages.success(request, _("Настройки сброшены") if reset else _("Настройки сохранены"))
        return redirect("accounts:dashboard")

    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        """Собрать блоки обзора."""
        from apps.catalog.brief import BAND_NOW, region_brief
        from apps.workspace.selectors import favorites
        from apps.workspace.updates import news_rows, saved_updates

        context = super().get_context_data(**kwargs)
        user = self.current_user
        preferences = user.preferences
        form = PreferencesForm(initial=preferences)
        context.setdefault("preferences_form", form)
        shortcuts = preferences.get("shortcuts", [])
        context["shortcuts"] = [
            (key, title) for key, title in form.shortcut_choices if key in shortcuts
        ]
        sections = ["region", "recent", "news"]
        first = preferences.get("first")
        if first in sections:
            sections.remove(first)
            sections.insert(0, first)
        context["overview_sections"] = sections
        region = my_region(self.request)
        context["region"] = (
            region_brief(region, metrics=0, now=BAND_NOW) if region is not None else None
        )
        if region is None:
            context["region_choices"] = region_choices()

        since = self._updates_since(user)
        try:
            context["news"] = news_rows(saved_updates(user, since))
        except WarehouseNotBuiltError:
            context["news_unavailable"] = True
        else:
            self._mark_updates_seen(user, since)
        context["has_marks"] = favorites(user).exists()
        context["updates_since"] = since

        context.update(library(user, self.request.GET))
        context["panel_needs_code"] = user.has_panel_access and not user.two_factor_enabled
        if user.has_panel_access:
            from apps.dashboard.navigation import visible_sections

            context["panel_shortcuts"] = [
                section
                for section in visible_sections(user)
                if section.code in {"users", "data", "sources", "tickets", "content"}
            ]
        return context

    def _updates_since(self, user: User) -> datetime:
        """Взять границу нового на время сеанса."""
        stored = self.request.session.get(UPDATES_SINCE_SESSION_KEY)
        return datetime.fromisoformat(stored) if stored else user.updates_seen_at or user.created_at

    def _mark_updates_seen(self, user: User, since: datetime) -> None:
        """Сдвинуть отметку при первом успешном чтении в сеансе."""
        session = self.request.session
        if UPDATES_SINCE_SESSION_KEY not in session:
            session[UPDATES_SINCE_SESSION_KEY] = since.isoformat()
            User.objects.filter(pk=user.pk).update(updates_seen_at=timezone.now())


class ProfileView(SettingsContextMixin, UpdateView):
    """Сохранение профиля из «Настроек»: имя и мой регион."""

    form_class = ProfileForm

    def get(self, request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponse:  # noqa: ARG002
        """Форма живёт на странице «Настройки»."""
        return redirect(settings_url("profile"))

    def get_object(self, queryset: QuerySet[Any] | None = None) -> Any:  # noqa: ARG002
        """Правится только собственная учётная запись."""
        return self.current_user

    def get_success_url(self) -> str:
        """Вернуться к профилю в «Настройках»."""
        return settings_url("profile")

    def form_invalid(self, form: ModelForm[Any]) -> HttpResponse:
        """Показать «Настройки» с ошибками формы профиля."""
        return self.render_to_response(self.get_context_data(profile_form=form))

    def form_valid(self, form: ModelForm[Any]) -> HttpResponse:
        """Сохранить изменения; регион запоминается и в cookie — для страниц после выхода."""
        response = super().form_valid(form)
        write_cookie(response, form.cleaned_data.get("region"))
        messages.success(self.request, _("Профиль сохранён"))
        return response
