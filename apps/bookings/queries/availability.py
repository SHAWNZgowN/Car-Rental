"""Availability query helpers for booking operations."""

from django.utils import timezone


def find_available_instance(car, for_update=False, pickup_date=None, return_date=None):
    """
    Find an available instance for a given car type.

    By default this is a read-only lookup and does not acquire database locks.
    If ``for_update=True`` the query will use select_for_update(skip_locked=True)
    and therefore must be executed inside a transaction.atomic() block.
    """
    from apps.bookings.models import Booking
    from apps.rentals.models import CarInstance

    qs = CarInstance.objects.filter(
        car=car,
        status=CarInstance.Status.AVAILABLE,
    ).order_by("mileage")

    if pickup_date and return_date:
        from datetime import timedelta
        from django.conf import settings

        buffer_days = getattr(settings, "ADVANCE_BOOKING_MAINTENANCE_BUFFER_DAYS", 2)
        effective_return_date = return_date + timedelta(days=buffer_days)

        shadow_locked_ids = Booking.objects.filter(
            blocks_car_instance__car=car,
            status=Booking.Status.PENDING_CONFIRMATION,
            pickup_date__lt=effective_return_date,
            return_date__gt=pickup_date,
        ).values_list("blocks_car_instance_id", flat=True)

        qs = qs.exclude(pk__in=shadow_locked_ids)

    if for_update:
        qs = qs.select_for_update(skip_locked=True)

    return qs.first()


def check_driver_availability(car, pickup_date, return_date, exclude_booking_pk=None):
    """Return the number of available driver slots for the given dates."""
    from apps.bookings.models import Booking

    overlapping_driver_bookings = Booking.objects.filter(
        car=car,
        with_driver=True,
        status__in=[
            Booking.Status.PENDING,
            Booking.Status.APPROVED,
            Booking.Status.PAID,
        ],
        pickup_date__lt=return_date,
        return_date__gt=pickup_date,
    )

    if exclude_booking_pk:
        overlapping_driver_bookings = overlapping_driver_bookings.exclude(
            pk=exclude_booking_pk
        )

    current_driver_bookings = overlapping_driver_bookings.count()
    max_drivers = car.max_driver_bookings
    return max(0, max_drivers - current_driver_bookings)
