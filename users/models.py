"""
User Management Models

This module contains the models and custom manager for handling user-related data in the application.
It includes a custom user model for email-based authentication and a player model for tracking
gameplay-specific details.

Classes:
    - CustomUserManager: A custom manager to handle the creation of users and superusers.
    - CustomUser: A custom user model extending Django's AbstractUser with email-based login.
    - Player: A concrete model for user players, tracking levels, XP, and gameplay-specific
      attributes like activities and streaks.

Usage:
These models are central to managing user authentication and gameplay players in the application.
CustomUser enables email-based login, while Player tracks user-specific gameplay progress, subscriptions,
and linked characters.

Author:
    Duncan Appleby

"""

from datetime import date, datetime, time, timedelta
from decimal import Decimal
from django.contrib.auth.models import AbstractUser, UserManager
from django.db import models, transaction
from django.db.models import Case, F, Value, When
from django.db.models import Sum
from django.utils import timezone
from typing import TYPE_CHECKING, Optional
import logging
from timezone_field import TimeZoneField

from gameplay.models import Currency, CurrencyAccountBase, ServerMessage
from progression.mixins import LevelProgressionMixin

if TYPE_CHECKING:
    from character.models import Character

logger = logging.getLogger("general")


# class CustomUserManager(BaseUserManager):
class CustomUserManager(UserManager["CustomUser"]):
    """
    Custom manager for `CustomUser` model to handle user creation.

    Methods:
        create_user: Creates and returns a regular user with an email and password.
        create_superuser: Creates and returns a superuser with elevated permissions.
    """

    @transaction.atomic
    def create_user(  # type: ignore[override]
        self, email: Optional[str], password: Optional[str], **extra_fields
    ):
        """
        Create and return a regular user with an email and password.
        """
        if not email:
            raise ValueError("The Email field must be set")
        raw = extra_fields.pop("raw", False)
        email = self.normalize_email(email)
        extra_fields.setdefault("is_active", True)
        user = self.model(email=email, **extra_fields)
        user.set_password(password)
        user.save(using=self._db)

        from users.services.registration_services import ensure_player_setup_for_user

        ensure_player_setup_for_user(user, raw=raw)
        return user

    @transaction.atomic
    def create_superuser(  # type: ignore[override]
        self, email: Optional[str], password: Optional[str], **extra_fields
    ):
        """
        Create and return a superuser with elevated permissions.
        """
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        return self.create_user(email, password, **extra_fields)


class CustomUser(AbstractUser):
    """
    Custom user model extending Django's AbstractUser.
    """

    username = None  # type: ignore[assignment,misc]
    email = models.EmailField(unique=True)
    date_of_birth = models.DateField(blank=True, null=True)
    timezone = TimeZoneField(default="UTC")
    # When this user's day rolls over, in their own timezone. Late-evening
    # work should count for the day it feels like, not the calendar day the
    # clock has already ticked into - see progression.day_boundaries.
    day_start_time = models.TimeField(default=time(2, 0))
    created_at = models.DateTimeField(auto_now_add=True)
    objects = CustomUserManager()  # type: ignore[assignment,misc]
    pending_delete = models.BooleanField(default=False)
    delete_at = models.DateTimeField(null=True, blank=True)
    is_confirmed = models.BooleanField(default=False)
    stripe_customer_id = models.CharField(
        max_length=255, blank=True, null=True, unique=True
    )
    # Created the first time an email needs it. It can only turn reminder
    # emails off, never sign anyone in.
    email_unsubscribe_token = models.CharField(
        max_length=64, null=True, blank=True, unique=True, editable=False
    )

    EMAIL_FIELD = "email"
    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = []

    @property
    def days_logged_in(self):
        return UserLogin.days_logged_in(self)

    @property
    def preferences(self):
        """
        Per-user settings registered in users/dynamic_preferences_registry.py
        (django-dynamic-preferences), e.g.
        user.preferences["notifications__inactivity_reminder_emails"]. Kept
        as a manager rather than a cached instance so writes through it
        always hit the DB/cache immediately - no stale reads if the same
        request reads a preference after changing it.
        """
        from dynamic_preferences.users.registries import user_preferences_registry

        return user_preferences_registry.manager(instance=self)

    @property
    def current_login_streak(self):
        return UserLogin.current_login_streak(self)

    @property
    def max_login_streak(self):
        return UserLogin.max_login_streak(self)

    @property
    def total_login_events(self):
        return UserLogin.total_login_events(self)

    @property
    def last_recorded_login(self):
        return UserLogin.last_recorded_login(self)

    @property
    def is_premium(self):
        from payments.models import UserSubscription

        subscription = UserSubscription.active_for_user(self)
        if not subscription:
            return False
        return subscription.is_active_premium

    @property
    def has_previous_subscription(self):
        from payments.models import UserSubscription

        return UserSubscription.objects.filter(user=self).exists()

    @property
    def is_trialing(self):
        from payments.models import UserSubscription

        subscription = UserSubscription.active_for_user(self)
        if not subscription:
            return False
        return subscription.is_trialing

    @property
    def trial_end(self):
        from payments.models import UserSubscription

        subscription = UserSubscription.active_for_user(self)
        if not subscription:
            return None
        return subscription.trial_end

    def __str__(self):
        return self.email


