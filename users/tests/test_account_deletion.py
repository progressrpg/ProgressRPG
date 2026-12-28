from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

import stripe
from allauth.account.models import EmailAddress
from django.contrib.auth.models import Group
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient, APITestCase

from payments.models import UserSubscription
from payments.services import STOPPED_BY_DELETION
from progression.models import Note, Task
from users.models import CustomUser, Player, UserLogin, Waitlist
from users.services import account_deletion_service as service
from users.services.login_services import record_daily_visit
from users.tasks import match_renewal_to_deletion, perform_account_wipe
from users.tests import user_factory

PASSWORD = "a-good-pass-123"


@override_settings(
    CELERY_TASK_ALWAYS_EAGER=True,
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
)
class RequestAndCancelTest(APITestCase):
    def setUp(self):
        self.user = user_factory(
            with_player=True, email="leaver@example.com", is_confirmed=True
        )
        self.user.set_password(PASSWORD)
        self.user.save()
        self.url = reverse("api_delete_account")

    def sign_in(self):
        res = self.client.post(
            reverse("jwt_create"), {"email": self.user.email, "password": PASSWORD}
        )
        self.assertEqual(res.status_code, 200, res.data)
        return res.data

    def request_deletion(self, tokens):
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access_token']}")
        with self.captureOnCommitCallbacks(execute=True):
            return client.delete(self.url)

    def reload(self):
        self.user.refresh_from_db()
        return self.user

    def refresh_status(self, tokens):
        return self.client.post(
            reverse("jwt_refresh"), {"refresh": tokens["refresh_token"]}
        ).status_code

    def test_schedules_deletion_in_14_days_and_emails_the_date(self):
        res = self.request_deletion(self.sign_in())
        self.assertEqual(res.status_code, 200)
        user = self.reload()
        self.assertTrue(user.pending_delete)
        self.assertAlmostEqual(
            user.delete_at,
            timezone.now() + timedelta(days=14),
            delta=timedelta(minutes=1),
        )
        (message,) = mail.outbox
        self.assertEqual(message.to, ["leaver@example.com"])
        self.assertIn(f"{user.delete_at:%B %Y}", message.body)

    def test_needs_to_be_signed_in(self):
        self.assertEqual(self.client.delete(self.url).status_code, 401)

    def test_signs_out_every_device(self):
        phone, laptop = self.sign_in(), self.sign_in()
        self.assertEqual(self.refresh_status(phone), 200)
        self.request_deletion(laptop)
        self.assertEqual(self.refresh_status(phone), 401)
        self.assertEqual(self.refresh_status(laptop), 401)

    def test_signing_back_in_cancels_it(self):
        self.request_deletion(self.sign_in())
        tokens = self.sign_in()
        user = self.reload()
        self.assertFalse(user.pending_delete)
        self.assertIsNone(user.delete_at)
        self.assertEqual(self.refresh_status(tokens), 200)

        with patch(
            "django.utils.timezone.now",
            return_value=timezone.now() + timedelta(days=15),
        ):
            self.assertEqual(perform_account_wipe.apply().result, 0)
        self.assertEqual(self.reload().email, "leaver@example.com")

    def test_a_wrong_password_or_an_open_tab_does_not_cancel_it(self):
        self.request_deletion(self.sign_in())
        self.client.post(
            reverse("jwt_create"), {"email": self.user.email, "password": "wrong"}
        )
        record_daily_visit(self.reload())
        self.assertTrue(self.reload().pending_delete)

    def test_a_django_session_login_cancels_it(self):
        self.request_deletion(self.sign_in())
        self.client.login(username=self.user.email, password=PASSWORD)
        self.assertFalse(self.reload().pending_delete)

    def test_confirming_an_email_address_signs_in_and_cancels_it(self):
        from allauth.account.models import EmailConfirmationHMAC

        self.request_deletion(self.sign_in())
        address = EmailAddress.objects.create(user=self.user, email=self.user.email)
        key = EmailConfirmationHMAC(address).key
        with patch("api.views.EmailConfirmation.objects.get") as get:
            get.return_value.email_address = address
            get.return_value.key_expired.return_value = False
            res = self.client.get(reverse("confirm_email", kwargs={"key": key}))
        self.assertEqual(res.status_code, 200)
        self.assertFalse(self.reload().pending_delete)


