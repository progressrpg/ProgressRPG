"""
Unsubscribing from reminder emails without signing in.

The token identifies whose reminders to stop and does nothing else. It is
separate from any per-email key so that links in old emails keep working.
"""

import secrets

from django.conf import settings
from django.urls import reverse

from users.models import CustomUser


def get_unsubscribe_token(user) -> str:
    if not user.email_unsubscribe_token:
        # Conditional, so two emails prepared at once can't replace each
        # other's token and break the link already sent.
        CustomUser.objects.filter(
            pk=user.pk, email_unsubscribe_token__isnull=True
        ).update(email_unsubscribe_token=secrets.token_urlsafe(32))
        user.refresh_from_db(fields=["email_unsubscribe_token"])
    return user.email_unsubscribe_token


def build_unsubscribe_url(user) -> str:
    """The page that asks for confirmation; opening it changes nothing."""
    return f"{settings.FRONTEND_URL}/unsubscribe/{get_unsubscribe_token(user)}"


def build_unsubscribe_headers(user) -> dict[str, str]:
    """`List-Unsubscribe` headers, with one-click (RFC 8058) when possible."""
    if not settings.PUBLIC_API_URL:
        return {"List-Unsubscribe": f"<{build_unsubscribe_url(user)}>"}

    path = reverse("reminder_unsubscribe_one_click", args=[get_unsubscribe_token(user)])
    return {
        "List-Unsubscribe": f"<{settings.PUBLIC_API_URL}{path}>",
        "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
    }


def unsubscribe(token: str) -> bool:
    """Turn off reminder emails. Returns whether the token matched anyone."""
    if not token:
        return False
    user = CustomUser.objects.filter(email_unsubscribe_token=token).first()
    if user is None:
        return False
    from users.services import reminder_service

    user.preferences["notifications__inactivity_reminder_emails"] = False
    reminder_service.turn_off(user)
    return True