class UserLogin(models.Model):
    class Source(models.TextChoices):
        PASSWORD = "password", "Password login"
        VISIT = "visit", "App visit"
        BACKFILL = "backfill", "Backfilled from activity"

    user = models.ForeignKey(
        CustomUser,
        on_delete=models.CASCADE,
        related_name="logins",
    )
    timestamp = models.DateTimeField(auto_now_add=True)
    # Stamped on save from `timestamp` and the user's day settings. Stored
    # rather than derived so that changing your cutoff or timezone can't
    # retroactively rewrite a streak you already earned, and so streak
    # queries stay a plain indexed column read.
    logical_date = models.DateField(null=True, blank=True, db_index=True)
    # db_default as well as default: migrations run before the previous web
    # release is replaced, and that release inserts rows without this column.
    source = models.CharField(
        max_length=10,
        choices=Source.choices,
        default=Source.PASSWORD,
        db_default=Source.PASSWORD,
    )

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)

        # `timestamp` is auto_now_add, so it only exists after the first
        # save - hence stamping here rather than in a pre-save hook.
        if self.logical_date is None and self.timestamp is not None:
            from progression.day_boundaries import logical_date_for

            self.logical_date = logical_date_for(self.user, self.timestamp)
            super().save(update_fields=["logical_date"])

    def local_date(self):
        """
        The logical day this login belongs to (see
        progression.day_boundaries). Falls back to computing it for rows
        saved before the column existed.
        """
        if self.logical_date is not None:
            return self.logical_date

        from progression.day_boundaries import logical_date_for

        return logical_date_for(self.user, self.timestamp)

    def is_first_login_of_day(self):
        cached = getattr(self, "_is_first_of_day", None)
        if cached is not None:
            return cached

        previous_logins_today = UserLogin.objects.filter(
            user=self.user,
            logical_date=self.local_date(),
            timestamp__lt=self.timestamp,
        )
        return not previous_logins_today.exists()

    @classmethod
    def annotate_first_of_day(cls, logins):
        """
        Given already-fetched UserLogin instances for a single user, work
        out (in one query) which of them was the first login of its local
        day, and cache the answer on each instance so is_first_login_of_day
        doesn't issue its own query when called on them - avoids a query
        per row when rendering these in the admin inline.
        """
        logins = list(logins)
        if not logins:
            return logins

        user = logins[0].user
        dates = {login.local_date() for login in logins}
        first_by_date: dict[date, datetime] = {}
        for day, ts in (
            cls.objects.filter(user=user, logical_date__in=dates)
            .order_by("timestamp")
            .values_list("logical_date", "timestamp")
        ):
            first_by_date.setdefault(day, ts)

        for login in logins:
            login._is_first_of_day = (
                first_by_date.get(login.local_date()) == login.timestamp
            )
        return logins

    @classmethod
    def _ordered_logins(cls, user):
        """
        Return the user's logins, newest first.

        Uses `user.prefetched_logins` when present (set via
        Prefetch("logins", ..., to_attr="prefetched_logins")) so that bulk
        callers like the admin changelist pay for one query total instead
        of one per user. Also caches the result on the user instance so
        that days_logged_in/current_login_streak/max_login_streak/
        last_recorded_login share a single query when none of that is set.
        """
        cached = getattr(user, "_ordered_logins_cache", None)
        if cached is not None:
            return cached

        logins = getattr(user, "prefetched_logins", None)
        if logins is None:
            logins = list(
                cls.objects.filter(user=user)
                # logical_date as well as timestamp: local_date() reads it
                # for every login, and deferring it would cost a query per
                # row to load back (Sentry issue 118909761 all over again).
                .only("timestamp", "logical_date").order_by("-timestamp")
            )
        user._ordered_logins_cache = logins
        return logins

    @classmethod
    def total_login_events(cls, user):
        logins = getattr(user, "prefetched_logins", None)
        if logins is not None:
            return len(logins)
        return cls.objects.filter(user=user).count()

    @classmethod
    def days_logged_in(cls, user):
        login_dates = {login.local_date() for login in cls._ordered_logins(user)}
        return len(login_dates)

    @classmethod
    def last_recorded_login(cls, user):
        logins = cls._ordered_logins(user)
        return logins[0].timestamp if logins else None

    @classmethod
    def current_login_streak(cls, user):
        login_dates = sorted(
            {login.local_date() for login in cls._ordered_logins(user)},
            reverse=True,
        )
        if not login_dates:
            return 0

        from progression.day_boundaries import current_logical_date

        streak = 0
        day = current_logical_date(user)
        login_dates_set = set(login_dates)
        while day in login_dates_set:
            streak += 1
            day -= timedelta(days=1)
        return streak

    @classmethod
    def max_login_streak(cls, user):
        login_dates = sorted(
            {login.local_date() for login in cls._ordered_logins(user)}
        )
        if not login_dates:
            return 0

        max_streak = 1
        current_streak = 1
        for idx in range(1, len(login_dates)):
            if login_dates[idx] == login_dates[idx - 1] + timedelta(days=1):
                current_streak += 1
            else:
                current_streak = 1
            max_streak = max(max_streak, current_streak)
        return max_streak

    def __str__(self):
        return f"{self.user.email} @ {self.timestamp.isoformat()}"


