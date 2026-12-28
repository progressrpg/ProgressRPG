from django.core import mail
from django.test import override_settings
from django.urls import reverse
from rest_framework.test import APITestCase

from users.services.email_unsubscribe_service import (
    build_unsubscribe_headers,
    build_unsubscribe_url,
    get_unsubscribe_token,
)
from users.services.inactivity_reminder_service import send_reminder_email
from users.tasks import perform_account_wipe
from users.tests import user_factory

PREFERENCE = "notifications__inactivity_reminder_emails"


class EmailUnsubscribeTest(APITestCase):
    def setUp(self):
        self.user = user_factory(email="walker@example.com", with_player=True)
        self.other = user_factory(with_player=True)

    def _subscribed(self, user):
        return type(user).objects.get(pk=user.pk).preferences[PREFERENCE]

    def test_token_is_stable_and_not_derived_from_the_user(self):
        token = get_unsubscribe_token(self.user)
        stale_copy = type(self.user).objects.get(pk=self.user.pk)
        stale_copy.email_unsubscribe_token = None  # loaded before it was set
        self.assertEqual(get_unsubscribe_token(stale_copy), token)
        self.assertNotEqual(token, get_unsubscribe_token(self.other))
        self.assertNotIn("walker", build_unsubscribe_url(self.user))

    def test_confirmation_page_endpoint_unsubscribes_only_that_user(self):
        token = get_unsubscribe_token(self.user)
        res = self.client.post(
            reverse("reminder_unsubscribe"), {"token": token}, format="json"
        )
        self.assertEqual(res.status_code, 204)
        self.assertFalse(self._subscribed(self.user))
        self.assertTrue(self._subscribed(self.other))

    def test_unknown_or_missing_token_gets_the_same_answer(self):
        for body in ({"token": "nope"}, {"token": ""}, {"token": None}, {}):
            res = self.client.post(reverse("reminder_unsubscribe"), body, format="json")
            self.assertEqual(res.status_code, 204, body)
        # Neither user has a token yet, so "no token" must not match them.
        self.assertTrue(self._subscribed(self.user))

    def test_one_click_needs_post(self):
        url = reverse(
            "reminder_unsubscribe_one_click", args=[get_unsubscribe_token(self.user)]
        )
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertTrue(self._subscribed(self.user))

        # The exact form body mail clients send, with no cookies or login.
        res = self.client.post(
            url,
            "List-Unsubscribe=One-Click",
            content_type="application/x-www-form-urlencoded",
        )
        self.assertEqual(res.status_code, 204)
        self.assertFalse(self._subscribed(self.user))

    def test_headers_with_and_without_a_public_api_address(self):
        with override_settings(PUBLIC_API_URL="https://api.example.com"):
            headers = build_unsubscribe_headers(self.user)
        self.assertEqual(headers["List-Unsubscribe-Post"], "List-Unsubscribe=One-Click")
        self.assertTrue(
            headers["List-Unsubscribe"].startswith("<https://api.example.com/api/v1/")
        )

        with override_settings(PUBLIC_API_URL=""):
            headers = build_unsubscribe_headers(self.user)
        self.assertEqual(
            headers, {"List-Unsubscribe": f"<{build_unsubscribe_url(self.user)}>"}
        )

    @override_settings(
        CELERY_TASK_ALWAYS_EAGER=True,
        EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
        PUBLIC_API_URL="https://api.example.com",
    )
    def test_inactivity_email_can_be_unsubscribed_from_and_has_no_guilt(self):
        with self.captureOnCommitCallbacks(execute=True):
            send_reminder_email(self.user)

        (message,) = mail.outbox
        html = message.alternatives[0][0]
        self.assertIn("List-Unsubscribe-Post", message.extra_headers)
        for text in (message.body, html):
            self.assertIn(build_unsubscribe_url(self.user), text)
        for text in (message.subject, message.body, html):
            for phrase in ("miss you", "forgot", "a week since"):
                self.assertNotIn(phrase, text.lower())

    def test_account_wipe_clears_the_token(self):
        get_unsubscribe_token(self.user)
        type(self.user).objects.filter(pk=self.user.pk).update(
            pending_delete=True, delete_at="2020-01-01T00:00:00Z"
        )
        perform_account_wipe.apply()
        self.user.refresh_from_db()
        self.assertIsNone(self.user.email_unsubscribe_token)
