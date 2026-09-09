# users/management/commands/create_test_customer_notification.py
"""
Management command to create test customer notifications for testing HTMX polling.
Usage: python manage.py create_test_customer_notification <user_id>
"""

from django.contrib.auth.models import User
from django.core.management.base import BaseCommand

from apps.admin_panel.models import Notification


class Command(BaseCommand):
    help = "Creates a test customer notification for testing HTMX polling"

    def add_arguments(self, parser):
        parser.add_argument(
            "user_id", type=int, help="User ID to create notification for"
        )

    def handle(self, *args, **options):
        user_id = options["user_id"]

        try:
            user = User.objects.get(id=user_id)
        except User.DoesNotExist:
            self.stdout.write(
                self.style.ERROR(f"User with ID {user_id} does not exist")
            )
            return

        # Create a test notification
        notification = Notification.objects.create(
            user=user,
            audience=Notification.Audience.CUSTOMER,
            notification_type=Notification.NotificationType.BOOKING_APPROVED,
            title="Your booking has been approved!",
            message="Great news! Your booking request has been approved by our team.",
            link="/bookings/my-bookings/",
            icon="fa-check-circle",
            color="green",
            priority=1,
            related_booking_id=123,
        )

        self.stdout.write(
            self.style.SUCCESS(
                f"Successfully created test notification (ID: {notification.id}) for user {user.username}"
            )
        )