class Player(LevelProgressionMixin, models.Model):
    """
    Represents a user's gameplay player.
    Tracks user-specific gameplay data such as total activities and characters.
    """

    name = models.CharField(max_length=100, blank=True, null=True)
    xp = models.PositiveIntegerField(default=0)
    xp_next_level = models.PositiveIntegerField(default=100)
    xp_modifier = models.FloatField(default=1)
    level = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    user = models.OneToOneField(CustomUser, on_delete=models.CASCADE)
    bio = models.TextField(max_length=1000, blank=True)
    is_online = models.BooleanField(default=False)
    active_connections = models.PositiveIntegerField(default=0)
    last_seen = models.DateTimeField(null=True, blank=True)
    is_deleted = models.BooleanField(default=False)
    deleted_at = models.DateTimeField(null=True, blank=True)
    link_points_multiplier = models.DecimalField(
        max_digits=5, decimal_places=2, default="1.00"
    )

    ONBOARDING_STEPS = [
        (0, "Not started"),
        (1, "Step 1: Player creation"),
        (2, "Completed"),
    ]
    onboarding_step = models.PositiveIntegerField(choices=ONBOARDING_STEPS, default=0)

    onboarding_completed = models.BooleanField(default=False)
    tutorial_steps_seen: models.ManyToManyField = models.ManyToManyField(
        "TutorialStep", blank=True, related_name="seen_by"
    )
    # Logical day the login moment (the welcome message) was last shown. Kept
    # here rather than in the browser so it shows once a day, not once a device.
    login_moment_seen_on = models.DateField(null=True, blank=True)
    # onboarding = models.JSONField(default=dict, blank=True)

    @property
    def needs_onboarding(self):
        return self.onboarding_step < 2

    @property
    def is_premium(self):
        return self.user.is_premium

    def get_activity_xp_multiplier(self):
        if not self.is_premium:
            return Decimal("1.0")
        from core.models import GameSettings

        return GameSettings.current().premium_activity_xp_multiplier

    @property
    def group_name(self):
        """Returns the WebSocket group name for this player."""
        return f"player_{self.id}"

    def get_currency(self, code="link_points") -> "PlayerCurrency":
        currency_def, _ = Currency.objects.get_or_create(
            code=code,
            defaults={"name": code.replace("_", " ").title()},
        )
        currency, _ = self.currencies.get_or_create(currency=currency_def)
        return currency

    @transaction.atomic
    def register_connection(self):
        """
        Increment active connections and mark player online.

        Stamps `last_seen` immediately so a freshly connected player isn't
        mistaken for stale before their first heartbeat ping arrives (up to
        HEARTBEAT_INTERVAL_MS later).
        """
        type(self).objects.filter(pk=self.pk).update(
            active_connections=F("active_connections") + 1,
            is_online=True,
            last_seen=timezone.now(),
        )
        self.refresh_from_db(fields=["active_connections", "is_online", "last_seen"])

    @transaction.atomic
    def unregister_connection(self):
        """Decrement active connections safely and update online status."""
        type(self).objects.filter(pk=self.pk).update(
            active_connections=Case(
                When(active_connections__gt=0, then=F("active_connections") - 1),
                default=Value(0),
                output_field=models.PositiveIntegerField(),
            ),
            # Condition is evaluated on the pre-update value.
            is_online=Case(
                When(active_connections__gt=1, then=Value(True)),
                default=Value(False),
                output_field=models.BooleanField(),
            ),
        )
        self.refresh_from_db(fields=["active_connections", "is_online"])

    @classmethod
    def get_online_players(cls):
        """Returns a QuerySet of all currently online players."""
        return cls.objects.filter(is_online=True)

    @classmethod
    def online_count(cls) -> int:
        return cls.objects.filter(is_online=True).count()

    @property
    def active_link(self):
        from character.models import PlayerCharacterLink

        return PlayerCharacterLink.objects.filter(player=self, is_active=True).first()

    @property
    def current_character(self):
        """
        Retrieve the active character associated with this player.
        """
        link = self.active_link
        return link.character if link else None

    def __str__(self):
        return self.name if self.name else "Unnamed player"

    @property
    def total_time(self):
        return (
            self.activities.filter(is_complete=True).aggregate(total=Sum("duration"))[
                "total"
            ]
            or 0
        )

    @property
    def total_activities(self):
        return self.activities.filter(is_complete=True).count()

    @property
    def total_link_points(self):
        """
        Sum of link_points across every character link this player has ever
        had (past and current) - the player-side symmetric counterpart to
        how link_points already factors into a resident character's village.
        """
        from character.models import PlayerCharacterLink

        return PlayerCharacterLink.total_link_points(self.links.all())

    def add_activity(self, time: int = 0, num: int = 1, xp: int = 0):
        """
        Apply XP rewards for a completed activity.
        """
        levelups = []
        if xp:
            levelups = self.add_xp(xp)

        return [event["new_level"] for event in levelups]

    def change_character(self, new_character: "Character"):
        """
        Switch the player's active character to a new character.
        """
        from character.models import PlayerCharacterLink

        old_link = PlayerCharacterLink.objects.filter(
            player=self, is_active=True
        ).first()
        if old_link:
            old_link.unlink()

        PlayerCharacterLink.objects.create(player=self, character=new_character)
        self.save()


