"""
Scheduled reminder emails.

Every few minutes `queue_due_reminders` finds schedules whose slot has come
round, decides whether to send, and moves each to its next slot. "A day" is the
user's logical day (progression.day_boundaries), as it is for streaks.
"""

import logging
import secrets
from datetime import date, datetime, timedelta, timezone as dt_timezone
from typing import Optional

from django.conf import settings
from django.db import transaction
from django.template.loader import render_to_string
from django.utils import timezone

from progression.day_boundaries import (
    current_logical_date,
    day_settings,
    logical_date_for,
)
from users.models import ReminderEmail, ReminderSchedule, UserLogin
from users.reminder_copy import BODIES, SUBJECTS, choose_variants
from users.services.email_unsubscribe_service import (
    build_unsubscribe_headers,
    build_unsubscribe_url,
)

logger = logging.getLogger("general")

# A slot missed by more than this (worker outage, switch off) is dropped, so
# nobody gets a morning email in the evening.
STALE_AFTER = timedelta(hours=3)
KEEP_RECORDS_FOR = timedelta(days=365)


def reminders_live_for(user) -> bool:
    from core.models import GameSettings

    rollout = GameSettings.current().reminder_emails_rollout
    if rollout == GameSettings.ReminderRollout.ALL:
        return True
    if rollout == GameSettings.ReminderRollout.TESTERS:
        return user.groups.filter(name="Testers").exists()
    return False


# --- Schedule -------------------------------------------------------------


def next_slot_after(schedule: ReminderSchedule, day: date) -> datetime:
    """
    The first slot after the user's local calendar date `day`.

    Built from wall-clock time each time rather than by adding hours to the
    last slot, so 9am stays 9am when the clocks change.
    """
    if schedule.interval_days == ReminderSchedule.Interval.WEEKLY:
        weekday = schedule.weekday if schedule.weekday is not None else day.weekday()
        days = (weekday - day.weekday()) % 7 or 7
    else:
        days = schedule.interval_days

    tz, _ = day_settings(schedule.user)
    slot = datetime.combine(day + timedelta(days=days), schedule.send_time, tzinfo=tz)
    return slot.astimezone(dt_timezone.utc)


def _advance(schedule: ReminderSchedule, now: datetime) -> datetime:
    """The next slot still to come, keeping the rhythm of the one just handled."""
    assert schedule.next_send_at is not None
    tz, _ = day_settings(schedule.user)
    slot = schedule.next_send_at
    while slot <= now:
        slot = next_slot_after(schedule, slot.astimezone(tz).date())
    return slot


def reschedule(schedule: ReminderSchedule) -> None:
    """
    Set `next_send_at` afresh after a visit or a settings change (not saved).

    Counted from today: the user is here now, so today needs no reminder.
    """
    if (
        not schedule.enabled
        or schedule.paused_at is not None
        or schedule.notice_seen_at is None
    ):
        schedule.next_send_at = None
        return
    tz, _ = day_settings(schedule.user)
    today = timezone.now().astimezone(tz).date()
    schedule.next_send_at = next_slot_after(schedule, today)


def _start_afresh(schedule: ReminderSchedule) -> None:
    schedule.paused_at = None
    schedule.engaged_from = current_logical_date(schedule.user)
    reschedule(schedule)


def handle_visit(user) -> None:
    """On a visit: create the user's schedule if due one, or end a pause."""
    schedule = ReminderSchedule.objects.filter(user=user).first()
    if schedule is None:
        if reminders_live_for(user):
            # Someone who turned the 7-day email off has already answered.
            wants_email = user.preferences["notifications__inactivity_reminder_emails"]
            ReminderSchedule.objects.get_or_create(
                user=user, defaults={"enabled": wants_email}
            )
    elif schedule.paused_at is not None:
        schedule.user = user
        _start_afresh(schedule)
        schedule.save()


def mark_notice_seen(schedule: ReminderSchedule) -> None:
    """The user has been told about reminders, so they may now start."""
    if schedule.notice_seen_at is None:
        schedule.notice_seen_at = timezone.now()
        _start_afresh(schedule)
        schedule.save()


def update_settings(schedule: ReminderSchedule, changes: dict) -> None:
    """Apply validated changes made by the user."""
    turning_on = changes.get("enabled") and not schedule.enabled
    for field, value in changes.items():
        setattr(schedule, field, value)

    if schedule.interval_days != ReminderSchedule.Interval.WEEKLY:
        schedule.weekday = None
    elif schedule.weekday is None:
        tz, _ = day_settings(schedule.user)
        schedule.weekday = timezone.now().astimezone(tz).weekday()

    # Someone changing these settings doesn't need the notice about them.
    if turning_on or schedule.notice_seen_at is None:
        schedule.notice_seen_at = schedule.notice_seen_at or timezone.now()
        _start_afresh(schedule)
    else:
        reschedule(schedule)
    schedule.save()


def handle_timezone_change(user) -> None:
    schedule = ReminderSchedule.objects.filter(user=user).first()
    if schedule is not None:
        schedule.user = user
        reschedule(schedule)
        schedule.save()


def turn_off(user) -> None:
    ReminderSchedule.objects.filter(user=user).update(enabled=False, next_send_at=None)


# --- Scan -----------------------------------------------------------------


def _visited_on(user, day: date) -> bool:
    return UserLogin.objects.filter(user=user, logical_date=day).exists()


