"""«Вход и безопасность» в «Настройках»: адрес почты, сеансы на других устройствах, вход с кодом."""

from __future__ import annotations

from typing import Any

from django.conf import settings
from django.contrib import messages
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.utils.translation import gettext_lazy as _
from django.views.generic import FormView, TemplateView, View

from apps.core.navigation import Crumb
from apps.core.throttle import allow_key, used
from apps.core.utils.redirects import is_local_path
from apps.core.views import BreadcrumbMixin

from .. import security, totp
from ..cabinet import CABINET_SECTIONS, CabinetViewMixin, settings_url
from ..constants import CODE_CHECK_PER_USER, EMAIL_CHANGE_PER_USER
from ..forms import EmailChangeForm, PasswordConfirmForm, TwoFactorDisableForm, TwoFactorEnableForm
from .settings import SettingsContextMixin


class EmailChangeView(SettingsContextMixin, FormView):
    """Запрос смены адреса: письмо со ссылкой на новый адрес."""

    form_class = EmailChangeForm

    def get(self, request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponse:  # noqa: ARG002
        """Форма живёт на странице раздела."""
        return redirect(settings_url("security"))

    def get_form_kwargs(self) -> dict[str, Any]:
        """Передать форме пользователя."""
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.current_user
        return kwargs

    def form_invalid(self, form: EmailChangeForm) -> HttpResponse:
        """Показать страницу раздела с ошибками формы."""
        return self.render_to_response(self.get_context_data(email_form=form))

    def form_valid(self, form: EmailChangeForm) -> HttpResponse:
        """Отправить ссылку подтверждения, если предел писем не исчерпан."""
        user = self.current_user
        rate = EMAIL_CHANGE_PER_USER
        if not allow_key("email-change", str(user.pk), limit=rate.limit, window=rate.window):
            form.add_error(None, _("Слишком много запросов смены адреса. Попробуйте через час."))
            return self.form_invalid(form)
        error = security.request_email_change(self.request, user, form.cleaned_data["new_email"])
        if error:
            messages.error(
                self.request,
                _("Письмо на новый адрес не ушло: почтовый узел не ответил. Попробуйте позже."),
            )
        else:
            messages.success(
                self.request,
                _("На новый адрес отправлена ссылка. Адрес сменится, когда вы её откроете."),
            )
        return redirect(settings_url("security"))


class EmailChangeCancelView(CabinetViewMixin, View):
    """Отказ от ожидающей смены адреса."""

    def post(self, request: HttpRequest) -> HttpResponse:
        """Забыть новый адрес: ссылка из письма перестаёт действовать."""
        security.cancel_email_change(self.current_user)
        messages.success(request, _("Смена адреса отменена"))
        return redirect(settings_url("security"))


class EmailConfirmView(BreadcrumbMixin, TemplateView):
    """
    Подтверждение нового адреса по ссылке из письма; вход не нужен.

    Открытие ссылки только показывает кнопку: почтовые службы открывают ссылки сами.
    """

    template_name = "accounts/email_confirm.html"

    def get_crumbs(self) -> tuple[Crumb, ...]:
        """Путь к странице."""
        return (Crumb(title=_("Новый адрес почты")),)

    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        """Заголовок страницы."""
        context = super().get_context_data(**kwargs)
        context["page_title"] = _("Новый адрес почты")
        return context

    def post(self, request: HttpRequest, token: str) -> HttpResponse:
        """Сменить адрес."""
        try:
            user = security.confirm_email_change(request, token)
        except security.EmailChangeError as error:
            return self.render_to_response(self.get_context_data(error=str(error)))
        if request.user.is_authenticated and request.user.pk == user.pk:
            messages.success(request, _("Адрес почты изменён: %(email)s") % {"email": user.email})
            return redirect(settings_url("security"))
        messages.success(
            request,
            _("Адрес почты изменён. Войдите с новым адресом: %(email)s") % {"email": user.email},
        )
        return redirect(settings.LOGIN_URL)


class SignOutOthersView(CabinetViewMixin, View):
    """Завершение сеансов на других устройствах."""

    def post(self, request: HttpRequest) -> HttpResponse:
        """Сменить версию сеансов; текущий сеанс пересчитывается и остаётся."""
        security.end_other_sessions(request, self.current_user)
        messages.success(request, _("Сеансы на других устройствах завершены"))
        return redirect(settings_url("security"))


# ---------------------------------------------------------------------------------------
# Вход с кодом
# ---------------------------------------------------------------------------------------


class TwoFactorSetupView(CabinetViewMixin, FormView):
    """Включение входа с кодом: ключ и QR-код, затем первый код из приложения."""

    template_name = "accounts/two_factor_setup.html"
    form_class = TwoFactorEnableForm
    section_code = "settings"

    def get_crumbs(self) -> tuple[Crumb, ...]:
        """Путь к странице: кабинет, «Настройки», вход с кодом."""
        return (
            Crumb(title=_("Личный кабинет"), url=CABINET_SECTIONS[0].url),
            Crumb(title=self.section.title, url=self.section.url),
            Crumb(title=_("Вход с кодом")),
        )

    def dispatch(self, request: HttpRequest, *args: Any, **kwargs: Any) -> Any:
        """Уже включённый вход с кодом второй раз не настраивается."""
        user: Any = request.user
        if user.is_authenticated and user.two_factor_enabled:
            return redirect(settings_url("security"))
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        """Ключ, адрес для приложения и QR-код."""
        context = super().get_context_data(**kwargs)
        user = self.current_user
        secret = security.pending_secret(self.request)
        uri = totp.provisioning_uri(secret, user.email, settings.PROJECT_NAME)
        context["page_title"] = _("Вход с кодом")
        context["secret"] = totp.grouped(secret)
        context["uri"] = uri
        context["qr"] = totp.qr_picture(uri)
        return context

    def form_valid(self, form: TwoFactorEnableForm) -> HttpResponse:
        """Код совпал — включить и показать резервные коды один раз."""
        secret = security.pending_secret(self.request)
        step = totp.matching_step(secret, form.cleaned_data["code"])
        if step is None:
            form.add_error(
                "code", _("Код не подошёл. Проверьте время на телефоне и введите новый код.")
            )
            return self.form_invalid(form)
        codes = security.enable_two_factor(self.request, self.current_user, secret, step)
        target = self.request.session.pop(security.PANEL_AFTER_SETUP_KEY, "")
        if not self.current_user.has_panel_access or not is_local_path(self.request, target):
            target = ""
        messages.success(self.request, _("Вход с кодом включён"))
        return _show_codes(self.request, self, codes, next_url=target)


class TwoFactorDisableView(SettingsContextMixin, FormView):
    """Выключение входа с кодом: пароль и действующий код."""

    form_class = TwoFactorDisableForm

    def get(self, request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponse:  # noqa: ARG002
        """Форма живёт на странице раздела."""
        return redirect(settings_url("security"))

    def get_form_kwargs(self) -> dict[str, Any]:
        """Передать форме пользователя."""
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.current_user
        return kwargs

    def form_invalid(self, form: TwoFactorDisableForm) -> HttpResponse:
        """Показать страницу раздела с ошибками формы."""
        return self.render_to_response(self.get_context_data(disable_form=form))

    def form_valid(self, form: TwoFactorDisableForm) -> HttpResponse:
        """С правом панели выключить нельзя; иначе — проверить код и выключить."""
        user = self.current_user
        if user.has_panel_access:
            form.add_error(None, _("С правами панели управления вход с кодом обязателен."))
            return self.form_invalid(form)
        rate = CODE_CHECK_PER_USER
        key = str(user.pk)
        if used("code-check", key) >= rate.limit:
            form.add_error(None, _("Слишком много неверных кодов. Попробуйте через час."))
            return self.form_invalid(form)
        if not security.verify_code(user, form.cleaned_data["code"]):
            allow_key("code-check", key, limit=rate.limit, window=rate.window)
            form.add_error("code", _("Код не подошёл"))
            return self.form_invalid(form)
        security.disable_two_factor(self.request, user)
        messages.success(self.request, _("Вход с кодом выключен"))
        return redirect(settings_url("security"))


class RecoveryCodesView(SettingsContextMixin, FormView):
    """Новый набор резервных кодов вместо прежнего; подтверждается паролем."""

    form_class = PasswordConfirmForm

    def get(self, request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponse:  # noqa: ARG002
        """Форма живёт на странице раздела."""
        return redirect(settings_url("security"))

    def get_form_kwargs(self) -> dict[str, Any]:
        """Передать форме пользователя."""
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.current_user
        return kwargs

    def form_invalid(self, form: PasswordConfirmForm) -> HttpResponse:
        """Показать страницу раздела с ошибками формы."""
        return self.render_to_response(self.get_context_data(codes_form=form))

    def form_valid(self, form: PasswordConfirmForm) -> HttpResponse:  # noqa: ARG002
        """Выпустить коды и показать их один раз; пароль проверила форма."""
        user = self.current_user
        if not user.two_factor_enabled:
            return redirect(settings_url("security"))
        codes = security.renew_recovery_codes(user)
        messages.success(self.request, _("Выпущены новые резервные коды; прежние не действуют"))
        return _show_codes(self.request, self, codes)


def _show_codes(
    request: HttpRequest, view: CabinetViewMixin, codes: list[str], *, next_url: str = ""
) -> HttpResponse:
    """Страница с резервными кодами; адреса у неё нет — обновление кодов не покажет."""
    context = view.cabinet_context()
    context.update(
        page_title=_("Резервные коды"), codes=codes, next_url=next_url or settings_url("security")
    )
    return render(request, "accounts/recovery_codes.html", context)
