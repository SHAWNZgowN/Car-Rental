"""HTTP view tests for Issue #13: registration validation, case-insensitive auth, redirects, rate limits, and staff login uniformity."""

from allauth.account.models import EmailAddress
from allauth.socialaccount.models import SocialAccount
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.contrib.messages import get_messages
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse

User = get_user_model()


class AuthHardeningTests(TestCase):
    def setUp(self):
        cache.clear()
        self.staff_group, _ = Group.objects.get_or_create(name="Staff")
        self.strong_pw = "Str0ng!Pass#2026"

    def tearDown(self):
        cache.clear()

    def _messages(self, response) -> list[str]:
        return [str(m) for m in get_messages(response.wsgi_request)]

    def test_registration_rejects_weak_empty_and_malformed_inputs(self):
        url = reverse("register")
        cases = [
            {"email": "", "password": self.strong_pw, "confirm_password": self.strong_pw},
            {"email": "not-an-email", "password": self.strong_pw, "confirm_password": self.strong_pw},
            {"email": "valid@example.com", "password": "", "confirm_password": ""},
            {"email": "valid@example.com", "password": "12345678", "confirm_password": "12345678"},
            {"email": "valid@example.com", "password": "password", "confirm_password": "password"},
            {"email": "valid@example.com", "password": self.strong_pw, "confirm_password": "OtherPassword!1"},
        ]
        for idx, payload in enumerate(cases):
            with self.subTest(case=idx, payload=payload):
                cache.clear()
                resp = self.client.post(url, payload)
                self.assertEqual(resp.status_code, 302)
                self.assertEqual(resp["Location"], reverse("signup"))
                self.assertTrue(self._messages(resp))
                self.assertFalse(User.objects.filter(email__iexact="valid@example.com").exists())

    def test_registration_normalizes_email_and_blocks_mixed_case_and_oauth_collisions(self):
        url = reverse("register")
        resp = self.client.post(
            url,
            {
                "email": "  Alice.User@Example.COM  ",
                "password": self.strong_pw,
                "confirm_password": self.strong_pw,
            },
        )
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp["Location"], reverse("login"))
        user = User.objects.get(email="alice.user@example.com")
        self.assertEqual(user.username, "alice.user@example.com")

        # Mixed-case duplicate rejected
        resp_dup = self.client.post(
            url,
            {
                "email": "ALICE.USER@example.com",
                "password": self.strong_pw,
                "confirm_password": self.strong_pw,
            },
        )
        self.assertEqual(resp_dup.status_code, 302)
        self.assertEqual(resp_dup["Location"], reverse("signup"))
        self.assertIn("Email already registered.", self._messages(resp_dup))

        # Google OAuth collision rejected
        oauth_user = User.objects.create_user(username="google_user_1", email="")
        EmailAddress.objects.create(user=oauth_user, email="OAuth.User@Gmail.com", primary=True)
        SocialAccount.objects.create(
            user=oauth_user,
            provider="google",
            uid="google-uid-123",
            extra_data={"email": "OAuth.User@Gmail.com"},
        )
        cache.clear()
        resp_oauth = self.client.post(
            url,
            {
                "email": "oauth.user@gmail.com",
                "password": self.strong_pw,
                "confirm_password": self.strong_pw,
            },
        )
        self.assertEqual(resp_oauth.status_code, 302)
        self.assertEqual(resp_oauth["Location"], reverse("signup"))
        self.assertIn("Email already registered.", self._messages(resp_oauth))

    def test_signin_case_insensitive_and_safe_on_duplicate_emails(self):
        User.objects.create_user(
            username="bob@example.com",
            email="bob@example.com",
            password=self.strong_pw,
        )
        resp = self.client.post(
            reverse("signin"),
            {"email": "BOB@EXAMPLE.COM", "password": self.strong_pw},
        )
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp["Location"], reverse("home"))

        # Legacy duplicate email rows must not raise MultipleObjectsReturned 500
        self.client.logout()
        User.objects.create_user(username="dup1", email="dup@example.com", password=self.strong_pw)
        User.objects.create_user(username="dup2", email="DUP@example.com", password=self.strong_pw)
        resp_dup = self.client.post(
            reverse("signin"),
            {"email": "dup@example.com", "password": self.strong_pw},
        )
        self.assertEqual(resp_dup.status_code, 302)
        self.assertEqual(resp_dup["Location"], reverse("login"))

    def test_direct_get_to_register_and_signin_redirects_cleanly(self):
        reg_resp = self.client.get(reverse("register"))
        self.assertEqual(reg_resp.status_code, 302)
        self.assertEqual(reg_resp["Location"], reverse("signup"))

        signin_resp = self.client.get(reverse("signin"))
        self.assertEqual(signin_resp.status_code, 302)
        self.assertEqual(signin_resp["Location"], reverse("login"))

    def test_rate_limiting_by_identifier_and_ip_across_auth_endpoints(self):
        endpoints = [
            (reverse("register"), {"password": "weak", "confirm_password": "weak"}),
            (reverse("signin"), {"password": "wrong"}),
            (reverse("staff_login"), {"password": "wrong"}),
        ]
        for url, base_payload in endpoints:
            with self.subTest(url=url, mode="identifier"):
                cache.clear()
                for i in range(5):
                    resp = self.client.post(
                        url,
                        {**base_payload, "email": "target@example.com"},
                        REMOTE_ADDR=f"10.0.0.{i + 1}",
                    )
                    self.assertNotEqual(resp.status_code, 429)
                blocked = self.client.post(
                    url,
                    {**base_payload, "email": "TARGET@example.com"},
                    REMOTE_ADDR="10.0.0.99",
                )
                self.assertEqual(blocked.status_code, 429)

            with self.subTest(url=url, mode="ip"):
                cache.clear()
                for i in range(10):
                    resp = self.client.post(
                        url,
                        {**base_payload, "email": f"user{i}@example.com"},
                        REMOTE_ADDR="192.168.1.50",
                    )
                    self.assertNotEqual(resp.status_code, 429)
                blocked = self.client.post(
                    url,
                    {**base_payload, "email": "user99@example.com"},
                    REMOTE_ADDR="192.168.1.50",
                )
                self.assertEqual(blocked.status_code, 429)

    def test_staff_login_returns_uniform_error_for_customer_and_invalid_credentials(self):
        User.objects.create_user(
            username="customer_only@example.com",
            email="customer_only@example.com",
            password=self.strong_pw,
        )
        url = reverse("staff_login")

        resp_missing = self.client.post(
            url, {"email": "nobody@example.com", "password": self.strong_pw}
        )
        resp_wrong_pw = self.client.post(
            url, {"email": "customer_only@example.com", "password": "WrongPassword!1"}
        )
        resp_customer = self.client.post(
            url, {"email": "customer_only@example.com", "password": self.strong_pw}
        )

        self.assertEqual(self._messages(resp_missing), ["Invalid email or password."])
        self.assertEqual(self._messages(resp_wrong_pw), ["Invalid email or password."])
        self.assertEqual(self._messages(resp_customer), ["Invalid email or password."])
        self.assertNotIn(b"You do not have Staff access.", resp_customer.content)

    def test_proxy_ip_extraction_ignores_spoofed_leftmost_x_forwarded_for(self):
        from django.test import RequestFactory, override_settings

        from config.utils.rate_limit import get_client_ip

        rf = RequestFactory()
        req = rf.post(
            reverse("signin"),
            REMOTE_ADDR="10.0.0.5",
            HTTP_X_FORWARDED_FOR="1.1.1.1, 2.2.2.2, 198.51.100.10, 10.0.0.1",
        )

        with override_settings(TRUSTED_PROXY_COUNT=0):
            self.assertEqual(get_client_ip(req), "10.0.0.5")
        with override_settings(TRUSTED_PROXY_COUNT=1):
            self.assertEqual(get_client_ip(req), "10.0.0.1")
        with override_settings(TRUSTED_PROXY_COUNT=2):
            self.assertEqual(get_client_ip(req), "198.51.100.10")

        # Rotating spoofed leftmost X-Forwarded-For cannot bypass IP rate limit
        url = reverse("signin")
        with override_settings(TRUSTED_PROXY_COUNT=1):
            cache.clear()
            for i in range(5):
                resp = self.client.post(
                    url,
                    {"email": "spoofed@example.com", "password": "wrong"},
                    REMOTE_ADDR="10.0.0.5",
                    HTTP_X_FORWARDED_FOR=f"1.2.3.{i}, 198.51.100.42",
                )
                self.assertNotEqual(resp.status_code, 429)
            blocked = self.client.post(
                url,
                {"email": "spoofed@example.com", "password": "wrong"},
                REMOTE_ADDR="10.0.0.5",
                HTTP_X_FORWARDED_FOR="9.9.9.9, 198.51.100.42",
            )
            self.assertEqual(blocked.status_code, 429)

    def test_single_ip_cannot_globally_lock_out_legitimate_user_account(self):
        User.objects.create_user(
            username="victim@example.com",
            email="victim@example.com",
            password=self.strong_pw,
        )
        url = reverse("signin")
        cache.clear()

        # Attacker IP exhausts account attempts
        for _ in range(5):
            resp = self.client.post(
                url,
                {"email": "victim@example.com", "password": "wrong"},
                REMOTE_ADDR="198.51.100.99",
            )
            self.assertNotEqual(resp.status_code, 429)
        attacker_blocked = self.client.post(
            url,
            {"email": "victim@example.com", "password": "wrong"},
            REMOTE_ADDR="198.51.100.99",
        )
        self.assertEqual(attacker_blocked.status_code, 429)

        # Legitimate user from another IP can still sign in
        legit = self.client.post(
            url,
            {"email": "victim@example.com", "password": self.strong_pw},
            REMOTE_ADDR="203.0.113.55",
        )
        self.assertEqual(legit.status_code, 302)
        self.assertEqual(legit["Location"], reverse("home"))
