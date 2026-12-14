"""Проверки переходов кабинета, сохранённого и связанных обращений."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.accounts import security, totp
from apps.accounts.constants import ROLE_EDITOR
from apps.accounts.models import User
from apps.catalog.models import Territory
from apps.core import secretbox
from apps.feedback.constants import TicketStatus
from apps.feedback.models import Ticket
from apps.userdata.models import Dataset, Study
from apps.warehouse.duckdb_client import WarehouseNotBuiltError
from apps.workspace.models import Favorite, SavedQuery

pytestmark = [pytest.mark.integration, pytest.mark.django_db]


def test_editor_resumes_original_page_after_enabling_code(client: Client, make_user: Any) -> None:
    """Настройка кода сохраняет адрес панельной страницы с её отбором."""
    editor = make_user(roles=(ROLE_EDITOR,))
    client.force_login(editor)
    target = f"{reverse('dashboard:ticket-list')}?status=open"
    entrance = client.get(target)
    assert entrance.url.endswith("#settings-security")
    client.get(reverse("accounts:two-factor"))
    sealed = client.session[security.SETUP_SESSION_KEY]
    secret = secretbox.unseal(sealed, f"{security.SETUP_SESSION_KEY}:{editor.pk}")
    code = totp.code_at(secret, totp.current_step())
    response = client.post(reverse("accounts:two-factor"), {"code": code})
    assert response.context["next_url"] == target
    assert security.PANEL_AFTER_SETUP_KEY not in client.session
    assert client.get(target).status_code == 200


def test_news_keeps_previous_visit_when_warehouse_is_unavailable(
    member_client: Client, member: User, reference_seed: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Недоступность новостей видна и не поглощает отметку новых выпусков."""
    Favorite.objects.create(user=member, territory=Territory.objects.get(code="RU-TA"))

    def unavailable() -> None:
        raise WarehouseNotBuiltError(Path("missing.duckdb"))

    monkeypatch.setattr("apps.workspace.updates.release_editions", unavailable)
    response = member_client.get(reverse("accounts:dashboard"))
    assert response.status_code == 200
    assert response.context["news_unavailable"]
    assert "Обновления временно недоступны" in response.content.decode()
    member.refresh_from_db()
    assert member.updates_seen_at is None


def test_recent_work_reflects_opening(member_client: Client, member: User, warehouse: Any) -> None:
    """Открытые владельцем исследование и таблица поднимаются в «Продолжить»."""
    table = Dataset.objects.create(owner=member, title="Таблица")
    study = Study.objects.create(owner=member, title="Ранее открытая работа")
    Study.objects.filter(pk=study.pk).update(updated_at=timezone.now() - timedelta(days=30))
    for index in range(6):
        Study.objects.create(owner=member, title=f"Работа {index}")
    assert member_client.get(reverse("userdata:study", args=[study.public_id])).status_code == 200
    assert member_client.get(reverse("userdata:dataset", args=[table.public_id])).status_code == 200
    response = member_client.get(reverse("accounts:dashboard"))
    titles = [tile.title for tile in response.context["continue_tiles"]]
    assert titles[:2] == [table.title, study.title]


def test_saved_filters_reach_second_page_and_survive_remove_restore(
    member_client: Client, member: User, reference_seed: None
) -> None:
    """Поиск по пометкам, сортировка, удаление и отмена сохраняют параметры списка."""
    for index in range(30):
        SavedQuery.objects.create(
            user=member, title=f"Сравнение {index:02}", description="Оценить рост", target="compare"
        )
    SavedQuery.objects.create(user=member, title="Другая запись", target="compare")
    params = {"kind": "compare", "sort": "title", "q": "оценить РОСТ", "page": "2"}
    response = member_client.get(reverse("workspace:saved"), params)
    assert response.context["total"] == 30
    assert [tile.title for tile in response.context["tiles"]] == [
        f"Сравнение {index:02}" for index in range(24, 30)
    ]
    query = SavedQuery.objects.get(title="Сравнение 24")
    remove = member_client.post(reverse("workspace:query-delete", args=[query.public_id]), params)
    assert parse_qs(urlsplit(remove.url).query) == {
        **{key: [value] for key, value in params.items()},
        "removed": ["1"],
    }
    restore = member_client.post(reverse("workspace:restore"), params, follow=True)
    assert restore.context["tiles"][0].title == "Сравнение 24"
    assert restore.context["saved_state"] == params


