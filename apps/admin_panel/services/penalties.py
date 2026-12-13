"""Domain workflows for admin penalty management."""

import logging
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.urls import reverse

from apps.admin_panel.services.notifications import create_customer_notification
from apps.bookings.models import Booking, Penalty
from apps.bookings.services import AdvanceBookingService
from apps.rentals.models import CarInstance, Driver

logger = logging.getLogger(__name__)


class PenaltyValidationError(ValueError):
    """Validation failure with separate flash message and HTTP response text."""

    def __init__(self, flash_message: str, http_content: str):
        super().__init__(http_content)
        self.flash_message = flash_message
        self.http_content = http_content


def parse_penalty_entries(
    names: list[str], amounts: list[str]
) -> tuple[list[tuple[str, Decimal]], Decimal]:
    """Validate and quantize submitted penalty name/amount pairs."""
    parsed: list[tuple[str, Decimal]] = []
    total = Decimal("0.00")
    for name, amount_str in zip(names, amounts, strict=False):
        name = (name or "").strip()
        amount_str = (amount_str or "").strip()
        if not name and not amount_str:
            continue
        if not name or not amount_str:
            raise PenaltyValidationError(
                "Each penalty requires both a name and an amount.",
                "Invalid penalty entry.",
            )
        try:
            amount = Decimal(amount_str)
        except (InvalidOperation, ValueError, TypeError) as exc:
            raise PenaltyValidationError(
                f"Invalid amount provided for penalty: {name}",
                f"Invalid amount for {name}",
            ) from exc
        if not amount.is_finite() or amount <= 0:
            raise PenaltyValidationError(
                f"Invalid amount provided for penalty: {name}",
                f"Invalid amount for {name}",
            )
        amount = amount.quantize(Decimal("0.01"))
        parsed.append((name, amount))
        total += amount
    return parsed, total


@transaction.atomic
def apply_penalties_workflow(
    booking_pk: int,
    parsed_penalties: list[tuple[str, Decimal]],
    total_penalty_amount: Decimal,
) -> Booking:
    """Record penalties on a booking, updating vehicle, driver, and notifications."""
    booking = get_object_or_404(Booking.objects.select_for_update(), pk=booking_pk)
    if booking.status not in {Booking.Status.PAID, Booking.Status.PENALTY}:
        raise ValueError("Cannot record penalty for booking in its current state.")

    car_instance = (
        CarInstance.objects.select_for_update().get(pk=booking.car_instance_id)
        if booking.car_instance_id
        else None
    )
    driver = (
        Driver.objects.select_for_update().get(pk=booking.driver_id)
        if booking.driver_id
        else None
    )

    booking.penalties.all().delete()
    for name, amount in parsed_penalties:
        Penalty.objects.create(booking=booking, name=name, amount=amount)

    if total_penalty_amount > 0:
        booking.penalty_amount = total_penalty_amount
        booking.penalty_status = "unpaid"
        booking.status = Booking.Status.PENALTY
        booking.save(
            update_fields=["penalty_amount", "penalty_status", "status", "updated_at"]
        )

        if car_instance:
            car_instance.status = CarInstance.Status.MAINTENANCE
            car_instance.save(update_fields=["status", "updated_at"])
            logger.info(
                "Set CarInstance %s to MAINTENANCE due to penalty on booking #%s",
                car_instance.plate_number,
                booking.pk,
            )

        woken_bookings = AdvanceBookingService.wake_up_advance_booking(booking)
        if woken_bookings:
            logger.info(
                "Woke up %s advance booking(s) after adding penalty to booking #%s",
                len(woken_bookings),
                booking.pk,
            )

        if driver:
            try:
                with transaction.atomic():
                    driver.status = Driver.Status.AVAILABLE
                    driver.save(update_fields=["status"])
            except Exception as exc:
                logger.warning(
                    "Failed to update driver status for booking %s: %s",
                    getattr(booking, "id", None),
                    exc,
                )

        create_customer_notification(
            user=booking.user,
            notification_type="PENALTY_ADDED",
            title=f"Penalty added to Booking #{booking.pk}",
            message=f"A penalty of {total_penalty_amount} has been added to your booking #{booking.pk}.",
            link=f"{reverse('booking_list')}?tab=recent",
            related_booking_id=booking.pk,
            icon="fa-exclamation-triangle",
            color="red",
            priority=1,
        )
    else:
        booking.penalty_amount = Decimal("0.00")
        booking.penalty_status = "none"
        update_fields = ["penalty_amount", "penalty_status", "updated_at"]
        if booking.status == Booking.Status.PENALTY:
            booking.status = Booking.Status.PAID
            update_fields.append("status")
        booking.save(update_fields=update_fields)

    return booking


