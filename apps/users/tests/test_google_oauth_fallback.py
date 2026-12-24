"""HTTP tests for Issue #34: graceful Google OAuth omission when unconfigured."""

from allauth.socialaccount.models import SocialApp
from django.contrib.auth import get_user_model
from django.contrib.sites.models import Site
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse

User = get_user_model()


class GoogleOAuthFallbackTests(TestCase):
    def setUp(self):
        cache.clear()
        SocialApp.objects.all().delete()

    def tearDown(self):
        cache.clear()

    def test_login_and_signup_render_200_without_google_socialapp(self):
        for url in (reverse("login"), reverse("signup"), "/"):
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)
                self.assertNotContains(response, "Continue with Google")
                self.assertNotContains(response, "or continue with")
                self.assertNotContains(response, "/accounts/google/login/")

    def test_login_and_signup_omit_google_when_app_is_only_on_other_site(self):
        other_site = Site.objects.create(domain="other.example.com", name="Other")
        app = SocialApp.objects.create(
            provider="google",
            name="Other Site Google",
            client_id="other-client-id",
            secret="other-secret",
        )
        app.sites.add(other_site)

        for url in (reverse("login"), reverse("signup")):
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)
                self.assertNotContains(response, "Continue with Google")

    def test_email_password_login_works_without_google_socialapp(self):
        password = "Str0ng!Pass#2026"
        User.objects.create_user(
            username="customer@example.com",
            email="customer@example.com",
            password=password,
        )

        login_page = self.client.get(reverse("login"))
        self.assertEqual(login_page.status_code, 200)
        self.assertContains(login_page, "Sign In")

        resp = self.client.post(
            reverse("signin"),
            {"email": "customer@example.com", "password": password},
        )
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp["Location"], reverse("home"))
        self.assertIn("_auth_user_id", self.client.session)

    def test_login_and_signup_render_google_button_when_socialapp_configured(self):
        site = Site.objects.get_current()
        app = SocialApp.objects.create(
            provider="google",
            name="Google",
            client_id="test-client-id",
            secret="test-secret",
        )
        app.sites.add(site)

        for url in (reverse("login"), reverse("signup")):
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, "Continue with Google")
                self.assertContains(response, "or continue with")
                self.assertContains(response, "/accounts/google/login/")
