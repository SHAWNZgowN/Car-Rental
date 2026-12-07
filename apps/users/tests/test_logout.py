import re

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse

User = get_user_model()


class LogoutViewTests(TestCase):
    """Verify logout behavior for standard and HTMX POST requests."""

    def setUp(self):
        self.user = User.objects.create_user(
            username="logoutuser",
            email="logoutuser@example.com",
            password="password123",
        )
        self.client = Client()

    def test_standard_post_logout_redirects_to_login(self):
        self.client.force_login(self.user)
        response = self.client.post(reverse("account_logout"))

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["Location"], reverse("login"))
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_htmx_post_logout_returns_hx_redirect_header(self):
        self.client.force_login(self.user)
        response = self.client.post(
            reverse("account_logout"),
            HTTP_HX_REQUEST="true",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["HX-Redirect"], reverse("login"))
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_get_logout_is_not_allowed(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("account_logout"))

        self.assertEqual(response.status_code, 405)

    def test_confirmation_modal_after_request_has_no_inline_line_comments(self):
        self.client.force_login(self.user)
        response = self.client.get(
            reverse("confirmation_modal"),
            {
                "title": "Logout",
                "message": "Are you sure you want to log out?",
                "confirm_url": reverse("account_logout"),
                "type": "danger",
                "confirm_text": "Logout",
            },
        )

        self.assertEqual(response.status_code, 200)
        html = response.content.decode("utf-8")
        match = re.search(r'hx-on::after-request="([^"]*)"', html)
        self.assertIsNotNone(match)
        self.assertNotIn("//", match.group(1))
