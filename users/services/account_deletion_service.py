"""
Deleting an account: asked for in the app, carried out 14 days later unless
the user signs in again first.

The user and player rows are kept as empty shells, so payment records and the
history of the character they were paired with still have something to point
at. Everything personal is removed.
"""

import logging
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from rest_framework_simplejwt.token_blacklist.models import (
    BlacklistedToken,
    OutstandingToken,
)

from character.models import PlayerCharacterLink
from payments.models import UserSubscription
from payments.services import end_active_subscription
from users.models import CustomUser, Waitlist
from users.tasks import match_renewal_to_deletion
from users.utils import send_email_to_users

logger = logging.getLogger("general")

GRACE_PERIOD = timedelta(days=14)

# Related rows to delete, by accessor name. A test checks that every relation
# is either here or deliberately kept.
USER_DATA = [
    "auth_token",
    "emailaddress_set",
    "logins",
    "outstandingtoken_set",  # each token contains the email address
    "reminder_emails",
    "reminder_schedule",
    "socialaccount_set",
    "userpreferencemodel_set",
]
PLAYER_DATA = [
    "activities",
    "activity_catalog",
    "activity_timer",
    "announcement_states",
    "categories",
    "currencies",
    "daily_goal_awards",
    "daily_snapshots",
    "notes",
    "offline_activity_ledgers",
    "projects",
    "skills",
    "tasks",
    "weekly_metrics",
    "xp_mods",
]


@transaction.atomic
def request_deletion(user) -> None:
    """Schedule deletion and sign the user out everywhere."""
    user.pending_delete = True
    user.delete_at = timezone.now() + GRACE_PERIOD
    user.save(update_fields=["pending_delete", "delete_at"])

    # Otherwise a device that stays signed in could go on using the account
    # until it is wiped, never having to sign in and so never cancelling.
    BlacklistedToken.objects.bulk_create(
        [
            BlacklistedToken(token=token)
            for token in OutstandingToken.objects.filter(
                user=user, blacklistedtoken__isnull=True
            )
        ],
        ignore_conflicts=True,
    )

    context = {
        "delete_on": user.delete_at.astimezone(user.timezone).strftime("%-d %B %Y"),
        "login_url": f"{settings.FRONTEND_URL}/login",
        "support_email": settings.SUPPORT_EMAIL,
        "current_year": timezone.now().year,
    }
    transaction.on_commit(
        lambda: send_email_to_users(
            [user],
            "Your account will be deleted in 14 days",
            "emails/account_deletion_scheduled",
            context,
        ),
        # Already scheduled by now, so don't report a failure to queue the
        # email as a failure to delete the account.
        robust=True,
    )
    _queue_renewal_change(user)
    logger.info(f"[DELETE ACCOUNT] User {user.id} scheduled for deletion.")


def cancel_deletion(user) -> None:
    """Called whenever someone signs in; does nothing if none is scheduled."""
    cancelled = CustomUser.objects.filter(pk=user.pk, delete_at__isnull=False).update(
        pending_delete=False, delete_at=None
    )
    user.pending_delete = False
    user.delete_at = None
    if cancelled:
        _queue_renewal_change(user)
        logger.info(f"[DELETE ACCOUNT] User {user.id} signed in; deletion cancelled.")


def _queue_renewal_change(user) -> None:
    # In the background, so a problem reaching Stripe can't stop someone
    # deleting their account or signing in.
    if UserSubscription.active_for_user(user) is not None:
        transaction.on_commit(
            lambda: match_renewal_to_deletion.delay(user.pk), robust=True
        )


def wipe_due_accounts() -> int:
    """Wipe every account whose 14 days are up. Returns how many."""
    due = CustomUser.objects.filter(pending_delete=True, delete_at__lte=timezone.now())
    wiped = 0
    for pk in list(due.values_list("pk", flat=True)):
        try:
            # All or nothing for each account. One that fails (Stripe being
            # down, say) is still due, so it is tried again the next day.
            with transaction.atomic():
                # Checked again under the lock, in case they just signed in.
                user = due.select_for_update().filter(pk=pk).first()
                if user is not None:
                    _wipe(user)
                    wiped += 1
        except Exception:
            logger.exception(f"[DELETE ACCOUNT] Failed to wipe user {pk}")
    return wiped


def _delete_related(instance, names) -> None:
    for relation in instance._meta.related_objects:
        if relation.get_accessor_name() in names:
            relation.related_model._base_manager.filter(
                **{relation.field.name: instance}
            ).delete()


def _wipe(user) -> None:
    Waitlist.objects.filter(email__iexact=user.email).delete()

    player = getattr(user, "player", None)
    if player is not None:
        _delete_related(player, PLAYER_DATA)
        player.tutorial_steps_seen.clear()
        PlayerCharacterLink.deactivate_active_links(player=player)
        player.name = f"Deleted User {user.id}"
        player.bio = ""
        player.onboarding_step = 0
        player.xp = 0
        player.level = 1
        player.last_seen = None
        player.login_moment_seen_on = None
        player.active_connections = 0
        player.is_online = False
        player.is_deleted = True
        player.deleted_at = timezone.now()
        player.save()

    _delete_related(user, USER_DATA)
    user.groups.clear()
    user.user_permissions.clear()
    user.email = f"deleted_user_{user.id}"
    user.first_name = ""
    user.last_name = ""
    user.date_of_birth = None
    user.timezone = "UTC"
    user.set_unusable_password()
    user.is_active = False
    user.is_staff = False
    user.is_superuser = False
    user.is_confirmed = False
    user.pending_delete = False
    user.delete_at = None
    user.last_login = None
    user.email_unsubscribe_token = None
    user.save()

    # Last, because it can't be undone if something above fails.
    end_active_subscription(user)
    logger.info(f"[DELETE ACCOUNT] User {user.id} was wiped.")
