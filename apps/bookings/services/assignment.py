"""Booking assignment workflows."""

from django.db import transaction


@transaction.atomic
def assign_car_instance_to_booking(booking):
    """Assign an available car instance to a booking."""
    from apps.rentals.models import CarInstance

    try:
        available_instance = (
            CarInstance.objects.filter(
                car=booking.car,
                status=CarInstance.Status.AVAILABLE,
            )
            .select_for_update()
            .order_by("mileage")
            .first()
        )
    except Exception as exc:
        return False, f"Database error while fetching instance: {str(exc)}"

    if not available_instance:
        return (
            False,
            f"No available instances found for {booking.car.brand} {booking.car.name}.",
        )

    try:
        booking.car_instance = available_instance
        available_instance.status = CarInstance.Status.BOOKED
        booking.save(update_fields=["car_instance", "updated_at"])
        available_instance.save(update_fields=["status", "updated_at"])
        return (
            True,
            f"Assigned instance {available_instance.plate_number} ({available_instance.mileage:,} km)",
        )
    except Exception as exc:
        return False, f"Error assigning instance: {str(exc)}"
