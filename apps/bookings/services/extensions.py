"""Extension workflow helpers."""

import logging
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings
from django.contrib.auth.models import User
from django.db import connection, transaction
from django.db.models import Q
from django.utils import timezone

from apps.admin_panel.models import Notification
from apps.bookings.models import Booking, BookingExtension
from apps.rentals.models import CarInstance, Driver
from config.utils.availability import turnaround_buffer_days

logger = logging.getLogger(__name__)


def check_extension_feasibility(booking, new_return_date):
    """Validate if a booking extension is allowed."""
    if booking.status != Booking.Status.PAID:
        return False, "Booking must be in PAID status to extend."

    if not booking.car_instance:
        return False, "No vehicle assigned to this booking."

    if booking.car_instance.status != booking.car_instance.Status.IN_USE:
        return False, "Assigned vehicle is not currently in use."

    today = timezone.localdate()
    if new_return_date <= booking.return_date:
        return False, "New return date must be after your current return date."

    if new_return_date < today:
        return False, "Return date cannot be in the past."

    max_days = getattr(settings, "MAX_EXTENSION_DAYS", 30)
    if (new_return_date - booking.return_date).days > max_days:
        return False, f"Extensions cannot exceed {max_days} days."

    if (
        booking.user_id
        and Booking.objects.filter(
            user_id=booking.user_id,
            pickup_date__gt=booking.return_date,
            status__in=[
                Booking.Status.PENDING_CONFIRMATION,
                Booking.Status.PENDING,
                Booking.Status.APPROVED,
                Booking.Status.PAID,
            ],
        )
        .exclude(pk=booking.pk)
        .exists()
    ):
        return False, "You have another booking scheduled after this one."

    available_count = booking.car.get_available_count_for_dates(
        booking.return_date,
        new_return_date,
        exclude_booking_pk=booking.pk,
    )

    reserved_extensions = (
        BookingExtension.objects.filter(
            booking__car=booking.car,
            status=BookingExtension.Status.RESERVED,
            previous_return_date__lt=new_return_date,
            new_return_date__gt=booking.return_date,
            reserved_until__gt=timezone.now(),
        )
        .exclude(booking=booking)
        .count()
    )

    if available_count - reserved_extensions <= 0:
        return False, "No availability for the selected extension period."

    buffer_days = turnaround_buffer_days()
    buffered_return = new_return_date + timedelta(days=buffer_days)
    blocking_statuses = [
        Booking.Status.PENDING_CONFIRMATION,
        Booking.Status.PENDING,
        Booking.Status.APPROVED,
        Booking.Status.PAID,
        Booking.Status.PENALTY,
    ]

    overlapping_bookings = (
        Booking.objects.filter(
            car=booking.car,
            car_instance=booking.car_instance,
            pickup_date__lte=buffered_return,
            return_date__gt=booking.return_date,
            status__in=blocking_statuses,
        )
        .exclude(pk=booking.pk)
        .exists()
    )

    if overlapping_bookings:
        return False, "Your assigned vehicle is already reserved for another booking during this period."

    shadow_lock_conflict = (
        Booking.objects.filter(
            blocks_car_instance=booking.car_instance,
            pickup_date__lte=buffered_return,
            return_date__gt=booking.return_date,
            status__in=blocking_statuses,
        )
        .exclude(pk=booking.pk)
        .exists()
    )

    if shadow_lock_conflict:
        return (
            False,
            f"Another customer has reserved this vehicle. You must return by {(new_return_date - timedelta(days=buffer_days + 1)).strftime('%b %d')} to allow for vehicle preparation.",
        )

    if booking.with_driver:
        if booking.driver_id:
            driver = (
                Driver.objects.select_for_update().get(pk=booking.driver_id)
                if connection.in_atomic_block
                else booking.driver
            )
            if driver.status == Driver.Status.LEAVE:
                return False, "Your assigned driver is unavailable for the extended dates."
            driver_conflict = (
                Booking.objects.filter(driver=driver)
                .filter(
                    Q(status__in=blocking_statuses, pickup_date__lte=buffered_return, return_date__gt=booking.return_date)
                    | Q(status=Booking.Status.PENALTY)
                )
                .exclude(pk=booking.pk)
                .exists()
            )
            if driver_conflict:
                return False, "Your assigned driver is already booked during the extended period."
        elif (
            Driver.get_available_driver_count(
                booking.return_date, new_return_date, exclude_booking_pk=booking.pk
            )
            <= 0
        ):
            return False, "No driver is available for the extended period."

    return True, None


