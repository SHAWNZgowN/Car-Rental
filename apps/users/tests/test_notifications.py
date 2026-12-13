from django.contrib.auth.models import User
from django.test import Client, TestCase
from django.urls import reverse

from apps.admin_panel.models import Notification


class NotificationHTMXTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(
            username="alice",
            email="alice@example.com",
            password="pass",
        )

    def test_mark_all_and_delete_read_notifications(self):
        Notification.objects.create(
            user=self.user,
            message="old read",
            is_read=True,
            audience=Notification.Audience.CUSTOMER,
        )
        Notification.objects.create(
            user=self.user,
            message="new unread",
            is_read=False,
            audience=Notification.Audience.CUSTOMER,
        )

        self.client.force_login(self.user)

        response = self.client.post(reverse("mark_all_customer_notifications_read"))
        self.assertEqual(response.status_code, 200)
        unread_count = Notification.objects.filter(
            user=self.user,
            is_read=False,
        ).count()
        self.assertEqual(unread_count, 0)

        response = self.client.post(reverse("delete_read_customer_notifications"))
        self.assertEqual(response.status_code, 200)
        self.assertIn("X-Deleted-Notifications", response)
        remaining = Notification.objects.filter(user=self.user).count()
        self.assertEqual(remaining, 0)

    def test_htmx_notification_partial_skips_context_processor_and_aggregates_counts(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        Notification.objects.create(
            user=self.user,
            message="unread 1",
            is_read=False,
            audience=Notification.Audience.CUSTOMER,
        )
        Notification.objects.create(
            user=self.user,
            message="read 1",
            is_read=True,
            audience=Notification.Audience.CUSTOMER,
        )
        self.client.force_login(self.user)

        with CaptureQueriesContext(connection) as ctx:
            resp = self.client.get(
                reverse("customer_notifications_partial"),
                HTTP_HX_REQUEST="true",
            )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context["notification_count"], 1)
        self.assertEqual(resp.context["read_count"], 1)
        # Only 2 notification queries: 1 conditional aggregate + 1 recent list (0 from context processor)
        notif_queries = [
            q["sql"] for q in ctx.captured_queries if "admin_panel_notification" in q["sql"]
        ]
        self.assertEqual(len(notif_queries), 2)

    def test_customer_navbar_single_bell_visibility_gated_and_single_socialaccount_query(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        self.client.force_login(self.user)
        with CaptureQueriesContext(connection) as ctx:
            resp = self.client.get(reverse("home"))
        self.assertEqual(resp.status_code, 200)
        html = resp.content.decode("utf-8")

        self.assertEqual(html.count('id="customer-notification-button"'), 1)
        self.assertEqual(html.count('id="customer-notification-dropdown"'), 1)
        self.assertIn("document.visibilityState === 'visible'", html)
        self.assertNotIn('hx-trigger="load,', html)

        social_queries = [
            q["sql"] for q in ctx.captured_queries if "socialaccount_socialaccount" in q["sql"]
        ]
        self.assertLessEqual(len(social_queries), 1)

    def test_admin_navbar_renders_single_notification_dropdown(self):
        staff = User.objects.create_user(
            username="nav_staff",
            email="nav_staff@example.com",
            password="pass",
            is_staff=True,
        )
        Notification.objects.create(
            user=staff,
            message="Staff alert",
            is_read=False,
            audience=Notification.Audience.STAFF,
        )
        self.client.force_login(staff)
        resp = self.client.get(reverse("adminReport"))
        self.assertEqual(resp.status_code, 200)
        html = resp.content.decode("utf-8")
        self.assertEqual(html.count("Mark all as read"), 1)
