"""
Management Command: process_advance_bookings

Processes advance bookings with expired grace periods by transitioning
them from PENDING_CONFIRMATION to PENDING status.

Suggested Cron Schedule: Every 15 minutes
Example: */15 * * * * cd /path/to/project && python manage.py process_advance_bookings
"""

from django.core.management.base import BaseCommand
from django.utils import timezone
from django.db import transaction
from apps.bookings.models import Booking, AdvanceBookingRequest
from apps.admin_panel.models import Notification
from django.contrib.auth.models import User
import logging

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = 'Process advance bookings with expired grace periods'

    def add_arguments(self, parser):
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Show what would be processed without making changes',
        )

    def handle(self, *args, **options):
        """
        Main command entry point.
        
        1. Find PENDING_CONFIRMATION bookings with grace_period_expires < now
        2. Transition each to PENDING status
        3. Update audit trail (AdvanceBookingRequest)
        4. Send confirmation notifications
        5. Log results
        """
        dry_run = options.get('dry_run', False)
        now = timezone.now()
        
        # Query expired grace period bookings
        expired_bookings = Booking.objects.filter(
            status=Booking.Status.PENDING_CONFIRMATION,
            grace_period_expires__lt=now
        ).select_related('user', 'car', 'blocks_car_instance')
        
        count = expired_bookings.count()
        
        if count == 0:
            self.stdout.write(self.style.SUCCESS('No expired grace period bookings found.'))
            return
        
        self.stdout.write(f'Found {count} booking(s) with expired grace periods.')
        
        if dry_run:
            self.stdout.write(self.style.WARNING('DRY RUN - No changes will be made.'))
            for booking in expired_bookings:
                self.stdout.write(f'  - Booking #{booking.id}: {booking.car.name} for {booking.user.username}')
            return
        
        confirmed_count = 0
        error_count = 0
        
        for booking in expired_bookings:
            try:
                with transaction.atomic():
                    success = self._confirm_booking(booking)
                    if success:
                        confirmed_count += 1
                        self.stdout.write(
                            self.style.SUCCESS(f'  ✓ Confirmed booking #{booking.id}')
                        )
                    else:
                        error_count += 1
                        self.stdout.write(
                            self.style.ERROR(f'  ✗ Failed to confirm booking #{booking.id}')
                        )
            except Exception as e:
                error_count += 1
                logger.exception(f'Error processing booking #{booking.id}: {e}')
                self.stdout.write(
                    self.style.ERROR(f'  ✗ Error on booking #{booking.id}: {str(e)}')
                )
        
        self.stdout.write('')
        self.stdout.write(self.style.SUCCESS(f'Completed: {confirmed_count} confirmed, {error_count} errors.'))

    def _confirm_booking(self, booking):
        """
        Transition a single booking from PENDING_CONFIRMATION to PENDING.
        
        Returns:
            bool: True if successful, False otherwise.
        """
        # Lock and refresh booking
        booking = Booking.objects.select_for_update().get(pk=booking.pk)
        
        # Double-check status (race condition protection)
        if booking.status != Booking.Status.PENDING_CONFIRMATION:
            logger.warning(f'Booking #{booking.id} is no longer PENDING_CONFIRMATION, skipping.')
            return False
        
        # Transition status
        booking.status = Booking.Status.PENDING
        booking.save(update_fields=['status', 'updated_at'])
        
        # Update audit trail
        try:
            advance_request = AdvanceBookingRequest.objects.filter(booking=booking).first()
            if advance_request:
                advance_request.status = AdvanceBookingRequest.Status.CONFIRMED
                advance_request.save(update_fields=['status', 'updated_at'])
        except Exception as e:
            logger.warning(f'Could not update AdvanceBookingRequest for booking #{booking.id}: {e}')
        
        # Send notification to customer
        try:
            Notification.objects.create(
                user=booking.user,
                audience=Notification.Audience.CUSTOMER,
                notification_type=Notification.NotificationType.BOOKING_APPROVED,
                title=f'Advance Booking #{booking.id} Confirmed',
                message=(
                    f'Your advance booking for {booking.car.name} has been confirmed. '
                    f'It is now awaiting admin approval.'
                ),
                link=f'/bookings/my-bookings/?tab=recent',
                related_booking_id=booking.id,
                icon='fa-check-circle',
                color='indigo',
                priority=1,
            )
        except Exception as e:
            logger.warning(f'Could not create notification for booking #{booking.id}: {e}')
        
        # Notify admins
        try:
            admins = User.objects.filter(is_staff=True)
            for admin in admins:
                Notification.objects.create(
                    user=admin,
                    audience=Notification.Audience.STAFF,
                    notification_type=Notification.NotificationType.BOOKING_APPROVED,
                    title=f'Advance Booking #{booking.id} Ready for Review',
                    message=(
                        f'Grace period expired for advance booking #{booking.id}. '
                        f'Customer: {booking.user.get_full_name() or booking.user.username}. '
                        f'Car: {booking.car.name}. Ready for approval.'
                    ),
                    link=f'/admin_panel/adminBookings/?tab=bookings&highlight={booking.id}',
                    related_booking_id=booking.id,
                    icon='fa-clock',
                    color='indigo',
                    priority=2,
                )
        except Exception as e:
            logger.warning(f'Could not notify admins for booking #{booking.id}: {e}')
        
        logger.info(f'Auto-confirmed advance booking #{booking.id} after grace period expired.')
        return True
