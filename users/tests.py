from django.test import TestCase, Client
from django.urls import reverse
from django.contrib.auth.models import User
from admin_panel.models import Notification


class NotificationHTMXTests(TestCase):
	def setUp(self):
		self.client = Client()
		self.user = User.objects.create_user(username='alice', email='alice@example.com', password='pass')

	def test_mark_all_and_delete_read_notifications(self):
		# create two notifications: one read, one unread
		n1 = Notification.objects.create(user=self.user, message='old read', is_read=True, audience=Notification.Audience.CUSTOMER)
		n2 = Notification.objects.create(user=self.user, message='new unread', is_read=False, audience=Notification.Audience.CUSTOMER)

		# login
		self.client.force_login(self.user)

		# mark all unread as read
		resp = self.client.post(reverse('mark_all_customer_notifications_read'))
		self.assertEqual(resp.status_code, 200)
		# now no unread remain
		unread_count = Notification.objects.filter(user=self.user, is_read=False).count()
		self.assertEqual(unread_count, 0)

		# delete read notifications
		resp2 = self.client.post(reverse('delete_read_customer_notifications'))
		self.assertEqual(resp2.status_code, 200)
		# header should indicate number deleted
		self.assertIn('X-Deleted-Notifications', resp2)
		deleted_num = int(resp2['X-Deleted-Notifications'])
		# at least the previous read notification should have been deleted (n1 plus the one we marked)
		remaining = Notification.objects.filter(user=self.user).count()
		self.assertEqual(remaining, 0)
