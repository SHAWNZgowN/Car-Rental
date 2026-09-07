"""Booking cancellation workflows."""

import logging

from django.db import transaction
from django.utils import timezone


logger = logging.getLogger(__name__)


def cancel_booking_logic(booking, reason="Auto-cancelled due to payment timeout"):
    """Shared cancellation logic for a booking."""
    from apps.admin_panel.models import Notification
    from django.contrib.auth.models import User
    from apps.rentals.models import CarInstance, Driver

    try:
        booking.status = booking.Status.CANCELED
        booking.save(update_fields=["status", "updated_at"])

        if booking.car_instance:
            booking.car_instance.status = CarInstance.Status.AVAILABLE
            booking.car_instance.save(update_fields=["status", "updated_at"])
            logger.info(
                "Freed CarInstance %s from cancelled booking %s",
                booking.car_instance.plate_number,
                booking.id,
            )

        if booking.driver:
            try:
                booking.driver.status = Driver.Status.AVAILABLE
                booking.driver.save(update_fields=["status", "updated_at"])
            except Exception:
                logger.exception("Failed to free driver for cancelled booking %s", booking.id)

        admins = User.objects.filter(is_staff=True)
        for admin in admins:
            Notification.objects.create(
                user=admin,
                message=f"Booking #{booking.id} was auto-cancelled: {reason}",
                link=f"/admin_panel/adminBookings/?tab=bookings&status=canceled&highlight={booking.id}",
            )

        logger.info("Successfully cancelled booking %s: %s", booking.id, reason)
        return True
    except Exception:
        logger.exception("Error in cancel_booking_logic for booking %s", booking.id)
        return False


def check_and_cancel_expired_bookings():
    """Cancel approved bookings that have exceeded the expiry threshold."""
    from datetime import timedelta
    from django.conf import settings
    from apps.bookings.models import Booking

    expiry_seconds = getattr(settings, "BOOKING_EXPIRY_SECONDS", 60)
    expiry_threshold = timezone.now() - timedelta(seconds=expiry_seconds)

    expired_bookings = Booking.objects.filter(
        status=Booking.Status.APPROVED,
        updated_at__lt=expiry_threshold,
    ).select_related("car_instance")

    cancelled_count = 0
    for booking in expired_bookings:
        with transaction.atomic():
            try:
                booking.refresh_from_db()
                if booking.status == Booking.Status.APPROVED:
                    if cancel_booking_logic(
                        booking, reason="Payment not received within time limit"
                    ):
                        cancelled_count += 1
            except Booking.DoesNotExist:
                continue

    if cancelled_count > 0:
        logger.info("Auto-cancelled %s expired booking(s)", cancelled_count)

    return cancelled_count
