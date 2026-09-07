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
