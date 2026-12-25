"""Доступ к закрытой витрине и выдача учётной записи по почте."""

from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from django.test import Client
from django.urls import reverse

from apps.accounts.constants import ROLE_USER
from apps.accounts.models import User
from apps.core.visits import mask_tokens
from tests.integration.test_account_protection import (
    OTHER_PASSWORD,
    link_from,
    registration,
    sign_in,
)

pytestmark = [pytest.mark.integration, pytest.mark.django_db]


@pytest.fixture(autouse=True)
def private_showcase(settings: Any) -> None:
    settings.PRIVATE_SHOWCASE = True


@pytest.mark.parametrize(
    "path",
    [
        "/ru/",
        "/en/",
        "/ru/about/",
        "/en/methodology/",
        "/ru/showcase/sight/?place=RU-TA",
        "/s/test-token/",
        "/ru/documents/",
        "/ru/data.csv",
        "/ru/map/",
        "/ru/cabinet/",
        "/ru/manage/",
        "/ru/manage/visits/days.csv",
        "/ru/privacy/",
        "/en/privacy/",
        "/ru/terms/",
        "/en/consent/",
    ],
)
def test_vitrine_requires_session(client: Client, path: str) -> None:
    response = client.get(path)
    assert response.status_code == 302
    assert parse_qs(urlsplit(response["Location"]).query)["next"] == [path]
    assert "no-store" in response["Cache-Control"]
    assert response["X-Robots-Tag"] == "noindex, nofollow"


def test_api_and_service_routes(client: Client, member: User) -> None:
    assert client.get("/api/v1/territories/").status_code == 403
    assert client.get("/api/schema/").status_code == 403
    assert client.get("/sitemap.xml").status_code == 404
    assert b"Disallow: /\n" in client.get("/robots.txt").content
    assert client.get("/healthz").status_code == 200
    fragment = client.get("/en/about/", headers={"HX-Request": "true"})
    assert fragment["HX-Redirect"].startswith("/en/login/")
    client.force_login(member)
    assert client.get("/api/v1/territories/").status_code == 200
    assert client.get("/ru/about/").status_code == 200
    assert client.get(reverse("core:privacy")).status_code == 200


def test_registration_cannot_be_submitted_directly(client: Client) -> None:
    url = reverse("accounts:register")
    assert client.get(url).status_code == 404
    assert client.post(url, registration("stranger@example.com")).status_code == 404
    assert not User.objects.filter(email="stranger@example.com").exists()


def test_invitation_and_recovery(admin_panel_client: Client, mailoutbox: list[Any]) -> None:
    email = "invitee@example.com"
    invite_url = reverse("dashboard:user-invite")
    guest = Client()
    documents = [reverse(f"core:{name}") for name in ("privacy", "terms", "consent")]
    assert guest.post(invite_url, {"email": email}).status_code == 302
    assert not mailoutbox
    assert admin_panel_client.post(invite_url, {"email": email}).status_code == 302
    assert guest.get(link_from(mailoutbox[0])).status_code == 200
    assert admin_panel_client.post(invite_url, {"email": email}).status_code == 302
    assert all(guest.get(url).status_code == 302 for url in documents)
    assert [message.to for message in mailoutbox] == [[email], [email]]
    stale, fresh = (link_from(message) for message in mailoutbox)
    assert guest.get(stale).status_code == 400
    assert guest.get(fresh, HTTP_ACCEPT_LANGUAGE="en").status_code == 200
    assert all(guest.get(url).status_code == 200 for url in documents)
    assert all(Client().get(url).status_code == 302 for url in documents)
    assert "/invite/*/" in mask_tokens(fresh)
    assert guest.post(fresh, registration("other@example.com")).status_code == 302
    assert all(guest.get(url).status_code == 302 for url in documents)
    account = User.objects.get(email=email)
    assert account.email_confirmed_at is not None
    assert account.consent_at is not None
    assert account.groups.get().name == ROLE_USER
    assert guest.post(fresh, registration(email)).status_code == 400
    assert sign_in(guest, email).status_code == 302
    assert guest.get(reverse("dashboard:user-list")).status_code == 403
    guest.logout()
    assert guest.post(reverse("accounts:password-reset"), {"email": email}).status_code == 302
    assert len(mailoutbox) == 3
    page = guest.get(link_from(mailoutbox[-1]), follow=True)
    assert page.status_code == 200
    form_url = page.request["PATH_INFO"]
    assert (
        guest.post(
            form_url, {"new_password1": OTHER_PASSWORD, "new_password2": OTHER_PASSWORD}
        ).status_code
        == 302
    )
    account.refresh_from_db()
    assert account.check_password(OTHER_PASSWORD)
