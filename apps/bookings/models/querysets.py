"""
QuerySets and Managers for the bookings app.
"""

from datetime import timedelta

from django.db import models

from config.utils.availability import turnaround_buffer_days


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

    def blocking_overlap(self, pickup_date, return_date):
        """
        Bookings that block a car/driver/instance for the range: live bookings
        overlapping it (including the turnaround buffer) plus any overdue
        penalty rental, which is still out regardless of dates.
        """
        S = self.model.Status
        buffer = timedelta(days=turnaround_buffer_days())
        return self.filter(
            models.Q(
                status__in=[S.PENDING_CONFIRMATION, S.PENDING, S.APPROVED, S.PAID],
                pickup_date__lt=return_date + buffer,
                return_date__gt=pickup_date - buffer,
            )
            | models.Q(status=S.PENALTY)
        )

    def find_available_instance(
        self,
        car,
        for_update=False,
        pickup_date=None,
        return_date=None,
        exclude_booking_pk=None,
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
            # Instances held by a shadow lock or an overlapping assigned booking
            busy = self.blocking_overlap(pickup_date, return_date)
            if exclude_booking_pk:
                busy = busy.exclude(pk=exclude_booking_pk)
            busy = busy.filter(
                models.Q(blocks_car_instance__car=car) | models.Q(car_instance__car=car)
            )
            qs = qs.exclude(
                pk__in=busy.exclude(blocks_car_instance=None).values(
                    "blocks_car_instance_id"
                )
            ).exclude(
                pk__in=busy.exclude(car_instance=None).values("car_instance_id")
            )

        if for_update:
            qs = qs.select_for_update(skip_locked=True)

        return qs.first()

    def check_driver_availability(
        self, car, pickup_date, return_date, exclude_booking_pk=None
    ):
        """Return the number of available driver slots for the given dates."""
        overlapping_driver_bookings = self.blocking_overlap(
            pickup_date, return_date
        ).filter(car=car, with_driver=True)

        if exclude_booking_pk:
            overlapping_driver_bookings = overlapping_driver_bookings.exclude(
                pk=exclude_booking_pk
            )

        current_driver_bookings = overlapping_driver_bookings.count()
        max_drivers = car.max_driver_bookings
        return max(0, max_drivers - current_driver_bookings)

    def for_admin(self):
        """Admin booking list queryset annotated with extension counts and active-rental flag."""
        from apps.bookings.models import BookingExtension

        active_rental_subquery = self.model.objects.filter(
            user_id=models.OuterRef("user_id"),
            status=self.model.Status.PAID,
            car_instance__status="in_use",
        )
        return self.select_related(
            "user",
            "car",
            "car_instance",
            "user__profile",
            "driver",
            "pickup_location",
        ).annotate(
            user_has_active_rental=models.Exists(active_rental_subquery),
            extension_count=models.Count(
                "extensions",
                filter=models.Q(extensions__status=BookingExtension.Status.PAID),
            ),
        )

    def for_admin_detail(self):
        """Admin detail view queryset optimized with related entities."""
        return self.select_related(
            "user",
            "car",
            "car_instance",
            "user__profile",
            "pickup_location",
            "payment",
        )

    def for_pickup_calendar(self, start_date, end_date):
        """Queryset for calendar pickups: PAID bookings booked for pickup."""
        from apps.rentals.models import CarInstance

        return self.select_related("user", "car", "car_instance").filter(
            status=self.model.Status.PAID,
            car_instance__isnull=False,
            car_instance__status=CarInstance.Status.BOOKED,
            pickup_date__gte=start_date,
            pickup_date__lte=end_date,
        )

    def for_return_calendar(self, start_date, end_date, today=None):
        """Queryset for calendar returns: PAID bookings in use."""
        from datetime import date

        from apps.rentals.models import CarInstance

        today = today or date.today()
        return (
            self.select_related("user", "car", "car_instance")
            .filter(
                status=self.model.Status.PAID,
                car_instance__isnull=False,
                car_instance__status=CarInstance.Status.IN_USE,
            )
            .filter(
                models.Q(return_date__gte=start_date, return_date__lte=end_date)
                | models.Q(return_date__lt=today)
            )
        )

    def waiting_for_advance(self, car_instance):
        """Find pending advance booking blocked by a car instance."""
        return (
            self.filter(
                blocks_car_instance=car_instance,
                status=self.model.Status.PENDING,
            )
            .order_by("pickup_date")
            .first()
        )

    def scheduled_pickups(self, date=None):
        """Pickups scheduled for the given date (defaults to today)."""
        from django.utils import timezone

        target_date = date or timezone.localdate()
        active_statuses = [self.model.Status.APPROVED, self.model.Status.PAID]
        return self.filter(pickup_date=target_date, status__in=active_statuses)

    def scheduled_returns(self, date=None):
        """Returns scheduled for the given date (defaults to today)."""
        from django.utils import timezone

        target_date = date or timezone.localdate()
        active_statuses = [self.model.Status.APPROVED, self.model.Status.PAID]
        return self.filter(return_date=target_date, status__in=active_statuses)

    def for_reports(self, filters=None):
        """Report bookings queryset with penalties aggregated and filters applied."""
        from apps.admin_panel.filters import apply_report_filters

        qs = (
            self.select_related("user", "user__profile", "car", "payment")
            .prefetch_related("penalties")
            .annotate(
                penalty_total=models.Sum("penalties__amount"),
                latest_penalty_created_at=models.Max("penalties__created_at"),
            )
            .order_by("-created_at")
        )
        if filters:
            return apply_report_filters(qs, filters)
        return qs


class BookingManager(models.Manager.from_queryset(BookingQuerySet)):
    """
    Manager for Booking model using BookingQuerySet.
    """

    pass