@transaction.atomic
def mark_penalty_paid_workflow(booking_pk: int) -> Booking:
    """Mark a booking's outstanding penalty as paid and complete the booking."""
    booking = get_object_or_404(Booking.objects.select_for_update(), pk=booking_pk)
    if booking.status != Booking.Status.PENALTY:
        raise ValueError("Booking does not have an outstanding penalty.")
    if not booking.car_instance_id:
        raise ValueError(
            f"Cannot complete penalty: No car instance assigned to Booking #{booking.pk}."
        )

    booking.status = Booking.Status.COMPLETED
    booking.penalty_status = "paid"
    booking.save(update_fields=["status", "penalty_status", "updated_at"])

    create_customer_notification(
        user=booking.user,
        notification_type="BOOKING_PAID",
        title=f"Penalty paid for Booking #{booking.pk}",
        message=f"Your penalty for booking #{booking.pk} has been marked as paid and the booking completed.",
        link=f"{reverse('booking_list')}?tab=recent",
        related_booking_id=booking.pk,
        icon="fa-dollar-sign",
        color="green",
        priority=0,
    )
    return booking


@transaction.atomic
def mark_delinquent_workflow(booking_pk: int) -> tuple[Booking, CarInstance, str]:
    """Mark a penalized booking as delinquent, deactivate customer, and close booking."""
    booking = get_object_or_404(Booking.objects.select_for_update(), pk=booking_pk)
    if booking.status != Booking.Status.PENALTY:
        raise ValueError("Booking does not have an outstanding penalty.")
    if not booking.car_instance_id:
        raise ValueError(
            f"Cannot mark delinquent: No car instance assigned to Booking #{booking.pk}."
        )

    car_instance = CarInstance.objects.select_for_update().get(
        pk=booking.car_instance_id
    )

    if booking.user:
        user = booking.user
        user.is_active = False
        user.save(update_fields=["is_active"])
        message_prefix = (
            f"User {user.username} has been marked as delinquent and their account deactivated."
        )
    else:
        message_prefix = (
            f"Walk-in customer {booking.customer_display_name} has been marked as delinquent."
        )

    booking.status = Booking.Status.COMPLETED
    booking.penalty_status = "delinquent"
    booking.save(update_fields=["status", "penalty_status", "updated_at"])

    other_live_booking = (
        Booking.objects.filter(
            Q(car_instance=car_instance) | Q(blocks_car_instance=car_instance),
            status__in=[
                Booking.Status.PENDING,
                Booking.Status.PENDING_CONFIRMATION,
                Booking.Status.APPROVED,
                Booking.Status.PAID,
                Booking.Status.PENALTY,
            ],
        )
        .exclude(pk=booking.pk)
        .exists()
    )
    if car_instance.status == CarInstance.Status.MAINTENANCE and not other_live_booking:
        car_instance.status = CarInstance.Status.AVAILABLE
        car_instance.save(update_fields=["status", "updated_at"])
        car_status_msg = f"Car {car_instance.plate_number} is now available."
    else:
        car_status_msg = (
            f"Car {car_instance.plate_number} status kept as "
            f"{car_instance.get_status_display()}."
        )
    message_prefix = f"{message_prefix} Booking #{booking.pk} closed. {car_status_msg}"

    create_customer_notification(
        user=booking.user,
        notification_type="PAYMENT_FAILED",
        title=f"Account action on Booking #{booking.pk}",
        message="Your account has been marked delinquent and deactivated. Contact support if this is an error.",
        link=f"{reverse('booking_list')}?tab=recent",
        related_booking_id=booking.pk,
        icon="fa-user-slash",
        color="red",
        priority=2,
    )
    return booking, car_instance, message_prefix
