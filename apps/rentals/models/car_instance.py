from datetime import timedelta

from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from config.utils.availability import turnaround_buffer_days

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

        buffer = timedelta(days=turnaround_buffer_days())

        # An overdue penalty rental has not come back yet
        penalty = (
            Booking.objects.filter(
                car_instance=self, status=Booking.Status.PENALTY
            )
            .order_by("-return_date", "-pk")
            .first()
        )
        if penalty:
            return (False, penalty)

        if self.status == self.Status.MAINTENANCE:
            return (False, None)

        if self.status == self.Status.AVAILABLE:
            # Free now, but an assigned or shadow-locked future booking may still occupy target_date
            conflicting = (
                Booking.objects.filter(
                    models.Q(car_instance=self) | models.Q(blocks_car_instance=self),
                    status__in=[
                        Booking.Status.PENDING,
                        Booking.Status.PENDING_CONFIRMATION,
                        Booking.Status.APPROVED,
                        Booking.Status.PAID,
                    ],
                    pickup_date__lte=target_date,
                    return_date__gt=target_date - buffer,
                )
                .order_by("-return_date", "-pk")
                .first()
            )
            if conflicting:
                return (False, conflicting)
            return (True, None)

        # For IN_USE or BOOKED, find the active/pending rental deterministically
        active_booking = (
            Booking.objects.filter(
                car_instance=self,
                status__in=[
                    Booking.Status.PAID,
                    Booking.Status.APPROVED,
                    Booking.Status.PENDING,
                ],
            )
            .order_by("-return_date", "-pk")
            .first()
        )

        if not active_booking:
            # Instance is locked but no active booking found (edge case)
            return (False, None)

        earliest_available = active_booking.return_date + buffer
        return (target_date >= earliest_available, active_booking)
