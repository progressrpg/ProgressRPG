from datetime import date, datetime, timedelta, timezone as dt_timezone
from importlib import import_module
from threading import Barrier, Thread
from unittest.mock import patch

from django.apps import apps
from django.db import connection
from django.test import TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient, APITestCase

from progression.day_boundaries import logical_date_for
from progression.models import PlayerActivity
from users.models import CustomUser, UserLogin
from users.services.login_services import get_login_state, record_daily_visit
from users.tests import user_factory

backfill_migration = import_module(
    "users.migrations.0017_backfill_userlogin_from_activity"
)


def seed_login(user, moment):
    """A past login, inserted without firing the XP-awarding signal."""
    (login,) = UserLogin.objects.bulk_create([UserLogin(user=user)])
    UserLogin.objects.filter(pk=login.pk).update(
        timestamp=moment, logical_date=logical_date_for(user, moment)
    )


class RecordDailyVisitTest(TestCase):
    def setUp(self):
        self.user = user_factory(with_player=True)

    def _xp(self):
        self.user.player.refresh_from_db()
        return self.user.player.xp

    def test_records_one_visit_and_awards_xp_once_per_day(self):
        self.assertTrue(record_daily_visit(self.user))
        self.assertFalse(record_daily_visit(self.user))

        login = UserLogin.objects.get(user=self.user)
        self.assertEqual(login.source, UserLogin.Source.VISIT)
        self.assertEqual(self._xp(), 10)

    def test_password_login_already_covers_the_day(self):
        UserLogin.objects.create(user=self.user)

        self.assertFalse(record_daily_visit(self.user))
        self.assertEqual(UserLogin.objects.filter(user=self.user).count(), 1)
        self.assertEqual(self._xp(), 10)

    def test_visit_extends_streak_even_when_login_stats_were_already_cached(self):
        seed_login(self.user, timezone.now() - timedelta(days=1))
        self.assertEqual(self.user.current_login_streak, 0)  # caches the list

        record_daily_visit(self.user)

        state = get_login_state(self.user)
        self.assertEqual(state["login_state"], "streak_continues")
        self.assertEqual(state["login_streak"], 2)
        self.assertEqual(self._xp(), 12)

    def test_day_starts_at_the_players_own_cutoff(self):
        CustomUser.objects.filter(pk=self.user.pk).update(timezone="America/New_York")
        self.user.refresh_from_db()

        # 01:30 and 02:30 in New York (UTC-4), either side of the 02:00 cutoff.
        for minute_of_day, expected in [
            (datetime(2026, 8, 21, 5, 30, tzinfo=dt_timezone.utc), date(2026, 8, 20)),
            (datetime(2026, 8, 21, 6, 30, tzinfo=dt_timezone.utc), date(2026, 8, 21)),
        ]:
            with patch("django.utils.timezone.now", return_value=minute_of_day):
                self.assertTrue(record_daily_visit(self.user))
            self.assertTrue(
                UserLogin.objects.filter(user=self.user, logical_date=expected).exists()
            )


class ConcurrentVisitTest(TransactionTestCase):
    def test_simultaneous_visits_record_and_reward_once(self):
        user = user_factory(with_player=True)
        barrier = Barrier(4)
        results = []

        def visit():
            try:
                own_copy = CustomUser.objects.get(pk=user.pk)
                barrier.wait(timeout=10)
                results.append(record_daily_visit(own_copy))
            finally:
                connection.close()

        threads = [Thread(target=visit) for _ in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        self.assertEqual(sorted(results), [False, False, False, True])
        self.assertEqual(UserLogin.objects.filter(user=user).count(), 1)
        user.player.refresh_from_db()
        self.assertEqual(user.player.xp, 10)


class VisitApiTest(APITestCase):
    def setUp(self):
        self.user = user_factory(with_player=True)
        self.client.force_authenticate(user=self.user)

    def test_fetch_info_counts_as_todays_login(self):
        # Remembered session: last password login was three days ago.
        for days_ago in (3, 4):
            seed_login(self.user, timezone.now() - timedelta(days=days_ago))

        res = self.client.get(reverse("fetch_info"))

        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["login_state"], "streak_reset")
        self.assertEqual(res.data["login_streak"], 1)
        self.assertEqual(res.data["player"]["login_streak"], 1)
        self.assertEqual(res.data["player"]["xp"], 10)
        self.assertGreater(
            datetime.fromisoformat(res.data["logical_day_ends_at"]), timezone.now()
        )

    def test_fetch_info_after_a_first_ever_session_starts_the_streak(self):
        res = self.client.get(reverse("fetch_info"))

        self.assertEqual(res.data["login_state"], "first_login_ever")
        self.assertEqual(res.data["login_streak"], 1)

    def test_record_visit_records_once_and_returns_login_fields(self):
        url = reverse("me-record-visit")

        first = self.client.post(url)
        second = self.client.post(url)

        self.assertEqual(first.status_code, 200)
        self.assertEqual(
            set(first.data),
            {
                "login_state",
                "login_streak",
                "login_event_at",
                "login_reward_xp",
                "days_logged_in",
                "show_login_moment",
                "logical_day_ends_at",
            },
        )
        self.assertEqual(first.data["login_event_at"], second.data["login_event_at"])
        self.assertEqual(UserLogin.objects.filter(user=self.user).count(), 1)

    def test_record_visit_requires_auth(self):
        self.client.force_authenticate(user=None)
        self.assertEqual(self.client.post(reverse("me-record-visit")).status_code, 401)