def test_empty_kind_stays_selected(
    member_client: Client, member: User, reference_seed: None
) -> None:
    """Пустой отбор не подменяется остальными записями."""
    SavedQuery.objects.create(user=member, title="Сохранённый вид", target="map")
    response = member_client.get(reverse("workspace:saved"), {"kind": "territory"})
    assert response.context["kind"] == "territory"
    assert not response.context["tiles"]


def test_follow_up_is_linked_only_to_own_completed_ticket(
    member_client: Client, member: User, make_user: Any
) -> None:
    """Уточнение связывает два обращения, а у другого аккаунта форма закрыта."""
    source = Ticket.objects.create(
        author=member,
        subject="Первый вопрос",
        contact_name=member.full_name,
        contact_email=member.email,
        status=TicketStatus.ANSWERED,
    )
    route = reverse("feedback:follow-up", args=[source.public_id])
    form = member_client.get(route).context["form"]
    assert str(source.pk) in form.initial["subject"]
    payload = {
        "subject": form.initial["subject"],
        "body": "Уточните, пожалуйста, за какой период.",
        "topic": source.topic,
        "consent": "1",
    }
    assert member_client.post(route, payload).status_code == 302
    follow_up = Ticket.objects.get(previous_ticket=source)
    assert follow_up.author == member
    detail = member_client.get(follow_up.cabinet_url)
    assert detail.context["previous_ticket"] == source
    member_client.force_login(make_user(email="other-member@example.com"))
    assert member_client.get(route).status_code == 404
    assert member_client.post(route, payload).status_code == 404
    assert Ticket.objects.filter(previous_ticket=source).count() == 1


def test_personal_workspace(
    member_client: Client, member: User, make_user: Any, warehouse: Any
) -> None:
    """Закрепление — только своей работы. Настройки и отборы независимы от него."""
    path = reverse("accounts:dashboard")
    own = Study.objects.create(owner=member, title="Доходы")
    foreign = Study.objects.create(owner=make_user(), title="Чужие доходы")
    for number in range(4):
        Study.objects.create(owner=member, title=f"Расходы {number}")
    member_client.post(path, {"action": "pin", "work": str(foreign.public_id)})
    member_client.post(path, {"action": "pin", "work": str(own.public_id)})
    options = {
        "first": "recent",
        "layout": "list",
        "recent": 3,
        "table": "period",
        "shortcuts": ["maps:choropleth", "userdata:index"],
    }
    assert member_client.post(path, options).status_code == 302
    response = member_client.get(path)
    assert response.context["overview_sections"][0] == "recent"
    assert len(response.context["continue_tiles"]) == 3
    assert response.context["continue_tiles"][0].title == own.title
    assert response.context["continue_tiles"][0].pinned
    filtered = member_client.get(path, {"q": "доходы", "kind": "study"})
    assert [tile.title for tile in filtered.context["continue_tiles"]] == [own.title]
    assert len(member_client.get(path, {"page": 2}).context["continue_tiles"]) == 2
    invalid = member_client.post(path, {**options, "shortcuts": ["dashboard:index"]})
    assert invalid.context["preferences_form"].errors
    member_client.post(path, {"action": "reset"})
    member.refresh_from_db()
    assert member.preferences == {"pins": [str(own.public_id)]}
    member_client.post(path, {"action": "unpin", "work": str(own.public_id)})
    member.refresh_from_db()
    assert not member.preferences["pins"]
