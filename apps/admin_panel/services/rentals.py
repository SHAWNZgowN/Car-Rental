"""Domain workflows for admin rental start and completion."""

import logging

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.urls import reverse

from apps.admin_panel.services.notifications import create_customer_notification
from apps.bookings.models import Booking
from apps.bookings.services import AdvanceBookingService
from apps.rentals.models import CarInstance, Driver

logger = logging.getLogger(__name__)


@transaction.atomic
def start_rental_workflow(booking_pk: int) -> tuple[Booking, CarInstance]:
    """Transition a paid booking's vehicle from BOOKED to IN_USE."""
    booking = get_object_or_404(Booking.objects.select_for_update(), pk=booking_pk)
    if booking.status != Booking.Status.PAID:
        raise ValueError("Cannot mark as picked up: Booking is not in 'Paid' state.")
    if not booking.car_instance_id:
        raise ValueError(
            f"Cannot start rental: No car instance assigned to Booking #{booking.pk}."
        )

    car_instance = CarInstance.objects.select_for_update().get(
        pk=booking.car_instance_id
    )
    if car_instance.status != CarInstance.Status.BOOKED:
        raise ValueError(
            "Cannot start rental: Assigned vehicle is not in 'Booked' state."
        )

    car_instance.status = CarInstance.Status.IN_USE
    car_instance.save(update_fields=["status", "updated_at"])

    booking.status = Booking.Status.PAID
    booking.save(update_fields=["status", "updated_at"])

    create_customer_notification(
        user=booking.user,
        notification_type="PICKUP_TODAY",
        title=f"Booking #{booking.pk} picked up",
        message=f"Your booking #{booking.pk} is now in use. Drive safe!",
        link=f"{reverse('booking_list')}?tab=recent",
        related_booking_id=booking.pk,
        icon="fa-truck-moving",
        color="blue",
        priority=0,
    )
    return booking, car_instance


@transaction.atomic
def complete_rental_workflow(
    booking_pk: int,
    *,
    action: str,
    check_car_first: bool = False,
    maintenance_message: str | None = None,
) -> tuple[Booking, CarInstance]:
    """Complete an in-use rental, setting vehicle to AVAILABLE or MAINTENANCE."""
    booking = get_object_or_404(Booking.objects.select_for_update(), pk=booking_pk)

    if check_car_first:
        if not booking.car_instance_id:
            raise ValueError(f"No car instance assigned to Booking #{booking.pk}.")
        if booking.status != Booking.Status.PAID:
            raise ValueError("Invalid booking status. Must be PAID.")
    else:
        if booking.status != Booking.Status.PAID:
            raise ValueError(
                "Cannot complete rental: Booking is not in 'Paid' state."
            )
        if not booking.car_instance_id:
            raise ValueError(
                f"Cannot complete rental: No car instance assigned to Booking #{booking.pk}."
            )

    car_instance = CarInstance.objects.select_for_update().get(
        pk=booking.car_instance_id
    )
    if car_instance.status != CarInstance.Status.IN_USE:
        raise ValueError(
            "Assigned vehicle is not currently in use."
            if check_car_first
            else "Cannot complete rental: Assigned vehicle is not currently in use."
        )

    driver = (
        Driver.objects.select_for_update().get(pk=booking.driver_id)
        if booking.driver_id
        else None
    )

    booking.status = Booking.Status.COMPLETED
    booking.save(update_fields=["status", "updated_at"])

    if action == "ok":
        car_instance.status = CarInstance.Status.AVAILABLE
        notif_message = (
            f"Your booking #{booking.pk} has been completed. "
            "Thank you for using our service!"
        )
        icon, color = "fa-check-double", "green"
    else:
        car_instance.status = CarInstance.Status.MAINTENANCE
        notif_message = (
            maintenance_message
            or f"Your booking #{booking.pk} has been completed. "
            "The vehicle has been sent for maintenance."
        )
        icon, color = "fa-tools", "orange"

    car_instance.save(update_fields=["status", "updated_at"])

    if action == "ok":
        woken_bookings = AdvanceBookingService.wake_up_advance_booking(booking)
        if woken_bookings:
            logger.info(
                "Woke up %s advance booking(s) after completing booking #%s",
                len(woken_bookings),
                booking.pk,
            )

    create_customer_notification(
        user=booking.user,
        notification_type="BOOKING_COMPLETED",
        title=f"Booking #{booking.pk} completed",
        message=notif_message,
        link=f"{reverse('booking_list')}?tab=history",
        related_booking_id=booking.pk,
        icon=icon,
        color=color,
        priority=0,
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

    return booking, car_instance