class TutorialStep(models.Model):
    image = models.ForeignKey(
        "core.Image",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="tutorial_steps",
    )
    title = models.CharField(max_length=200)
    body = models.TextField(blank=True)
    order = models.PositiveIntegerField(default=0, db_index=True)
    youtube_url = models.URLField(blank=True)

    class Meta:
        ordering = ["order"]

    def __str__(self):
        return f"Step {self.order}: {self.title}"


class InviteCode(models.Model):
    code = models.CharField(max_length=50, unique=True)
    is_active = models.BooleanField(default=True)
    max_uses = models.PositiveIntegerField(null=True, blank=True)
    uses = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField(null=True, blank=True)

    def is_valid(self):
        if not self.is_active:
            return False
        if self.expires_at and timezone.now() > self.expires_at:
            return False
        if self.max_uses and self.uses >= self.max_uses:
            return False
        return True

    def use(self):
        now = timezone.now()
        updated_rows = (
            InviteCode.objects.filter(pk=self.pk, is_active=True)
            .filter(models.Q(expires_at__isnull=True) | models.Q(expires_at__gt=now))
            .filter(models.Q(max_uses__isnull=True) | models.Q(uses__lt=F("max_uses")))
            .update(
                uses=F("uses") + 1,
                is_active=Case(
                    When(
                        max_uses__isnull=False,
                        uses__gte=F("max_uses") - 1,
                        then=Value(False),
                    ),
                    default=F("is_active"),
                    output_field=models.BooleanField(),
                ),
            )
        )
        return updated_rows == 1

    def __str__(self):
        return self.code


