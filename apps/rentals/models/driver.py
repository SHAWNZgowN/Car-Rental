from django.db import models


class Driver(models.Model):
    """
    Represents a driver in the global driver pool.
    Drivers can be assigned to bookings that request driver service.
    """

    class Status(models.TextChoices):
        AVAILABLE = "available", "Available"
        UNAVAILABLE = "unavailable", "Unavailable"
        LEAVE = "leave", "On Leave"

    first_name = models.CharField(max_length=100)
    last_name = models.CharField(max_length=100)
    phone_number = models.CharField(max_length=20)
    license_front = models.ImageField(
        upload_to="drivers/licenses/",
        help_text="Front image of driver's license",
    )
    license_back = models.ImageField(
        upload_to="drivers/licenses/",
        help_text="Back image of driver's license",
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.AVAILABLE,
        help_text="Manual availability status (for leave, sickness, etc.)",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        app_label = "rentals"
        ordering = ["last_name", "first_name"]
        verbose_name = "Driver"
        verbose_name_plural = "Drivers"

    def __str__(self):
        return f"{self.first_name} {self.last_name}"

    @property
    def full_name(self):
        return f"{self.first_name} {self.last_name}"

    def is_available_for_dates(self, pickup_date, return_date, exclude_booking_pk=None):
        """
        Check if this driver is available for the given date range.
        """
        if self.status != self.Status.AVAILABLE:
            return False

        from apps.bookings.models import Booking

        overlapping_bookings = Booking.objects.filter(
            driver=self,
            status__in=[
                Booking.Status.APPROVED,
                Booking.Status.PAID,
                Booking.Status.PENDING,
            ],
            pickup_date__lt=return_date,
            return_date__gt=pickup_date,
        )

        if exclude_booking_pk:
            overlapping_bookings = overlapping_bookings.exclude(pk=exclude_booking_pk)

        return not overlapping_bookings.exists()

    @classmethod
    def get_available_drivers(cls, pickup_date, return_date, exclude_booking_pk=None):
        """
        Get all drivers available for the given date range.
        """
        from apps.bookings.models import Booking

        available_drivers = cls.objects.filter(status=cls.Status.AVAILABLE)

        conflicting_bookings = Booking.objects.filter(
            driver__isnull=False,
            status__in=[
                Booking.Status.APPROVED,
                Booking.Status.PAID,
            ],
            pickup_date__lt=return_date,
            return_date__gt=pickup_date,
        )

        if exclude_booking_pk:
            conflicting_bookings = conflicting_bookings.exclude(pk=exclude_booking_pk)

        busy_driver_ids = conflicting_bookings.values_list("driver_id", flat=True)
        available_drivers = available_drivers.exclude(pk__in=busy_driver_ids)

        return available_drivers

    @classmethod
    def get_available_driver_count(
        cls, pickup_date, return_date, exclude_booking_pk=None
    ):
        """
        Get count of available drivers for the given date range, accounting for pending bookings.
        """
        from apps.bookings.models import Booking

        available_drivers = cls.get_available_drivers(
            pickup_date, return_date, exclude_booking_pk
        )
        available_count = available_drivers.count()

        pending_with_driver = Booking.objects.filter(
            with_driver=True,
            driver__isnull=True,
            status__in=[
                Booking.Status.PENDING,
                Booking.Status.APPROVED,
                Booking.Status.PAID,
            ],
            pickup_date__lt=return_date,
            return_date__gt=pickup_date,
        )

        if exclude_booking_pk:
            pending_with_driver = pending_with_driver.exclude(pk=exclude_booking_pk)

        pending_count = pending_with_driver.count()

        return max(0, available_count - pending_count)
