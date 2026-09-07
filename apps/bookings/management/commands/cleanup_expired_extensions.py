"""
Management command to clean up expired RESERVED booking extensions.

This command should be run periodically (e.g., via cron every 5-10 minutes)
to cancel RESERVED extensions that have exceeded their TTL (reserved_until).

Usage:
    python manage.py cleanup_expired_extensions

Cron example (run every 5 minutes):
    */5 * * * * cd /path/to/project && python manage.py cleanup_expired_extensions
"""

from django.core.management.base import BaseCommand
from django.utils import timezone
from apps.bookings.models import BookingExtension
import logging

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = 'Cancel expired RESERVED booking extensions to free up capacity'

    def add_arguments(self, parser):
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Show what would be cancelled without actually cancelling',
        )

    def handle(self, *args, **options):
        dry_run = options['dry_run']
        now = timezone.now()
        
        # Find expired RESERVED extensions
        expired_qs = BookingExtension.objects.filter(
            status=BookingExtension.Status.RESERVED,
            reserved_until__lt=now
        )
        
        count = expired_qs.count()
        
        if count == 0:
            self.stdout.write(
                self.style.SUCCESS('No expired extension reservations found.')
            )
            return
        
        if dry_run:
            self.stdout.write(
                self.style.WARNING(f'[DRY RUN] Would cancel {count} expired extension reservations:')
            )
            for ext in expired_qs[:10]:  # Show first 10
                self.stdout.write(
                    f'  - Extension #{ext.id} for Booking #{ext.booking.id} '
                    f'(expired: {ext.reserved_until})'
                )
            if count > 10:
                self.stdout.write(f'  ... and {count - 10} more')
        else:
            # Actually cancel the expired reservations
            updated_count = expired_qs.update(
                status=BookingExtension.Status.CANCELLED,
                updated_at=now
            )
            
            self.stdout.write(
                self.style.SUCCESS(
                    f'Successfully cancelled {updated_count} expired extension reservations'
                )
            )
            
            logger.info(f"Cleanup: Cancelled {updated_count} expired RESERVED extensions")