class WipeTest(TestCase):
    def setUp(self):
        self.user = self.leaver(
            email="leaver@example.com",
            first_name="Lea",
            last_name="Ver",
            date_of_birth="1990-01-01",
        )

    def leaver(self, days_left=-1, **extra):
        return user_factory(
            with_player=True,
            is_confirmed=True,
            pending_delete=True,
            delete_at=timezone.now() + timedelta(days=days_left),
            **extra,
        )

    def subscribe(self):
        return UserSubscription.objects.create(
            user=self.user, active=True, stripe_subscription_id="sub_leaver"
        )

    def test_every_relation_is_deleted_or_deliberately_kept(self):
        kept = {
            CustomUser: {
                "logentry_set",  # what staff did in the admin
                "player",  # emptied, not deleted
                "subscriptions",  # payment records
            },
            Player: {"links"},  # ended; belongs to the character's history
        }
        for model, deleted in [
            (CustomUser, service.USER_DATA),
            (Player, service.PLAYER_DATA),
        ]:
            relations = {r.get_accessor_name() for r in model._meta.related_objects}
            self.assertEqual(
                relations,
                set(deleted) | kept[model],
                f"Decide whether deleting an account removes this {model.__name__} "
                "data: add it to account_deletion_service or to `kept` here.",
            )

    def test_removes_personal_data(self):
        player = self.user.player
        Task.objects.create(player=player, name="Private task")
        Note.objects.create(player=player, body="Private note")
        EmailAddress.objects.create(user=self.user, email=self.user.email)
        Waitlist.objects.create(email="Leaver@example.com")
        UserLogin.objects.create(user=self.user)
        self.user.groups.add(Group.objects.get_or_create(name="Testers")[0])
        self.user.preferences["notifications__inactivity_reminder_emails"] = False

        self.assertEqual(perform_account_wipe.apply().result, 1)

        for model in (Task, Note, EmailAddress, Waitlist, UserLogin):
            self.assertFalse(model.objects.exists(), model)
        user = CustomUser.objects.get(pk=self.user.pk)
        self.assertFalse(user.is_active)
        self.assertFalse(user.has_usable_password())
        self.assertFalse(user.groups.exists())
        self.assertFalse(user.userpreferencemodel_set.exists())
        self.assertTrue(user.player.is_deleted)
        self.assertNotIn("leaver@example.com", str(vars(user)))
        self.assertEqual(
            (user.first_name, user.last_name, user.date_of_birth), ("", "", None)
        )

        # The address is free to use again.
        user_factory(with_player=True, email="leaver@example.com")

    def test_leaves_everyone_else_alone(self):
        waiting = self.leaver(days_left=1, email="waiting@example.com")
        other = user_factory(with_player=True, email="other@example.com")
        for user in (waiting, other):
            Task.objects.create(player=user.player, name="Keep me")
        self.assertEqual(perform_account_wipe.apply().result, 1)
        self.assertEqual(Task.objects.count(), 2)
        for user in (waiting, other):
            user.refresh_from_db()
            self.assertTrue(user.is_active)
            self.assertIn("@example.com", user.email)

    @patch("payments.services.stripe.Subscription.cancel")
    def test_cancels_a_paid_subscription_and_keeps_its_record(self, cancel):
        subscription = self.subscribe()
        perform_account_wipe.apply()
        cancel.assert_called_once_with("sub_leaver")
        subscription.refresh_from_db()
        self.assertFalse(subscription.active)

    @patch("payments.services.stripe.Subscription.cancel")
    def test_one_failure_changes_nothing_and_does_not_stop_the_rest(self, cancel):
        self.subscribe()
        Task.objects.create(player=self.user.player, name="Still here")
        self.leaver(email="second@example.com")
        cancel.side_effect = stripe.error.APIConnectionError("down")

        self.assertEqual(perform_account_wipe.apply().result, 1)
        self.user.refresh_from_db()
        self.assertEqual(self.user.email, "leaver@example.com")
        self.assertTrue(self.user.pending_delete)
        self.assertTrue(Task.objects.filter(name="Still here").exists())

        cancel.side_effect = None
        self.assertEqual(perform_account_wipe.apply().result, 1)
        self.user.refresh_from_db()
        self.assertFalse(self.user.is_active)

    def test_an_account_without_a_player_is_still_wiped(self):
        self.user.player.delete()
        self.assertEqual(perform_account_wipe.apply().result, 1)


