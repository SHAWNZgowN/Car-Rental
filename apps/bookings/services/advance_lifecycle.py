"""Lifecycle scheduling and cancellation triggers for Advance Bookings."""

from __future__ import annotations

import logging

from django.contrib.auth.models import User
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from apps.admin_panel.models import Notification
from apps.bookings.models import AdvanceBookingRequest, Booking
from apps.rentals.models import CarInstance

logger = logging.getLogger(__name__)


class AdvanceBookingLifecycleService:
    """Domain service managing advance booking transitions, wakeups, and expirations."""

    @classmethod
    def confirm_advance_booking(cls, booking: Booking) -> tuple[bool, Booking | str]:
        """Transition a PENDING_CONFIRMATION booking to PENDING status."""
        if booking.status != Booking.Status.PENDING_CONFIRMATION:
            return (False, "Booking is not in PENDING_CONFIRMATION status")

        try:
            booking.status = Booking.Status.PENDING
            booking.save(update_fields=["status", "updated_at"])

            if hasattr(booking, "advance_request"):
                booking.advance_request.status = (
                    AdvanceBookingRequest.Status.AUTO_CONFIRMED
                )
                booking.advance_request.save(update_fields=["status", "updated_at"])

            logger.info("Confirmed advance booking #%s", booking.id)
            return (True, booking)
        except Exception as exc:
            logger.error(
                "Error confirming advance booking #%s: %s",
                booking.id,
                exc,
                exc_info=True,
            )
            return (False, str(exc))

    @classmethod
    def wake_up_advance_booking(cls, completed_booking: Booking) -> list[Booking]:
        """Wake up advance bookings that were waiting for a completed rental."""
        if completed_booking.status == Booking.Status.PENALTY:
            return []
        if (
            completed_booking.car_instance_id
            and CarInstance.objects.filter(
                pk=completed_booking.car_instance_id,
                status=CarInstance.Status.MAINTENANCE,
            ).exists()
        ):
            return []

        woken_bookings: list[Booking] = []

        try:
            with transaction.atomic():
                waiting_bookings = Booking.objects.filter(
                    conflicting_with_active_booking=completed_booking,
                    status=Booking.Status.PENDING_CONFIRMATION,
                )

                for advance_booking in waiting_bookings:
                    advance_booking.status = Booking.Status.PENDING
                    advance_booking.save(update_fields=["status", "updated_at"])

                    try:
                        with transaction.atomic():
                            if hasattr(advance_booking, "advance_request"):
                                advance_booking.advance_request.status = (
                                    AdvanceBookingRequest.Status.AUTO_CONFIRMED
                                )
                                advance_booking.advance_request.save(
                                    update_fields=["status", "updated_at"]
                                )
                    except Exception as exc:
                        logger.warning(
                            "Could not update AdvanceBookingRequest for booking #%s: %s",
                            advance_booking.id,
                            exc,
                        )

                    try:
                        with transaction.atomic():
                            booking_list_url = reverse("booking_list")
                            Notification.objects.create(
                                user=advance_booking.user,
                                audience=Notification.Audience.CUSTOMER,
                                notification_type=Notification.NotificationType.BOOKING_UPDATE,
                                title="Your Reserved Car Has Returned!",
                                message=(
                                    f"Great news! The {advance_booking.car.name} you reserved is now back. "
                                    f"Please review and confirm your booking #{advance_booking.id}."
                                ),
                                link=f"{booking_list_url}?highlight={advance_booking.id}",
                                related_booking_id=advance_booking.id,
                                icon="fa-car",
                                color="green",
                                priority=1,
                            )
                    except Exception as exc:
                        logger.warning(
                            "Could not create notification for advance booking #%s: %s",
                            advance_booking.id,
                            exc,
                        )

                    woken_bookings.append(advance_booking)
                    logger.info(
                        "Woke up advance booking #%s for user %s",
                        advance_booking.id,
                        advance_booking.user.username,
                    )

            return woken_bookings
        except Exception as exc:
            logger.error(
                "Error waking up advance bookings for completed booking #%s: %s",
                completed_booking.id,
                exc,
                exc_info=True,
            )
            return []

    @classmethod
    def cancel_advance_booking(
        cls, booking: Booking, reason: str = "Advance booking cancelled"
    ) -> bool:
        """Cancel an advance booking and release any blocked instance."""
        try:
            with transaction.atomic():
                booking.status = Booking.Status.CANCELED
                booking.blocks_car_instance = None
                booking.save(
                    update_fields=["status", "blocks_car_instance", "updated_at"]
                )

                if hasattr(booking, "advance_request"):
                    booking.advance_request.status = (
                        AdvanceBookingRequest.Status.CANCELED
                    )
                    booking.advance_request.save(update_fields=["status", "updated_at"])

                admins = list(User.objects.filter(is_staff=True))
                if admins:
                    Notification.objects.bulk_create(
                        [
                            Notification(
                                user=admin,
                                message=f"Advance booking #{booking.id} was cancelled: {reason}",
                                link=f"/admin_panel/adminBookings/?tab=bookings&status=canceled&highlight={booking.id}",
                            )
                            for admin in admins
                        ]
                    )

                logger.info("Cancelled advance booking #%s: %s", booking.id, reason)
                return True
        except Exception as exc:
            logger.error(
                "Error cancelling advance booking #%s: %s",
                booking.id,
                exc,
                exc_info=True,
            )
            return False

    @classmethod
    def process_expired_grace_periods(cls, *, dry_run: bool = False) -> dict[str, int]:
        """Scan and confirm advance bookings whose grace period has expired."""
        now = timezone.now()
        expired_bookings = Booking.objects.filter(
            status=Booking.Status.PENDING_CONFIRMATION,
            grace_period_expires__lt=now,
        ).select_related("user", "car", "blocks_car_instance")

        total = expired_bookings.count()
        if dry_run or total == 0:
            return {"total": total, "confirmed": 0, "errors": 0}

        confirmed_count = 0
        error_count = 0
        admins = list(User.objects.filter(is_staff=True))

        for booking in expired_bookings:
            try:
                with transaction.atomic():
                    locked = Booking.objects.select_for_update().get(pk=booking.pk)
                    if locked.status != Booking.Status.PENDING_CONFIRMATION:
                        continue

                    locked.status = Booking.Status.PENDING
                    locked.save(update_fields=["status", "updated_at"])

                    req = AdvanceBookingRequest.objects.filter(booking=locked).first()
                    if req:
                        req.status = AdvanceBookingRequest.Status.CONFIRMED
                        req.save(update_fields=["status", "updated_at"])

                    Notification.objects.create(
                        user=locked.user,
                        audience=Notification.Audience.CUSTOMER,
                        notification_type=Notification.NotificationType.BOOKING_APPROVED,
                        title=f"Advance Booking #{locked.id} Confirmed",
                        message=(
                            f"Your advance booking for {locked.car.name} has been confirmed. "
                            f"It is now awaiting admin approval."
                        ),
                        link="/bookings/my-bookings/?tab=recent",
                        related_booking_id=locked.id,
                        icon="fa-check-circle",
                        color="indigo",
                        priority=1,
                    )

                    if admins:
                        customer_label = (
                            locked.user.get_full_name() or locked.user.username
                        )
                        Notification.objects.bulk_create(
                            [
                                Notification(
                                    user=admin,
                                    audience=Notification.Audience.STAFF,
                                    notification_type=Notification.NotificationType.BOOKING_APPROVED,
                                    title=f"Advance Booking #{locked.id} Ready for Review",
                                    message=(
                                        f"Grace period expired for advance booking #{locked.id}. "
                                        f"Customer: {customer_label}. "
                                        f"Car: {locked.car.name}. Ready for approval."
                                    ),
                                    link=f"/admin_panel/adminBookings/?tab=bookings&highlight={locked.id}",
                                    related_booking_id=locked.id,
                                    icon="fa-clock",
                                    color="indigo",
                                    priority=2,
                                )
                                for admin in admins
                            ]
                        )

                    confirmed_count += 1
            except Exception as exc:
                error_count += 1
                logger.error(
                    "Error auto-confirming booking #%s: %s",
                    booking.id,
                    exc,
                    exc_info=True,
                )

        return {"total": total, "confirmed": confirmed_count, "errors": error_count}
