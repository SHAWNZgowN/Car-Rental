from datetime import timedelta

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from .car import Car


class CarInstanceQuerySet(models.QuerySet):
    """QuerySet for CarInstance model."""

    def available(self):
        return self.filter(status=self.model.Status.AVAILABLE)

    def booked(self):
        return self.filter(status=self.model.Status.BOOKED)

    def in_use(self):
        return self.filter(status=self.model.Status.IN_USE)

    def maintenance(self):
        return self.filter(status=self.model.Status.MAINTENANCE)

    def for_car(self, car):
        return self.filter(car=car).order_by("plate_number")


class CarInstance(models.Model):
    """
    Represents an individual physical vehicle instance of a Car type.
    Each instance has its own plate number, status, and mileage.
    """

    objects = CarInstanceQuerySet.as_manager()

    class Status(models.TextChoices):
        AVAILABLE = "available", "Available"
        BOOKED = "booked", "Booked"
        IN_USE = "in_use", "In Use"
        MAINTENANCE = "maintenance", "Maintenance"

    car = models.ForeignKey(
        Car,
        on_delete=models.CASCADE,
        related_name="instances",
        help_text="The car type this instance belongs to",
    )
    plate_number = models.CharField(
        max_length=20,
        unique=True,
        help_text="Unique vehicle plate number",
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.AVAILABLE,
    )
    mileage = models.PositiveIntegerField(
        validators=[MinValueValidator(0), MaxValueValidator(1_000_000)],
        help_text="Current mileage in kilometers",
    )
    notes = models.TextField(
        blank=True,
        help_text="Maintenance notes or other remarks",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        app_label = "rentals"
        ordering = ["plate_number"]
        verbose_name = "Car Instance"
        verbose_name_plural = "Car Instances"
        indexes = [
            models.Index(fields=["status"], name="rentals_carins_status_idx"),
            models.Index(fields=["car"], name="rentals_carins_car_idx"),
        ]

    def __str__(self):
        return f"{self.car.brand} {self.car.name} - {self.plate_number} ({self.get_status_display()})"

    def will_be_available_by(self, target_date):
        """
        Check if this car instance will be available by the target date.
        """
        from apps.bookings.models import Booking

        # If already available, immediately return True
        if self.status == self.Status.AVAILABLE:
            return (True, None)

        # If in maintenance WITHOUT a pending advance booking conflict, consider it blocked
        if self.status == self.Status.MAINTENANCE:
            return (False, None)

        # For IN_USE or BOOKED, find the active rental
        active_booking = Booking.objects.filter(
            car_instance=self,
            status__in=[Booking.Status.PAID, Booking.Status.APPROVED],
        ).first()

        if not active_booking:
            # Instance is locked but no active booking found (edge case)
            return (False, None)

        # Get turnaround buffer from settings (default 24 hours)
        turnaround_hours = getattr(settings, "ADVANCE_BOOKING_TURNAROUND_HOURS", 24)
        buffer_delta = timedelta(hours=turnaround_hours)

        # Calculate earliest available date
        earliest_available = active_booking.return_date + buffer_delta

        # Check if target date is after the buffer period
        if (
            target_date >= earliest_available.date()
            if hasattr(earliest_available, "date")
            else target_date >= earliest_available
        ):
            return (True, active_booking)

        return (False, active_booking)
