from datetime import date, datetime, time, timedelta, timezone as dt_timezone
from itertools import product
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.contrib.auth.models import Group
from django.core import mail
from django.db import connection, transaction
from django.test import SimpleTestCase, TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from rest_framework.test import APITestCase

from core.models import GameSettings
from progression.day_boundaries import logical_date_for
from users.models import CustomUser, ReminderEmail, ReminderSchedule, UserLogin
from users.reminder_copy import BODIES, SUBJECTS, choose_variants
from users.services import inactivity_reminder_service, reminder_service
from users.services.email_unsubscribe_service import get_unsubscribe_token
from users.services.login_services import record_daily_visit
from users.tasks import perform_account_wipe
from users.tests import user_factory

UTC = dt_timezone.utc
# A Monday, mid-morning UTC, clear of any clock change.
MONDAY = datetime(2026, 6, 1, 10, 0, tzinfo=UTC)


def at(moment):
    return patch("django.utils.timezone.now", return_value=moment)


def set_rollout(value, **extra):
    settings = GameSettings.current()
    settings.reminder_emails_rollout = value
    for field, setting in extra.items():
        setattr(settings, field, setting)
    settings.save()


@override_settings(
    CELERY_TASK_ALWAYS_EAGER=True,
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    PUBLIC_API_URL="https://api.example.com",
)
class ReminderTestCase(TestCase):
    """A user who visited and saw the notice on MONDAY, reminded every 3 days."""

    def setUp(self):
        set_rollout("all")
        self.user = self.make_user()

    def make_user(self, moment=MONDAY, notice_seen=True, **extra):
        extra.setdefault("is_confirmed", True)
        user = user_factory(with_player=True, **extra)
        with at(moment):
            record_daily_visit(user)
            if notice_seen:
                reminder_service.mark_notice_seen(user.reminder_schedule)
        return CustomUser.objects.get(pk=user.pk)

    def schedule(self, user=None):
        return ReminderSchedule.objects.select_related("user").get(
            user=user or self.user
        )

    def scan(self, moment):
        with at(moment), self.captureOnCommitCallbacks(execute=True):
            return reminder_service.queue_due_reminders()

    def update(self, moment=MONDAY, **changes):
        with at(moment):
            reminder_service.update_settings(self.schedule(), changes)


class NextSlotTest(SimpleTestCase):
    def slot(self, day, tz="UTC", **fields):
        user = CustomUser(timezone=ZoneInfo(tz))
        fields.setdefault("send_time", time(9, 0))
        return reminder_service.next_slot_after(
            ReminderSchedule(user=user, **fields), day
        )

    def test_counts_days_in_the_users_timezone(self):
        self.assertEqual(
            self.slot(date(2026, 6, 1), "America/New_York", interval_days=2),
            datetime(2026, 6, 3, 13, 0, tzinfo=UTC),
        )
        self.assertEqual(
            self.slot(date(2026, 6, 1), "Pacific/Auckland", interval_days=1),
            datetime(2026, 6, 1, 21, 0, tzinfo=UTC),
        )

    def test_stays_at_the_same_local_time_across_clock_changes(self):
        # UK clocks go forward on 29 March 2026 and back on 25 October.
        for day, utc_hour in [
            (date(2026, 3, 27), 9),
            (date(2026, 3, 28), 8),
            (date(2026, 10, 23), 8),
            (date(2026, 10, 24), 9),
        ]:
            slot = self.slot(day, "Europe/London", interval_days=1)
            self.assertEqual(slot.hour, utc_hour, day)

    def test_a_time_skipped_by_the_clocks_still_gives_a_real_slot(self):
        slot = self.slot(
            date(2026, 3, 28), "Europe/London", interval_days=1, send_time=time(1, 30)
        )
        self.assertEqual(
            slot.astimezone(ZoneInfo("Europe/London")).date(), date(2026, 3, 29)
        )

    def test_weekly_lands_on_the_weekday_and_never_today(self):
        monday = date(2026, 6, 1)
        for weekday, expected in [(0, 8), (1, 2), (6, 7)]:
            slot = self.slot(monday, interval_days=7, weekday=weekday)
            self.assertEqual(slot.date(), date(2026, 6, expected))