def _last_engaged_on(schedule: ReminderSchedule) -> Optional[date]:
    """Latest of the last visit, the last click, and the clock starting afresh."""
    user = schedule.user
    last_visit = (
        UserLogin.objects.filter(user=user, logical_date__isnull=False)
        .order_by("-logical_date")
        .values_list("logical_date", flat=True)
        .first()
    )
    last_click = (
        ReminderEmail.objects.filter(user=user, clicked_at__isnull=False)
        .order_by("-clicked_at")
        .values_list("clicked_at", flat=True)
        .first()
    )
    days = [schedule.engaged_from, last_visit]
    if last_click is not None:
        days.append(logical_date_for(user, last_click))
    return max((day for day in days if day is not None), default=None)


def _due_schedules(now: datetime):
    from core.models import GameSettings

    due = ReminderSchedule.objects.filter(
        enabled=True,
        paused_at__isnull=True,
        notice_seen_at__isnull=False,
        next_send_at__lte=now,
        user__is_active=True,
        user__is_confirmed=True,
        user__pending_delete=False,
        # Set as soon as someone asks for their account to be deleted.
        user__delete_at__isnull=True,
    )
    rollout = GameSettings.current().reminder_emails_rollout
    if rollout == GameSettings.ReminderRollout.ALL:
        return due
    if rollout == GameSettings.ReminderRollout.TESTERS:
        return due.filter(user__groups__name="Testers")
    return due.none()


def _handle_slot(schedule: ReminderSchedule, now: datetime) -> bool:
    """Deal with one due slot. Returns whether a reminder was queued."""
    from core.models import GameSettings

    assert schedule.next_send_at is not None
    user = schedule.user
    slot = schedule.next_send_at
    # The slot's own day, not today's date: with a 02:00 day start, a 01:00
    # reminder belongs to the day before.
    day = logical_date_for(user, slot)

    last_engaged = _last_engaged_on(schedule)
    pause_after = GameSettings.current().reminder_pause_after_days
    if last_engaged is not None and (day - last_engaged).days >= pause_after:
        schedule.paused_at = now
        schedule.next_send_at = None
        schedule.save()
        return False

    schedule.next_send_at = _advance(schedule, now)
    schedule.save()

    if (
        now - slot > STALE_AFTER
        or _visited_on(user, day)
        or ReminderEmail.objects.filter(user=user, logical_date=day).exists()
    ):
        return False

    last = ReminderEmail.objects.filter(user=user, sent_at__isnull=False).first()
    subject, body = choose_variants(
        last and last.subject_variant, last and last.body_variant
    )
    reminder = ReminderEmail.objects.create(
        user=user,
        logical_date=day,
        key=secrets.token_urlsafe(32),
        subject_variant=subject,
        body_variant=body,
    )

    from users.tasks import send_reminder_email_task

    # Only the row's ID, so no address is stored in the task queue.
    transaction.on_commit(lambda: send_reminder_email_task.delay(reminder.pk))
    return True


def queue_due_reminders() -> int:
    """Handle every due slot; returns how many reminders were queued."""
    now = timezone.now()
    due_ids = list(
        _due_schedules(now).order_by("next_send_at").values_list("pk", flat=True)
    )

    queued = 0
    for pk in due_ids:
        try:
            # One transaction each, so one bad row can't undo the others.
            with transaction.atomic():
                schedule = (
                    # Filtered again under the lock: an overlapping scan may
                    # have dealt with this one already.
                    ReminderSchedule.objects.select_for_update(
                        skip_locked=True, of=("self",)
                    )
                    .select_related("user")
                    .filter(pk=pk, next_send_at__lte=now, enabled=True)
                    .first()
                )
                if schedule is not None and _handle_slot(schedule, now):
                    queued += 1
        except Exception:
            logger.exception(f"[REMINDERS] Failed to handle schedule {pk}")
    return queued


# --- Sending --------------------------------------------------------------


def send_reminder(reminder_id: int) -> bool:
    """
    Send one queued reminder, unless something changed while it waited.

    If the worker dies between the mail server accepting it and `sent_at`
    being saved, a retry can send it twice. Rare, and accepted.
    """
    from users.tasks import _send_email_message

    reminder = (
        ReminderEmail.objects.select_related("user", "user__reminder_schedule")
        .filter(pk=reminder_id, sent_at__isnull=True)
        .first()
    )
    if reminder is None:
        return False

    user = reminder.user
    if (
        timezone.now() - reminder.created_at > STALE_AFTER
        or not user.is_active
        or user.delete_at is not None
        or not user.reminder_schedule.enabled
        or not reminders_live_for(user)
        or _visited_on(user, reminder.logical_date)
    ):
        return False

    context = {
        "body": BODIES[reminder.body_variant],
        "open_url": f"{settings.FRONTEND_URL}/?r={reminder.key}",
        "settings_url": f"{settings.FRONTEND_URL}/account",
        "unsubscribe_url": build_unsubscribe_url(user),
        "current_year": timezone.now().year,
    }
    _send_email_message(
        subject=SUBJECTS[reminder.subject_variant],
        plain_message=render_to_string("emails/reminder.txt", context),
        html_message=render_to_string("emails/reminder.html", context),
        from_email=settings.REMINDER_FROM_EMAIL,
        recipient_list=[user.email],
        headers={
            "Reply-To": settings.SUPPORT_EMAIL,
            **build_unsubscribe_headers(user),
        },
    )
    ReminderEmail.objects.filter(pk=reminder.pk).update(sent_at=timezone.now())
    return True


def record_click(key: str) -> None:
    """First click only. Reveals nothing about whether the key exists."""
    if key:
        ReminderEmail.objects.filter(
            key=key, sent_at__isnull=False, clicked_at__isnull=True
        ).update(clicked_at=timezone.now())


def prune_old_reminders() -> int:
    cutoff = timezone.now() - KEEP_RECORDS_FOR
    deleted, _ = ReminderEmail.objects.filter(created_at__lt=cutoff).delete()
    return deleted
