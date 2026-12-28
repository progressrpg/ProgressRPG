"""
Fill in days a player was here but has no `UserLogin` row.

Until logins were recorded on every visit, only typing a password counted, so
players on remembered sessions have gaps. A timer session proves they were in
the app that day. Manually-logged activities are ignored: those can be dated
to days the player never opened it.

Rows go in through `bulk_create`, and historical models carry no signals, so
no daily login XP is awarded for them.

The player's current day is left alone, so their next visit still records it
and earns its XP as normal.

The day rule is reimplemented rather than imported from
`progression.day_boundaries`, for the reasons given in migration 0015.
"""

from datetime import time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.db import migrations
from django.db.models import Min
from django.db.models.functions import Coalesce
from django.utils import timezone

BATCH_SIZE = 2000
DEFAULT_DAY_START = time(2, 0)
UTC = ZoneInfo("UTC")


def _logical_date(user, moment):
    raw = user.timezone
    if isinstance(raw, ZoneInfo):
        tz = raw
    else:
        try:
            tz = ZoneInfo(str(raw)) if raw else UTC
        except (ZoneInfoNotFoundError, ValueError):
            tz = UTC
    local = moment.astimezone(tz)
    if local.time() < (user.day_start_time or DEFAULT_DAY_START):
        return local.date() - timedelta(days=1)
    return local.date()


def _flush(UserLogin, batch):
    # `timestamp` is auto_now_add, which overwrites whatever is passed on
    # insert, so the real time has to be written back afterwards.
    timestamps = [login.timestamp for login in batch]
    UserLogin.objects.bulk_create(batch)
    for login, timestamp in zip(batch, timestamps):
        login.timestamp = timestamp
    UserLogin.objects.bulk_update(batch, ["timestamp"])


def backfill(apps, schema_editor):
    CustomUser = apps.get_model("users", "CustomUser")
    UserLogin = apps.get_model("users", "UserLogin")
    PlayerActivity = apps.get_model("progression", "PlayerActivity")

    now = timezone.now()
    batch = []
    for user in CustomUser.objects.only("id", "timezone", "day_start_time").iterator(
        chunk_size=BATCH_SIZE
    ):
        active_days = dict(
            PlayerActivity.objects.filter(
                player__user_id=user.pk,
                origin="timer",
                logical_date__lt=_logical_date(user, now),
            )
            .order_by()
            .values("logical_date")
            .annotate(first_at=Min(Coalesce("started_at", "completed_at")))
            .values_list("logical_date", "first_at")
        )
        if not active_days:
            continue

        recorded_days = set(
            UserLogin.objects.filter(user_id=user.pk).values_list(
                "logical_date", flat=True
            )
        )
        for day, first_at in active_days.items():
            if day in recorded_days or first_at is None:
                continue
            batch.append(
                UserLogin(
                    user_id=user.pk,
                    timestamp=first_at,
                    logical_date=day,
                    source="backfill",
                )
            )

        if len(batch) >= BATCH_SIZE:
            _flush(UserLogin, batch)
            batch = []

    if batch:
        _flush(UserLogin, batch)


def unbackfill(apps, schema_editor):
    UserLogin = apps.get_model("users", "UserLogin")
    UserLogin.objects.filter(source="backfill").delete()


class Migration(migrations.Migration):

    dependencies = [
        ("users", "0016_userlogin_source"),
        ("progression", "0025_backfill_playeractivity_logical_date"),
    ]

    operations = [
        migrations.RunPython(backfill, unbackfill),
    ]