class OnByDefaultTest(ReminderTestCase):
    def test_nothing_is_scheduled_until_the_notice_is_seen(self):
        user = self.make_user(notice_seen=False)
        schedule = self.schedule(user)
        self.assertTrue(schedule.enabled)
        self.assertIsNone(schedule.next_send_at)

        with at(MONDAY):
            reminder_service.mark_notice_seen(schedule)
        self.assertEqual(
            self.schedule(user).next_send_at, datetime(2026, 6, 4, 9, 0, tzinfo=UTC)
        )

    def test_no_schedule_without_a_visit_or_while_off(self):
        dormant = user_factory(with_player=True, is_confirmed=True)
        self.assertFalse(ReminderSchedule.objects.filter(user=dormant).exists())
        set_rollout("off")
        record_daily_visit(dormant)
        self.assertFalse(ReminderSchedule.objects.filter(user=dormant).exists())

    def test_created_on_opening_the_app_after_a_password_login(self):
        user = user_factory(with_player=True)
        UserLogin.objects.create(user=user)
        self.assertFalse(record_daily_visit(user))
        self.assertTrue(ReminderSchedule.objects.filter(user=user).exists())

    def test_an_existing_opt_out_is_respected(self):
        user = user_factory(with_player=True, is_confirmed=True)
        user.preferences["notifications__inactivity_reminder_emails"] = False
        record_daily_visit(user)
        self.assertFalse(self.schedule(user).enabled)

    def test_testers_only(self):
        set_rollout("testers")
        tester = user_factory(with_player=True)
        tester.groups.add(Group.objects.get_or_create(name="Testers")[0])
        other = user_factory(with_player=True)
        for user in (tester, other):
            record_daily_visit(user)
        self.assertTrue(ReminderSchedule.objects.filter(user=tester).exists())
        self.assertFalse(ReminderSchedule.objects.filter(user=other).exists())
        # self.user has a schedule from when it was on for everyone.
        self.assertEqual(self.scan(datetime(2026, 6, 4, 9, 1, tzinfo=UTC)), 0)


