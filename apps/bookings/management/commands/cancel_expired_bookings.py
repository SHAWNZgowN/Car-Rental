"""Management command to cancel expired unpaid approved bookings."""

from django.core.management.base import BaseCommand

from apps.bookings.services.cancellations import check_and_cancel_expired_bookings


class Command(BaseCommand):
    help = "Cancel approved bookings whose payment window has expired."

    def handle(self, *args, **options):
        cancelled = check_and_cancel_expired_bookings()
        self.stdout.write(
            self.style.SUCCESS(f"Cancelled {cancelled} expired booking(s).")
        )
