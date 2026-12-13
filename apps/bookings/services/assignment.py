"""Booking assignment workflows."""

from django.db import transaction
from django.db.models import Q


def assign_car_instance_to_booking(booking):
    """Assign an available car instance to a booking, honoring shadow locks."""
    from apps.bookings.models import Booking
    from apps.rentals.models import CarInstance

    try:
        with transaction.atomic():
            available = CarInstance.objects.filter(
                car=booking.car, status=CarInstance.Status.AVAILABLE
            )

            # Instances held (shadow lock / assignment / overdue penalty) by OTHER bookings
            busy = (
                Booking.objects.blocking_overlap(
                    booking.pickup_date, booking.return_date
                )
                .filter(
                    Q(blocks_car_instance__car=booking.car)
                    | Q(car_instance__car=booking.car)
                )
                .exclude(pk=booking.pk)
            )
            held_ids = set(
                busy.exclude(blocks_car_instance=None).values_list(
                    "blocks_car_instance_id", flat=True
                )
            ) | set(
                busy.exclude(car_instance=None).values_list(
                    "car_instance_id", flat=True
                )
            )
            available = available.exclude(pk__in=held_ids)

            available_instance = None
            if booking.blocks_car_instance_id:
                # This booking's own shadow-locked instance takes priority
                available_instance = (
                    available.filter(pk=booking.blocks_car_instance_id)
                    .select_for_update()
                    .first()
                )
            if not available_instance:
                available_instance = (
                    available.select_for_update().order_by("mileage").first()
                )

            if not available_instance:
                return (
                    False,
                    f"No available instances found for {booking.car.brand} {booking.car.name}.",
                )

            booking.car_instance = available_instance
            booking.blocks_car_instance = None  # lock converted into a real assignment
            available_instance.status = CarInstance.Status.BOOKED
            booking.save(
                update_fields=["car_instance", "blocks_car_instance", "updated_at"]
            )
            available_instance.save(update_fields=["status", "updated_at"])
            return (
                True,
                f"Assigned instance {available_instance.plate_number} ({available_instance.mileage:,} km)",
            )
    except Exception as exc:
        return False, f"Error assigning instance: {str(exc)}"