class ScanTest(ReminderTestCase):
    SLOT = datetime(2026, 6, 4, 9, 0, tzinfo=UTC)

    def test_sends_once_when_due_then_moves_on(self):
        self.assertEqual(self.scan(self.SLOT - timedelta(minutes=1)), 0)
        self.assertEqual(self.scan(self.SLOT + timedelta(minutes=2)), 1)
        self.assertEqual(self.scan(self.SLOT + timedelta(minutes=7)), 0)

        self.assertEqual(len(mail.outbox), 1)
        reminder = ReminderEmail.objects.get()
        self.assertEqual(reminder.logical_date, date(2026, 6, 4))
        self.assertIsNotNone(reminder.sent_at)
        self.assertEqual(self.schedule().next_send_at, self.SLOT + timedelta(days=3))

    def test_skips_a_day_already_visited(self):
        with at(self.SLOT - timedelta(hours=2)):
            record_daily_visit(self.user)
        self.assertEqual(self.scan(self.SLOT), 0)
        self.assertEqual(self.schedule().next_send_at, self.SLOT + timedelta(days=3))

    def test_a_slot_before_the_day_starts_belongs_to_the_day_before(self):
        # 01:00 on the 2nd is still the 1st, when they visited.
        self.update(interval_days=1, send_time=time(1, 0))
        self.assertEqual(self.scan(datetime(2026, 6, 2, 1, 0, tzinfo=UTC)), 0)
        # 01:00 on the 3rd is the 2nd, when they didn't.
        self.assertEqual(self.scan(datetime(2026, 6, 3, 1, 0, tzinfo=UTC)), 1)
        self.assertEqual(ReminderEmail.objects.get().logical_date, date(2026, 6, 2))

    def test_drops_a_slot_that_is_too_late(self):
        self.assertEqual(self.scan(self.SLOT + timedelta(hours=3, minutes=1)), 0)
        self.assertEqual(self.schedule().next_send_at, self.SLOT + timedelta(days=3))
        # After a long outage it catches up in one go, still at 9am.
        self.scan(self.SLOT + timedelta(days=7))
        self.assertEqual(self.schedule().next_send_at, self.SLOT + timedelta(days=9))

    def test_never_two_in_one_day_after_changing_the_time(self):
        self.update(interval_days=1)
        self.assertEqual(self.scan(datetime(2026, 6, 2, 9, 0, tzinfo=UTC)), 1)
        # Now 01:00: the next slot, on the 3rd, still belongs to the 2nd.
        self.update(datetime(2026, 6, 2, 12, 0, tzinfo=UTC), send_time=time(1, 0))
        self.assertEqual(self.scan(datetime(2026, 6, 3, 1, 0, tzinfo=UTC)), 0)
        # And it has moved on, rather than failing and being tried again.
        self.assertEqual(
            self.schedule().next_send_at, datetime(2026, 6, 4, 1, 0, tzinfo=UTC)
        )

    def test_accounts_that_must_not_be_emailed(self):
        for change in [
            {"is_confirmed": False},
            {"is_active": False},
            {"pending_delete": True},
            {"delete_at": MONDAY},
        ]:
            with self.subTest(change), transaction.atomic():
                CustomUser.objects.filter(pk=self.user.pk).update(**change)
                self.assertEqual(self.scan(self.SLOT), 0)
                transaction.set_rollback(True)
        set_rollout("off")
        self.assertEqual(self.scan(self.SLOT), 0)

    def test_default_schedule_sends_four_then_pauses_until_the_next_visit(self):
        sent = [
            day
            for day in range(1, 40)
            if self.scan(datetime(2026, 6, 1, 9, 0, tzinfo=UTC) + timedelta(days=day))
        ]
        self.assertEqual(sent, [3, 6, 9, 12])
        schedule = self.schedule()
        self.assertIsNotNone(schedule.paused_at)
        self.assertIsNone(schedule.next_send_at)

        with at(MONDAY + timedelta(days=50)):
            record_daily_visit(self.user)
        schedule = self.schedule()
        self.assertIsNone(schedule.paused_at)
        self.assertEqual(
            schedule.next_send_at,
            datetime(2026, 6, 1, 9, 0, tzinfo=UTC) + timedelta(days=53),
        )

    def test_pauses_at_exactly_the_configured_number_of_days(self):
        set_rollout("all", reminder_pause_after_days=2)
        self.update(interval_days=1)
        self.assertEqual(self.scan(datetime(2026, 6, 2, 9, 0, tzinfo=UTC)), 1)
        self.assertEqual(self.scan(datetime(2026, 6, 3, 9, 0, tzinfo=UTC)), 0)
        self.assertIsNotNone(self.schedule().paused_at)

    def test_a_click_restarts_the_pause_clock(self):
        set_rollout("all", reminder_pause_after_days=2)
        self.update(interval_days=1)
        second = datetime(2026, 6, 2, 9, 0, tzinfo=UTC)
        self.scan(second)
        with at(second + timedelta(hours=1)):
            reminder_service.record_click(ReminderEmail.objects.get().key)
        self.assertEqual(self.scan(second + timedelta(days=1)), 1)

    def test_turning_back_on_restarts_the_pause_clock(self):
        later = MONDAY + timedelta(days=30)
        self.update(enabled=False)
        self.assertIsNone(self.schedule().next_send_at)
        self.update(later, enabled=True)
        self.assertEqual(self.scan(datetime(2026, 7, 4, 9, 0, tzinfo=UTC)), 1)

    def test_one_failure_does_not_stop_the_rest(self):
        self.make_user()
        real = reminder_service._handle_slot

        def fail_first(schedule, now):
            if schedule.user_id == self.user.pk:
                raise RuntimeError("bad row")
            return real(schedule, now)

        with patch.object(reminder_service, "_handle_slot", fail_first):
            self.assertEqual(self.scan(self.SLOT), 1)


class OverlappingScanTest(TransactionTestCase):
    def test_a_schedule_locked_by_another_scan_is_left_alone(self):
        from threading import Thread

        set_rollout("all")
        user = user_factory(with_player=True, is_confirmed=True)
        with at(MONDAY):
            record_daily_visit(user)
            reminder_service.mark_notice_seen(user.reminder_schedule)

        results = []

        def scan():
            try:
                results.append(reminder_service.queue_due_reminders())
            finally:
                connection.close()

        slot = datetime(2026, 6, 4, 9, 0, tzinfo=UTC)
        with at(slot), patch("users.tasks.send_reminder_email_task.delay") as delay:
            with transaction.atomic():
                ReminderSchedule.objects.select_for_update().get(user=user)
                other = Thread(target=scan)
                other.start()
                other.join(timeout=10)
                self.assertFalse(other.is_alive(), "scan waited for the lock")
            self.assertEqual(results, [0])
            self.assertEqual(reminder_service.queue_due_reminders(), 1)
            delay.assert_called_once()