def try_finalize_extension(extension_id, payment_intent_id):
    """Apply a paid extension atomically without raising on business-rule rejections.

    Returns (ok, message, extension). Expected rejections (expired reservation,
    availability conflict, already-cancelled) persist CANCELLED/FAILED cleanly
    inside the current transaction without triggering an outer rollback.
    """
    booking_id = (
        BookingExtension.objects.filter(pk=extension_id)
        .values_list("booking_id", flat=True)
        .first()
    )
    with transaction.atomic():
        booking = (
            Booking.objects.select_for_update().get(pk=booking_id)
            if booking_id is not None
            else None
        )
        extension = BookingExtension.objects.select_for_update().get(pk=extension_id)

        if extension.status == BookingExtension.Status.PAID:
            logger.info(
                "Extension #%s already marked as PAID (idempotent)", extension_id
            )
            return True, "Extension payment already confirmed!", extension

        if extension.status in (
            BookingExtension.Status.CANCELLED,
            BookingExtension.Status.FAILED,
        ):
            return (
                False,
                f"Cannot finalize a {extension.get_status_display().lower()} extension.",
                extension,
            )

        if extension.is_reservation_expired():
            extension.status = BookingExtension.Status.CANCELLED
            extension.save(update_fields=["status", "updated_at"])
            logger.error("Extension #%s rejected: reservation expired", extension_id)
            return False, "Extension reservation has expired.", extension

        if booking.car_instance_id:
            CarInstance.objects.select_for_update().get(pk=booking.car_instance_id)
        if booking.driver_id:
            Driver.objects.select_for_update().get(pk=booking.driver_id)
        allowed, reason = check_extension_feasibility(
            booking, extension.new_return_date
        )
        if not allowed:
            extension.status = BookingExtension.Status.FAILED
            extension.save(update_fields=["status", "updated_at"])
            logger.error("Extension #%s rejected: %s", extension_id, reason)
            return False, f"Extension conflict: {reason}", extension

        finalized = _apply_extension(extension, booking, payment_intent_id)
        return (
            True,
            f"Booking extended successfully! New return date: {finalized.new_return_date.strftime('%B %d, %Y')}",
            finalized,
        )


def finalize_extension(extension_id, payment_intent_id):
    """Apply a paid extension atomically, raising ValueError on rejection."""
    ok, message, extension = try_finalize_extension(extension_id, payment_intent_id)
    if not ok:
        raise ValueError(message)
    return extension


def _apply_extension(extension, booking, payment_intent_id):
    """Mark the extension paid and roll its totals into the (locked) booking."""
    extension.mark_paid(payment_intent_id)

    booking.return_date = extension.new_return_date
    booking.number_of_days += extension.number_of_days
    booking.total_price = (booking.total_price + extension.subtotal).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    booking.driver_fee = (booking.driver_fee + extension.driver_fee).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    booking.convenience_fee = (
        booking.convenience_fee + extension.convenience_fee
    ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    booking.grand_total = (booking.grand_total + extension.total).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )

    booking.save(
        update_fields=[
            "return_date",
            "number_of_days",
            "total_price",
            "driver_fee",
            "convenience_fee",
            "grand_total",
            "updated_at",
        ],
        skip_driver_validation=True,
    )

    try:
        with transaction.atomic():
            Notification.objects.bulk_create(
                [
                    Notification(
                        user=staff,
                        audience=Notification.Audience.STAFF,
                        notification_type=Notification.NotificationType.BOOKING_PAID,
                        title=f"Booking #{booking.pk} Extended",
                        message=f"{booking.customer_display_name} extended booking to {booking.return_date.strftime('%b %d, %Y')}. New total: ₱{booking.grand_total:,.2f}",
                        link=f"/admin_panel/adminBookings/?tab=returns&highlight={booking.pk}",
                        related_booking_id=booking.pk,
                        icon="fa-calendar-plus",
                        color="blue",
                        priority=1,
                    )
                    for staff in User.objects.filter(is_staff=True)
                ]
            )
    except Exception as exc:
        logger.warning(
            "Failed to notify staff for extension #%s on booking #%s: %s",
            extension.id,
            booking.pk,
            exc,
        )

    logger.info(
        "Extension #%s finalized for Booking #%s. New return: %s, New total: ₱%s",
        extension.id,
        booking.pk,
        booking.return_date,
        booking.grand_total,
    )
    return extension