class FakeStripe:
    """Just enough of a Stripe subscription to be changed and read back."""

    def __init__(self, **fields):
        self.subscription = SimpleNamespace(
            id="sub_leaver",
            status="active",
            cancel_at_period_end=False,
            cancel_at=None,
            metadata=SimpleNamespace(),
        )
        vars(self.subscription).update(fields)
        self.changes = 0

    def retrieve(self, subscription_id):
        return self.subscription

    def modify(self, subscription_id, *, cancel_at_period_end, metadata):
        self.changes += 1
        self.subscription.cancel_at_period_end = cancel_at_period_end
        for key, value in metadata.items():
            setattr(self.subscription.metadata, key, value)


class RenewalTest(TestCase):
    def setUp(self):
        self.user = user_factory(with_player=True, email="leaver@example.com")
        UserSubscription.objects.create(
            user=self.user, active=True, stripe_subscription_id="sub_leaver"
        )

    def use(self, fake):
        for name in ("retrieve", "modify"):
            patcher = patch(
                f"payments.services.stripe.Subscription.{name}", getattr(fake, name)
            )
            patcher.start()
            self.addCleanup(patcher.stop)
        return fake

    def leave(self):
        with patch("users.utils.send_email_to_users_task.delay"):
            self.run_queued(service.request_deletion)

    def come_back(self):
        self.run_queued(service.cancel_deletion)

    def run_queued(self, action):
        with (
            patch.object(match_renewal_to_deletion, "delay", match_renewal_to_deletion),
            self.captureOnCommitCallbacks(execute=True),
        ):
            action(self.user)

    def test_stops_on_leaving_and_restores_on_return(self):
        fake = self.use(FakeStripe())
        self.leave()
        self.assertTrue(fake.subscription.cancel_at_period_end)
        self.come_back()
        self.assertFalse(fake.subscription.cancel_at_period_end)
        self.assertFalse(getattr(fake.subscription.metadata, STOPPED_BY_DELETION))
        # An ordinary sign-in afterwards leaves Stripe alone.
        self.come_back()
        self.assertEqual(fake.changes, 2)

    def test_never_restarts_a_subscription_they_had_cancelled_themselves(self):
        for fields in ({"cancel_at_period_end": True}, {"cancel_at": 1900000000}):
            with self.subTest(fields):
                fake = self.use(FakeStripe(**fields))
                self.leave()
                self.come_back()
                self.assertEqual(fake.changes, 0)

    def test_leaves_a_finished_subscription_alone(self):
        fake = self.use(FakeStripe(status="canceled"))
        self.leave()
        self.come_back()
        self.assertEqual(fake.changes, 0)

    def test_a_late_task_follows_the_account_as_it_is_now(self):
        fake = self.use(FakeStripe())
        # They left and came straight back before the first task ran.
        match_renewal_to_deletion(self.user.pk)
        self.assertFalse(fake.subscription.cancel_at_period_end)

    def test_nothing_is_queued_without_a_subscription(self):
        UserSubscription.objects.all().delete()
        with patch.object(match_renewal_to_deletion, "delay") as delay:
            with (
                patch("users.utils.send_email_to_users_task.delay"),
                self.captureOnCommitCallbacks(execute=True),
            ):
                service.request_deletion(self.user)
        delay.assert_not_called()

    def test_leaving_and_returning_work_even_if_the_queue_is_down(self):
        with patch.object(match_renewal_to_deletion, "delay", side_effect=OSError):
            with (
                patch("users.utils.send_email_to_users_task.delay"),
                self.captureOnCommitCallbacks(execute=True),
            ):
                service.request_deletion(self.user)
                service.cancel_deletion(self.user)
        self.user.refresh_from_db()
        self.assertFalse(self.user.pending_delete)

    @patch("payments.webhooks.send_trial_ending_soon_email")
    @patch("payments.webhooks.resolve_subscription_payload_and_model")
    def test_no_trial_ending_email_for_someone_leaving(self, resolve, send):
        from payments.webhooks import handle_trial_will_end

        payload = SimpleNamespace(id="sub_leaver", trial_end=None)
        resolve.return_value = (self.user, None, payload, None)
        handle_trial_will_end(None)
        send.assert_called_once()
        self.user.pending_delete = True
        handle_trial_will_end(None)
        send.assert_called_once()