class SendTest(ReminderTestCase):
    SLOT = ScanTest.SLOT

    def queue(self):
        """Queue the reminder without sending it."""
        with at(self.SLOT):
            reminder_service.queue_due_reminders()
        reminder = ReminderEmail.objects.get()
        ReminderEmail.objects.filter(pk=reminder.pk).update(created_at=self.SLOT)
        return reminder

    def send(self, reminder, delay=timedelta(minutes=1)):
        with at(self.SLOT + delay):
            return reminder_service.send_reminder(reminder.pk)

    def test_contents(self):
        reminder = self.queue()
        self.assertTrue(self.send(reminder))
        (message,) = mail.outbox
        self.assertEqual(message.to, [self.user.email])
        self.assertIn("Duncan", message.from_email)
        self.assertEqual(message.message()["Reply-To"], "support@progressrpg.com")
        self.assertIn("List-Unsubscribe-Post", message.extra_headers)
        for text in (message.body, message.alternatives[0][0]):
            self.assertIn(f"/?r={reminder.key}", text)
            self.assertIn(f"/unsubscribe/{get_unsubscribe_token(self.user)}", text)
            self.assertNotIn(self.user.email, text)

    def test_a_repeat_of_the_task_does_not_send_again(self):
        reminder = self.queue()
        self.assertTrue(self.send(reminder))
        self.assertFalse(self.send(reminder))
        self.assertEqual(len(mail.outbox), 1)

    def test_not_marked_sent_if_the_mail_server_refuses(self):
        reminder = self.queue()
        with patch("users.tasks._send_email_message", side_effect=OSError):
            with self.assertRaises(OSError):
                self.send(reminder)
        reminder.refresh_from_db()
        self.assertIsNone(reminder.sent_at)
        self.assertTrue(self.send(reminder))

    def test_rechecks_just_before_sending(self):
        def visit():
            with at(self.SLOT):
                record_daily_visit(self.user)

        for change in [
            visit,
            lambda: reminder_service.turn_off(self.user),
            lambda: set_rollout("off"),
            lambda: CustomUser.objects.filter(pk=self.user.pk).update(delete_at=MONDAY),
        ]:
            with self.subTest(change), transaction.atomic():
                reminder = self.queue()
                change()
                self.assertFalse(self.send(reminder))
                transaction.set_rollback(True)
        self.assertFalse(self.send(self.queue(), delay=timedelta(hours=4)))
        self.assertEqual(mail.outbox, [])


class CopyTest(SimpleTestCase):
    def test_no_guilt_in_any_wording(self):
        banned = ["miss", "streak", "lost", "lose", "forgot", "been a while", "days"]
        for text in [*SUBJECTS.values(), *BODIES.values()]:
            for phrase in banned:
                self.assertNotIn(phrase, text.lower())

    def test_never_repeats_the_last_one(self):
        for subject, body in product(SUBJECTS, BODIES):
            for _ in range(10):
                chosen = choose_variants(subject, body)
                self.assertNotEqual(chosen[0], subject)
                self.assertNotEqual(chosen[1], body)


class InactivityHandOverTest(ReminderTestCase):
    def test_nobody_covered_by_reminders_gets_the_seven_day_email(self):
        tester = self.make_user()
        tester.groups.add(Group.objects.get_or_create(name="Testers")[0])
        now = MONDAY + timedelta(days=7)
        for rollout, expected in [("off", 2), ("testers", 1), ("all", 0)]:
            set_rollout(
                rollout, inactivity_reminders_enabled_from=MONDAY - timedelta(days=9)
            )
            with at(now), patch.object(
                inactivity_reminder_service, "send_reminder_email"
            ):
                sent = inactivity_reminder_service.send_due_reminders()
            self.assertEqual(sent, expected, rollout)


