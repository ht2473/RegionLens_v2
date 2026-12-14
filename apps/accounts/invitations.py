"""Выдача и однократное принятие приглашения."""

from __future__ import annotations

from django.conf import settings
from django.core import signing
from django.db import IntegrityError, transaction
from django.http import HttpRequest
from django.urls import reverse
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac
from django.utils.translation import gettext as _

from apps.core.documents import CONSENT_REVISION

from .models import User
from .services import send_account_mail

SALT = "apps.accounts.invitation"
INVITATION_SESSION_KEY = "showcase_invitation"


class InvitationError(Exception):
    """Приглашение нельзя выдать или принять."""


def _mark(user: User) -> str:
    return salted_hmac(SALT, user.password, algorithm="sha256").hexdigest()


def _pending(user: User) -> bool:
    return user.is_active and user.email_confirmed_at is None and not user.has_usable_password()


def send_invitation(request: HttpRequest, email: str) -> str:
    """Выдать новую ссылку на свободный адрес или перевыпустить приглашение."""
    email = email.strip().lower()
    try:
        with transaction.atomic():
            user = User.objects.select_for_update().filter(email__iexact=email).first()
            if user is None:
                user = User.objects.create_user(
                    email=email, full_name=email[:180], email_confirmed_at=None
                )
            elif not _pending(user):
                raise InvitationError(_("Этот адрес уже связан с учётной записью."))
            else:
                user.set_unusable_password()
                user.created_at = timezone.now()
                user.save(update_fields=["password", "created_at", "updated_at"])
            token = signing.dumps({"user": user.pk, "mark": _mark(user)}, salt=SALT)
    except IntegrityError as error:
        if not User.objects.filter(email__iexact=email).exists():
            raise
        raise InvitationError(_("Для этого адреса уже создаётся учётная запись.")) from error
    path = reverse("accounts:accept-invitation", kwargs={"token": token})
    link = request.build_absolute_uri(path)
    return send_account_mail(request, user, "invitation", _("Доступ к RegionLens"), link=link)


def invited_user(token: str, *, lock: bool = False) -> User:
    """Найти ожидающую подтверждения запись по действующей ссылке."""
    invalid = _("Приглашение недействительно или истекло.")
    try:
        payload = signing.loads(token, salt=SALT, max_age=settings.PASSWORD_RESET_TIMEOUT)
    except signing.BadSignature as error:
        raise InvitationError(invalid) from error
    users = User.objects.select_for_update() if lock else User.objects.all()
    user = users.filter(pk=payload["user"]).first()
    if user is None or not _pending(user):
        raise InvitationError(invalid)
    if not constant_time_compare(payload["mark"], _mark(user)):
        raise InvitationError(invalid)
    return user


def has_invitation_session(request: HttpRequest) -> bool:
    """Проверить, что открытое в этом браузере приглашение ещё действует."""
    token = request.session.get(INVITATION_SESSION_KEY)
    if not token:
        return False
    try:
        invited_user(token)
    except InvitationError:
        request.session.pop(INVITATION_SESSION_KEY, None)
        return False
    return True


@transaction.atomic
def accept_invitation(token: str, *, password: str, full_name: str) -> None:
    """Задать пароль, подтвердить адрес и сохранить согласие."""
    user = invited_user(token, lock=True)
    user.set_password(password)
    user.full_name = full_name.strip()
    user.email_confirmed_at = user.consent_at = timezone.now()
    user.consent_revision = CONSENT_REVISION
    user.save(
        update_fields=[
            "password",
            "full_name",
            "email_confirmed_at",
            "consent_at",
            "consent_revision",
            "updated_at",
        ]
    )