class Waitlist(models.Model):
    class Status(models.TextChoices):
        WAITING = "waiting", "Waiting"
        INVITED = "invited", "Invited"
        REDEEMED = "redeemed", "Redeemed"
        REMOVED = "removed", "Removed"

    email = models.EmailField()
    signup_timestamp = models.DateTimeField(auto_now_add=True)
    status = models.CharField(
        max_length=10, choices=Status.choices, default=Status.WAITING, db_index=True
    )
    invite_token = models.CharField(max_length=64, blank=True, null=True, unique=True)
    invited_at = models.DateTimeField(null=True, blank=True)
    nudge_3day_sent_at = models.DateTimeField(null=True, blank=True)
    nudge_7day_sent_at = models.DateTimeField(null=True, blank=True)
    nudge_30day_sent_at = models.DateTimeField(null=True, blank=True)
    nudge_removal_sent_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["signup_timestamp"]
        constraints = [
            models.UniqueConstraint(
                fields=["email"],
                condition=models.Q(status__in=["waiting", "invited"]),
                name="unique_active_waitlist_email",
            )
        ]
        indexes = [models.Index(fields=["status", "signup_timestamp"])]

    def save(self, *args, **kwargs):
        self.email = self.email.strip().lower()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.email} ({self.status})"


class PlayerCurrency(CurrencyAccountBase):
    player = models.ForeignKey(
        Player,
        on_delete=models.CASCADE,
        related_name="currencies",
    )
    currency = models.ForeignKey(
        Currency,
        on_delete=models.CASCADE,
        related_name="player_accounts",
    )

    class Meta:
        unique_together = ("player", "currency")


class ReminderSchedule(models.Model):
    """
    When one user gets reminder emails. Created on their first visit once
    reminders are live for them, never in bulk, so dormant accounts are not
    suddenly emailed (see users.services.reminder_service).
    """

    class Interval(models.IntegerChoices):
        DAILY = 1, "Every day"
        TWO_DAYS = 2, "Every 2 days"
        THREE_DAYS = 3, "Every 3 days"
        WEEKLY = 7, "Every week"

    class Weekday(models.IntegerChoices):
        MONDAY = 0, "Monday"
        TUESDAY = 1, "Tuesday"
        WEDNESDAY = 2, "Wednesday"
        THURSDAY = 3, "Thursday"
        FRIDAY = 4, "Friday"
        SATURDAY = 5, "Saturday"
        SUNDAY = 6, "Sunday"

    user = models.OneToOneField(
        CustomUser, on_delete=models.CASCADE, related_name="reminder_schedule"
    )
    enabled = models.BooleanField(default=True)
    interval_days = models.PositiveSmallIntegerField(
        choices=Interval.choices, default=Interval.THREE_DAYS
    )
    # Weekly reminders only.
    weekday = models.PositiveSmallIntegerField(
        choices=Weekday.choices, null=True, blank=True
    )
    # Wall-clock time in the user's own timezone.
    send_time = models.TimeField(default=time(9, 0))
    # Null while off, paused, or before the notice has been seen.
    next_send_at = models.DateTimeField(null=True, blank=True, db_index=True)
    paused_at = models.DateTimeField(null=True, blank=True)
    # Reminders are on by default, so nothing is sent until the user has been
    # told about them in the app.
    notice_seen_at = models.DateTimeField(null=True, blank=True)
    # Logical day the auto-pause clock last started afresh.
    engaged_from = models.DateField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Reminder schedule for user {self.user_id}"


class ReminderEmail(models.Model):
    """One reminder. The key only marks this row as clicked; it is no login."""

    user = models.ForeignKey(
        CustomUser, on_delete=models.CASCADE, related_name="reminder_emails"
    )
    # The user's logical day this reminder belongs to.
    logical_date = models.DateField()
    key = models.CharField(max_length=64, unique=True, editable=False)
    # IDs from users.reminder_copy.
    subject_variant = models.CharField(max_length=40)
    body_variant = models.CharField(max_length=40)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    # Set once the mail server has accepted it. Stays null if the user turned
    # up, or turned reminders off, before it went out.
    sent_at = models.DateTimeField(null=True, blank=True)
    clicked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "logical_date"], name="one_reminder_per_user_per_day"
            )
        ]

    def __str__(self):
        return f"Reminder for user {self.user_id} on {self.logical_date}"
