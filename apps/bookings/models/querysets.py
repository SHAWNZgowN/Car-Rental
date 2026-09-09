"""
QuerySets and Managers for the bookings app.
"""

from datetime import timedelta

from django.conf import settings
from django.db import models


class BookingQuerySet(models.QuerySet):
    """
    Custom QuerySet for Booking model with domain-specific queries and availability checks.
    """

    def active(self):
        """Return active bookings."""
        return self.filter(is_active=True)

    def pending(self):
        """Return bookings with pending status."""
        return self.filter(status=self.model.Status.PENDING)

    def approved(self):
        """Return bookings with approved status."""
        return self.filter(status=self.model.Status.APPROVED)

    def paid(self):
        """Return bookings with paid status."""
        return self.filter(status=self.model.Status.PAID)

    def completed(self):
        """Return bookings with completed status."""
        return self.filter(status=self.model.Status.COMPLETED)

    def canceled(self):
        """Return bookings with canceled status."""
        return self.filter(status=self.model.Status.CANCELED)

    def for_user(self, user):
        """Filter bookings by customer."""
        return self.filter(user=user)

    def overlapping(self, pickup_date, return_date):
        """
        Filter bookings that overlap with the specified date range.
        """
        return self.filter(
            pickup_date__lt=return_date,
            return_date__gt=pickup_date,
        )

    def find_available_instance(
        self, car, for_update=False, pickup_date=None, return_date=None
    ):
        """
        Find an available instance for a given car type.

        By default this is a read-only lookup and does not acquire database locks.
        If ``for_update=True`` the query will use select_for_update(skip_locked=True)
        and therefore must be executed inside a transaction.atomic() block.
        """
        from apps.rentals.models import CarInstance

        qs = CarInstance.objects.filter(
            car=car,
            status=CarInstance.Status.AVAILABLE,
        ).order_by("mileage")

        if pickup_date and return_date:
            buffer_days = getattr(
                settings, "ADVANCE_BOOKING_MAINTENANCE_BUFFER_DAYS", 2
            )
            effective_return_date = return_date + timedelta(days=buffer_days)

            shadow_locked_ids = self.filter(
                blocks_car_instance__car=car,
                status=self.model.Status.PENDING_CONFIRMATION,
                pickup_date__lt=effective_return_date,
                return_date__gt=pickup_date,
            ).values_list("blocks_car_instance_id", flat=True)

            qs = qs.exclude(pk__in=shadow_locked_ids)

        if for_update:
            qs = qs.select_for_update(skip_locked=True)

        return qs.first()

    def check_driver_availability(
        self, car, pickup_date, return_date, exclude_booking_pk=None
    ):
        """Return the number of available driver slots for the given dates."""
        overlapping_driver_bookings = self.filter(
            car=car,
            with_driver=True,
            status__in=[
                self.model.Status.PENDING,
                self.model.Status.APPROVED,
                self.model.Status.PAID,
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


class BookingManager(models.Manager.from_queryset(BookingQuerySet)):
    """
    Manager for Booking model using BookingQuerySet.
    """

    pass