class LoginMomentApiTest(APITestCase):
    def setUp(self):
        self.user = user_factory(with_player=True)

    def _client(self):
        """A separate device: own client, freshly loaded user."""
        client = APIClient()
        client.force_authenticate(user=CustomUser.objects.get(pk=self.user.pk))
        return client

    def _shown(self, client=None):
        res = (client or self._client()).get(reverse("fetch_info"))
        return res.data["show_login_moment"]

    def test_shows_until_seen_then_not_again_that_day_on_any_device(self):
        self.assertTrue(self._shown())
        self.assertTrue(self._shown())  # loaded elsewhere, but never displayed

        res = self._client().post(reverse("me-login-moment-seen"))
        self.assertEqual(res.status_code, 204)

        self.assertFalse(self._shown())
        # Logging in again with a password doesn't bring it back.
        UserLogin.objects.create(user=self.user)
        self.assertFalse(self._shown())

    def test_shows_again_once_the_players_day_rolls_over(self):
        # 01:30 UTC is still the previous day under the default 02:00 cutoff.
        late_evening = datetime(2026, 8, 21, 1, 30, tzinfo=dt_timezone.utc)
        with patch("django.utils.timezone.now", return_value=late_evening):
            self.assertTrue(self._shown())
            self._client().post(reverse("me-login-moment-seen"))
            self.assertFalse(self._shown())

        after_cutoff = late_evening + timedelta(hours=1)
        with patch("django.utils.timezone.now", return_value=after_cutoff):
            res = self._client().post(reverse("me-record-visit"))
            self.assertTrue(res.data["show_login_moment"])
            self.assertEqual(res.data["days_logged_in"], 2)

    def test_total_days_counts_days_not_logins_and_survives_a_gap(self):
        now = timezone.now()
        for days_ago in (9, 9, 8, 4):
            seed_login(self.user, now - timedelta(days=days_ago))

        res = self._client().get(reverse("fetch_info"))

        self.assertEqual(res.data["login_state"], "streak_reset")
        self.assertEqual(res.data["days_logged_in"], 4)

    def test_marking_seen_requires_auth(self):
        res = APIClient().post(reverse("me-login-moment-seen"))
        self.assertEqual(res.status_code, 401)


class BackfillLoginsFromActivityTest(TestCase):
    def setUp(self):
        self.user = user_factory(with_player=True)
        self.now = timezone.now()

    def _activity(self, days_ago, origin=PlayerActivity.Origin.TIMER):
        started_at = self.now - timedelta(days=days_ago)
        PlayerActivity.objects.create(
            player=self.user.player,
            name="Work",
            origin=origin,
            started_at=started_at,
            completed_at=started_at,
        )
        return started_at

    def test_fills_missing_days_without_awarding_xp(self):
        seed_login(self.user, self.now - timedelta(days=2))
        self._activity(1)
        self._activity(2)  # already has a login
        third_day = self._activity(3)
        self._activity(3)  # second session the same day
        self._activity(5, origin=PlayerActivity.Origin.MANUAL)
        self._activity(0)  # today is left for the next visit

        backfill_migration.backfill(apps, None)
        backfill_migration.backfill(apps, None)  # safe to repeat

        added = UserLogin.objects.filter(source=UserLogin.Source.BACKFILL)
        self.assertEqual(
            set(added.values_list("logical_date", flat=True)),
            {
                logical_date_for(self.user, self.now - timedelta(days=days))
                for days in (1, 3)
            },
        )
        self.assertEqual(added.order_by("timestamp")[0].timestamp, third_day)
        self.assertEqual(self.user.max_login_streak, 3)
        self.user.player.refresh_from_db()
        self.assertEqual(self.user.player.xp, 0)

        backfill_migration.unbackfill(apps, None)
        self.assertEqual(UserLogin.objects.filter(user=self.user).count(), 1)