class ReminderApiTest(APITestCase):
    url = "/api/v1/me/reminder_settings/"

    def setUp(self):
        set_rollout("all")
        self.user = user_factory(with_player=True, is_confirmed=True)
        self.client.force_authenticate(self.user)

    def test_off_hides_settings_and_refuses_changes(self):
        set_rollout("off")
        self.assertEqual(self.client.get(self.url).data, {"reminders": None})
        self.assertEqual(self.client.patch(self.url, {}).status_code, 503)

    def test_defaults_then_notice_then_change(self):
        reminders = self.client.get(self.url).data["reminders"]
        self.assertTrue(reminders["enabled"])
        self.assertEqual(reminders["interval_days"], 3)
        self.assertEqual(reminders["send_time"], "09:00:00")
        self.assertFalse(reminders["notice_seen"])
        self.assertIsNone(reminders["next_send_at"])

        res = self.client.post(reverse("me-reminder-notice-seen"))
        self.assertEqual(res.status_code, 204)
        reminders = self.client.get(self.url).data["reminders"]
        self.assertTrue(reminders["notice_seen"])
        self.assertIsNotNone(reminders["next_send_at"])

        reminders = self.client.patch(
            self.url,
            {"interval_days": 7, "weekday": 4, "send_time": "18:30"},
            format="json",
        ).data["reminders"]
        slot = datetime.fromisoformat(reminders["next_send_at"])
        self.assertEqual((slot.weekday(), slot.hour, slot.minute), (4, 18, 30))

        reminders = self.client.patch(self.url, {"enabled": False}).data["reminders"]
        self.assertIsNone(reminders["next_send_at"])

    def test_weekly_defaults_to_the_day_it_was_chosen(self):
        with at(MONDAY):
            res = self.client.patch(self.url, {"interval_days": 7}, format="json")
        self.assertEqual(res.data["reminders"]["weekday"], 0)

    def test_rejects_bad_values_and_ignores_read_only_ones(self):
        for bad in [{"interval_days": 5}, {"weekday": 7}, {"send_time": "25:00"}]:
            res = self.client.patch(self.url, bad, format="json")
            self.assertEqual(res.status_code, 400, bad)
        self.client.patch(
            self.url, {"next_send_at": "2020-01-01T00:00:00Z"}, format="json"
        )
        schedule = ReminderSchedule.objects.get(user=self.user)
        self.assertGreater(schedule.next_send_at.year, 2020)

    def test_changing_timezone_moves_the_next_reminder(self):
        with at(MONDAY):
            self.client.post(reverse("me-reminder-notice-seen"))
            self.client.patch(
                reverse("me-user-settings"),
                {"timezone": "America/New_York"},
                format="json",
            )
        self.assertEqual(
            ReminderSchedule.objects.get(user=self.user).next_send_at,
            datetime(2026, 6, 4, 13, 0, tzinfo=UTC),
        )

    def _sent_reminder(self):
        return ReminderEmail.objects.create(
            user=self.user,
            logical_date=logical_date_for(self.user, MONDAY),
            key="the-key",
            subject_variant="s_small_start",
            body_variant="b_tiny_step",
            sent_at=MONDAY,
        )

    def test_click_needs_no_login_counts_once_and_grants_nothing(self):
        reminder = self._sent_reminder()
        self.client.force_authenticate(None)
        url = reverse("reminder_click")
        with at(MONDAY + timedelta(hours=1)):
            res = self.client.post(url, {"key": "the-key"}, format="json")
        self.assertEqual((res.status_code, res.data), (204, None))
        self.client.post(url, {"key": "the-key"}, format="json")
        reminder.refresh_from_db()
        self.assertEqual(reminder.clicked_at, MONDAY + timedelta(hours=1))

        for body in ({"key": "wrong"}, {}):
            res = self.client.post(url, body, format="json")
            self.assertEqual((res.status_code, res.data), (204, None))

    def test_clicks_and_unsubscribing_work_while_reminders_are_off(self):
        reminder = self._sent_reminder()
        record_daily_visit(self.user)
        token = get_unsubscribe_token(self.user)
        set_rollout("off")
        self.client.force_authenticate(None)

        self.client.post(reverse("reminder_click"), {"key": "the-key"}, format="json")
        self.client.post(
            reverse("reminder_unsubscribe"), {"token": token}, format="json"
        )

        reminder.refresh_from_db()
        self.assertIsNotNone(reminder.clicked_at)
        self.assertFalse(ReminderSchedule.objects.get(user=self.user).enabled)

    def test_data_download_includes_reminders_but_not_keys(self):
        self._sent_reminder()
        record_daily_visit(self.user)
        res = self.client.get(reverse("api_download_user_data"))
        self.assertEqual(
            res.data["reminder_emails"][0]["subject"], "A small start counts"
        )
        self.assertEqual(res.data["reminder_settings"]["interval_days"], 3)
        self.assertNotIn("the-key", res.content.decode())

    def test_account_wipe_removes_everything(self):
        self._sent_reminder()
        record_daily_visit(self.user)
        CustomUser.objects.filter(pk=self.user.pk).update(
            pending_delete=True, delete_at=MONDAY - timedelta(days=365)
        )
        perform_account_wipe.apply()
        self.assertFalse(ReminderEmail.objects.exists())
        self.assertFalse(ReminderSchedule.objects.exists())

    def test_records_over_a_year_old_are_pruned(self):
        reminder = self._sent_reminder()
        self.assertEqual(reminder_service.prune_old_reminders(), 0)
        with at(reminder.created_at + timedelta(days=366)):
            self.assertEqual(reminder_service.prune_old_reminders(), 1)
