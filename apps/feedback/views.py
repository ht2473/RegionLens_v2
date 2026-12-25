"""Форма обращения, открытая без входа, подтверждение приёма и свои обращения в кабинете."""

from __future__ import annotations

from functools import cached_property
from typing import Any, cast

from django.contrib.auth.mixins import LoginRequiredMixin
from django.db.models import QuerySet
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils.translation import gettext_lazy as _
from django.views.generic import DetailView, FormView, ListView, TemplateView

from apps.accounts.cabinet import CabinetViewMixin
from apps.accounts.models import User
from apps.core.documents import TICKET_TRACE_DAYS
from apps.core.navigation import Crumb
from apps.core.views import BreadcrumbMixin

from . import services
from .constants import TicketTopic
from .forms import FeedbackForm
from .models import Ticket


class FeedbackCreateView(BreadcrumbMixin, FormView):
    """Форма обратной связи; адрес исходной страницы передаётся скрытым полем."""

    template_name = "feedback/feedback_form.html"
    form_class = FeedbackForm

    @cached_property
    def previous_ticket(self) -> Ticket | None:
        """Предыдущее обращение при уточнении."""
        return None

    def get_crumbs(self) -> tuple[Crumb, ...]:
        """Путь к странице."""
        return (Crumb(title=_("Обратная связь")),)

    def get_form_kwargs(self) -> dict[str, Any]:
        """Передать форме текущего пользователя для подстановки его данных."""
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.request.user
        return kwargs

    def get_initial(self) -> dict[str, Any]:
        """Подставить тему, если она задана ссылкой со страницы данных."""
        initial = super().get_initial()
        topic = self.request.GET.get("topic", "")
        if topic in TicketTopic.values:
            initial["topic"] = topic
        if self.previous_ticket is not None:
            initial["topic"] = self.previous_ticket.topic
            initial["subject"] = _("Уточнение к обращению № %(number)s") % {
                "number": self.previous_ticket.pk
            }
        return initial

    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        """Дополнить контекст сведениями о порядке рассмотрения обращений."""
        context = super().get_context_data(**kwargs)
        context["page_title"] = _("Обратная связь")
        context["topics"] = TicketTopic.choices
        source = (
            self.request.POST.get("page_url", "")
            if self.request.method == "POST"
            else self.request.META.get("HTTP_REFERER", "")
        )
        context["source_page"] = services.source_path(self.request, source)
        context["ticket_trace_days"] = TICKET_TRACE_DAYS
        context["previous_ticket"] = self.previous_ticket
        return context

    def form_valid(self, form: FeedbackForm) -> HttpResponse:
        """Принять обращение и показать страницу подтверждения."""
        try:
            services.check_rate_limit(self.request)
        except services.RateLimitExceededError as error:
            form.add_error(None, str(error))
            return self.form_invalid(form)

        ticket = services.create_ticket(
            self.request,
            contact_name=form.cleaned_data["contact_name"],
            contact_email=form.cleaned_data["contact_email"],
            topic=form.cleaned_data["topic"],
            subject=form.cleaned_data["subject"],
            body=form.cleaned_data["body"],
            page_url=self.request.POST.get("page_url", ""),
            previous_ticket=self.previous_ticket,
        )

        self.request.session["feedback_ticket"] = str(ticket.public_id)
        return redirect("feedback:sent")


class FeedbackFollowUpView(LoginRequiredMixin, FeedbackCreateView):
    """Уточняющий вопрос к завершённому обращению владельца."""

    @cached_property
    def previous_ticket(self) -> Ticket:
        return get_object_or_404(
            Ticket.objects.for_user(cast(User, self.request.user)).closed(),
            public_id=self.kwargs["public_id"],
        )


class FeedbackSentView(BreadcrumbMixin, TemplateView):
    """Страница подтверждения с номером обращения: обновление не отправляет его повторно."""

    template_name = "feedback/feedback_sent.html"

    def get(self, request: HttpRequest, *_args: Any, **_kwargs: Any) -> HttpResponse:
        """Подтверждать только обращение из текущего сеанса."""
        public_id = request.session.get("feedback_ticket")
        if not public_id:
            return redirect("feedback:create")
        ticket = Ticket.objects.filter(public_id=public_id).first()
        if ticket is None or (ticket.author_id and ticket.author_id != request.user.pk):
            return redirect("feedback:create")
        return self.render_to_response(self.get_context_data(ticket=ticket))

    def get_crumbs(self) -> tuple[Crumb, ...]:
        """Путь к странице."""
        return (
            Crumb(title=_("Обратная связь"), url=reverse("feedback:create")),
            Crumb(title=_("Обращение принято")),
        )

    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        """Показать принятое обращение, если оно есть в текущем сеансе."""
        context = super().get_context_data(**kwargs)
        context["page_title"] = _("Обращение принято")
        return context


# ---------------------------------------------------------------------------------------
# Обращения в личном кабинете
# ---------------------------------------------------------------------------------------


class MyTicketsView(CabinetViewMixin, ListView):
    """Обращения, отправленные из учётной записи: состояние и ответ."""

    template_name = "feedback/my_tickets.html"
    context_object_name = "tickets"
    section_code = "tickets"
    paginate_by = 20

    def get_queryset(self) -> QuerySet[Ticket]:
        """Свои обращения, новые сверху."""
        return Ticket.objects.for_user(self.current_user).order_by("-created_at")

    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        """Сколько ждут ответа."""
        context = super().get_context_data(**kwargs)
        context["waiting"] = Ticket.objects.for_user(self.current_user).open().count()
        return context


class MyTicketDetailView(CabinetViewMixin, DetailView):
    """Обращение и ответ на него; чужое обращение — «не найдено»."""

    template_name = "feedback/my_ticket_detail.html"
    context_object_name = "ticket"
    section_code = "tickets"
    slug_field = "public_id"
    slug_url_kwarg = "public_id"

    def get_queryset(self) -> QuerySet[Ticket]:
        """Только свои обращения."""
        return Ticket.objects.for_user(self.current_user).select_related("previous_ticket")

    def get_crumbs(self) -> tuple[Crumb, ...]:
        """Путь к странице: кабинет, обращения, номер."""
        return (
            Crumb(title=_("Личный кабинет"), url=reverse("accounts:dashboard")),
            Crumb(title=self.section.title, url=self.section.url),
            Crumb(title=_("Обращение № %(number)s") % {"number": self.object.pk}),
        )

    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        """Заголовок страницы — тема обращения."""
        context = super().get_context_data(**kwargs)
        context["page_title"] = self.object.subject
        context["source_page"] = services.source_path(self.request, self.object.page_url)
        previous = self.object.previous_ticket
        if previous is not None and previous.author_id == self.current_user.pk:
            context["previous_ticket"] = previous
        return context
