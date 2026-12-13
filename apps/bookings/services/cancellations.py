"""Booking cancellation workflows."""

import logging

from django.core.cache import cache
from django.db import transaction
from django.utils import timezone

logger = logging.getLogger(__name__)

EXPIRED_BOOKINGS_LOCK_KEY = "bookings:expired_sweep_lock"


def _cancel_booking_locked(booking_id: int, *, notification_message: str) -> tuple[bool, str]:
    """Lock Booking -> CarInstance -> Driver atomically and cancel if still cancellable."""
    from django.contrib.auth.models import User

    from apps.admin_panel.models import Notification
    from apps.bookings.models import Booking
    from apps.rentals.models import CarInstance, Driver

    cancellable = (
        Booking.Status.PENDING,
        Booking.Status.APPROVED,
        Booking.Status.PENDING_CONFIRMATION,
    )

    with transaction.atomic():
        locked_booking = Booking.objects.select_for_update().filter(pk=booking_id).first()
        if locked_booking is None:
            return False, "Booking not found."

        if locked_booking.status not in cancellable:
            return (
                False,
                f"Booking #{locked_booking.id} cannot be cancelled because its status is '{locked_booking.get_status_display()}'.",
            )

        locked_instance = (
            CarInstance.objects.select_for_update().filter(pk=locked_booking.car_instance_id).first()
            if locked_booking.car_instance_id
            else None
        )
        locked_driver = (
            Driver.objects.select_for_update().filter(pk=locked_booking.driver_id).first()
            if locked_booking.driver_id
            else None
        )

        locked_booking.status = Booking.Status.CANCELED
        locked_booking.blocks_car_instance = None
        locked_booking.save(update_fields=["status", "blocks_car_instance", "updated_at"])

        if locked_instance is not None and locked_instance.status != CarInstance.Status.IN_USE:
            locked_instance.status = CarInstance.Status.AVAILABLE
            locked_instance.save(update_fields=["status", "updated_at"])
            logger.info(
                "Freed CarInstance %s from cancelled booking %s",
                locked_instance.plate_number,
                locked_booking.id,
            )

        if locked_driver is not None:
            locked_driver.status = Driver.Status.AVAILABLE
            locked_driver.save(update_fields=["status", "updated_at"])

        Notification.objects.bulk_create(
            [
                Notification(
                    user=admin,
                    message=notification_message,
                    link=f"/admin_panel/adminBookings/?tab=bookings&status=canceled&highlight={locked_booking.id}",
                )
                for admin in User.objects.filter(is_staff=True)
            ]
        )

    return True, "Booking has been successfully cancelled."


def cancel_booking_logic(booking, reason="Auto-cancelled due to payment timeout"):
    """Shared cancellation logic for a booking (locks Booking -> CarInstance -> Driver)."""
    try:
        ok, _msg = _cancel_booking_locked(
            booking.pk,
            notification_message=f"Booking #{booking.id} was auto-cancelled: {reason}",
        )
        if ok:
            logger.info("Successfully cancelled booking %s: %s", booking.id, reason)
        return ok
    except Exception:
        logger.exception("Error in cancel_booking_logic for booking %s", booking.id)
        return False


def check_and_cancel_expired_bookings(limit: int | None = None):
    """Cancel approved bookings that have exceeded the expiry threshold."""
    from datetime import timedelta

    from django.conf import settings

    from apps.bookings.models import Booking, Payment

    expiry_seconds = getattr(settings, "BOOKING_EXPIRY_SECONDS", 60)
    expiry_threshold = timezone.now() - timedelta(seconds=expiry_seconds)

    expired_qs = (
        Booking.objects.filter(
            status=Booking.Status.APPROVED,
            updated_at__lt=expiry_threshold,
        )
        .exclude(payment__status=Payment.PaymentStatus.SUCCEEDED)
        .values_list("pk", flat=True)
    )
    if limit is not None:
        expired_qs = expired_qs[:limit]
    expired_ids = list(expired_qs)

    cancelled_count = 0
    for booking_id in expired_ids:
        ok, _msg = _cancel_booking_locked(
            booking_id,
            notification_message=f"Booking #{booking_id} was auto-cancelled: Payment not received within time limit",
        )
        if ok:
            cancelled_count += 1

    if cancelled_count > 0:
        logger.info("Auto-cancelled %s expired booking(s)", cancelled_count)

    return cancelled_count


def check_and_cancel_expired_bookings_throttled(
    interval_seconds: int = 60, limit: int = 25
) -> int:
    """Run a bounded expired-booking sweep at most once per interval across workers."""
    if not cache.add(EXPIRED_BOOKINGS_LOCK_KEY, "1", timeout=interval_seconds):
        return 0
    return check_and_cancel_expired_bookings(limit=limit)


def cancel_customer_booking(booking, user=None):
    """
    Cancel an eligible customer booking atomically under row locks, release resources
    and shadow locks, and notify staff. Returns (success: bool, message: str).
    """
    username = (
        user.username
        if user
        else (booking.user.username if booking.user else "Customer")
    )
    try:
        return _cancel_booking_locked(
            booking.pk,
            notification_message=f"Booking #{booking.id} was cancelled by {username}.",
        )
    except Exception:
        logger.exception("Error cancelling booking %s", booking.id)
        return (
            False,
            "An unexpected error occurred while trying to cancel the booking. Please try again.",
        )
