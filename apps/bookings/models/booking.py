from decimal import ROUND_HALF_UP, Decimal

from django.contrib.auth.models import User
from django.db import models
from django.utils import timezone

from apps.rentals.models import Car, CarInstance, Driver

from .extensions_mixin import BookingExtensionMixin
from .querysets import BookingQuerySet


class Booking(BookingExtensionMixin, models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        APPROVED = "approved", "Approved"
        CANCELED = "canceled", "Canceled"
        DECLINED = "declined", "Declined"
        COMPLETED = "completed", "Completed"
        PAID = "paid", "Paid"
        UNPAID = "unpaid", "Unpaid"
        PENALTY = "penalty", "Penalty"
        PENDING_CONFIRMATION = "pending_confirmation", "Pending Confirmation"

    class PaymentMethod(models.TextChoices):
        ONLINE_PAYMENT = "online payment", "Online Payment"
        COUNTER_PAYMENT = "counter_payment", "Counter Payment"

    id = models.AutoField(primary_key=True)
    user = models.ForeignKey(User, on_delete=models.CASCADE, null=True, blank=True)
    car = models.ForeignKey(Car, on_delete=models.CASCADE)
    car_instance = models.ForeignKey(
        CarInstance,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="bookings",
        help_text="Specific vehicle assigned to this booking",
    )
    pickup_date = models.DateField()
    return_date = models.DateField()
    pickup_time = models.TimeField(null=True, blank=True)
    pickup_location = models.ForeignKey(
        "PickupLocation", on_delete=models.SET_NULL, null=True
    )
    payment_method = models.CharField(max_length=50, choices=PaymentMethod.choices)
    with_driver = models.BooleanField(default=False)
    daily_rate = models.DecimalField(max_digits=10, decimal_places=2)
    number_of_days = models.PositiveIntegerField()
    total_price = models.DecimalField(max_digits=10, decimal_places=2, editable=False)
    convenience_fee = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)
    driver_fee = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)
    grand_total = models.DecimalField(max_digits=10, decimal_places=2, editable=False)
    penalty_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)
    status = models.CharField(
        max_length=25, choices=Status.choices, default=Status.PENDING
    )
    penalty_status = models.CharField(
        max_length=20,
        choices=[("none", "None"), ("unpaid", "Unpaid"), ("paid", "Paid"), ("delinquent", "Delinquent")],
        default="none",
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    decline_reason = models.TextField(
        blank=True,
        null=True,
        help_text="Legacy field: comma-separated summary of decline reasons for backward compatibility",
    )
    decline_reasons = models.JSONField(
        default=list,
        blank=True,
        null=True,
        help_text="List of decline reasons (standard and custom)",
    )
    declined_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="declined_bookings",
        help_text="Staff member who declined the booking",
    )
    declined_at = models.DateTimeField(
        null=True, blank=True, help_text="Timestamp when booking was declined"
    )
    driver = models.ForeignKey(
        Driver,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="bookings",
        help_text="Assigned driver from the global driver pool",
    )

    # --- Walk-In Guest Fields ---
    guest_name = models.CharField(
        max_length=255, blank=True, null=True, help_text="Guest name for walk-in bookings (when user is null)"
    )
    guest_contact = models.CharField(
        max_length=50, blank=True, null=True, help_text="Guest phone number for walk-in bookings"
    )
    guest_license_number = models.CharField(
        max_length=100, blank=True, null=True, help_text="Guest driver's license number for walk-in bookings"
    )
    guest_facebook = models.CharField(
        max_length=100, blank=True, null=True, help_text="Guest Facebook username for contact"
    )
    processed_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="processed_bookings", help_text="Staff member who processed this walk-in booking",
    )

    # --- Advance Booking Fields ---
    is_advance_booking = models.BooleanField(
        default=False, help_text="True if this booking was made while the target vehicle was in use"
    )
    blocks_car_instance = models.ForeignKey(
        CarInstance, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="blocked_by_bookings",
        help_text="Specific instance 'shadow locked' for this advance booking (instance status unchanged)",
    )
    grace_period_expires = models.DateTimeField(
        null=True, blank=True, help_text="Deadline for active renter confirmation or auto-transition"
    )
    notification_sent_to_active_renter = models.BooleanField(
        default=False, help_text="True if the active renter has been notified of this advance request"
    )
    conflicting_with_active_booking = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.SET_NULL,
        related_name="advance_requests", help_text="The active rental that this advance booking is waiting on",
    )

    objects = BookingQuerySet.as_manager()

    class Meta:
        indexes = [
            models.Index(fields=["status", "created_at"], name="bookings_status_created_idx"),
            models.Index(fields=["status", "pickup_date", "return_date"], name="bookings_status_dates_idx"),
            models.Index(fields=["status", "return_date"], name="bookings_status_return_idx"),
            models.Index(fields=["status", "updated_at"], name="bookings_status_updated_idx"),
            models.Index(fields=["user", "status"], name="bookings_user_status_idx"),
            models.Index(fields=["status", "grace_period_expires"], name="bookings_status_grace_idx"),
        ]

    def _calculate_driver_fee(self):
        """Calculate driver service fee based on weekday and weekend rates."""
        if not self.car.driver_available:
            raise ValueError("Driver service is not available for this car.")

        available_driver_count = Driver.get_available_driver_count(
            self.pickup_date, self.return_date, exclude_booking_pk=self.pk
        )
        if available_driver_count <= 0:
            raise ValueError("No driver available for the selected dates.")

        weekday_days = 0
        weekend_days = 0
        if (
            self.pickup_date
            and self.return_date
            and self.return_date >= self.pickup_date
        ):
            for i in range(self.number_of_days):
                current_date = self.pickup_date + timezone.timedelta(days=i)
                if current_date.weekday() >= 5:
                    weekend_days += 1
                else:
                    weekday_days += 1

        driver_weekday_rate = (
            self.car.driver_price_per_day
            if self.car.driver_price_per_day
            else Decimal("1500.00")
        )
        driver_weekend_rate = (
            self.car.driver_weekend_rate
            if self.car.driver_weekend_rate
            else Decimal("2000.00")
        )
        driver_fee = (Decimal(weekday_days) * driver_weekday_rate) + (
            Decimal(weekend_days) * driver_weekend_rate
        )
        return driver_fee.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    def save(self, *args, **kwargs):
        skip_driver_validation = kwargs.pop("skip_driver_validation", False)
        update_fields = kwargs.get("update_fields")
        if update_fields:
            _critical_fields = {
                "pickup_date",
                "return_date",
                "with_driver",
                "car",
                "daily_rate",
                "number_of_days",
                "payment_method",
            }
            if not set(update_fields).intersection(_critical_fields):
                return super().save(*args, **kwargs)
            if skip_driver_validation:
                return super().save(*args, **kwargs)

        if not isinstance(self.daily_rate, Decimal):
            self.daily_rate = Decimal(str(self.daily_rate))

        if self.number_of_days <= 0:
            raise ValueError("Number of days must be at least 1.")

        self.total_price = (self.daily_rate * Decimal(self.number_of_days)).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )

        if self.with_driver:
            self.driver_fee = self._calculate_driver_fee()
        else:
            self.driver_fee = Decimal("0.00")

        if self.payment_method == self.PaymentMethod.ONLINE_PAYMENT:
            convenience_percentage = Decimal("0.026")
            base_for_fee = self.total_price + self.driver_fee
            self.convenience_fee = (base_for_fee * convenience_percentage).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
        else:
            self.convenience_fee = Decimal("0.00")

        self.grand_total = (
            self.total_price + self.driver_fee + self.convenience_fee
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        super().save(*args, **kwargs)

    def get_action_date(self):
        """Returns the most relevant timestamp for the booking's current status."""
        if self.status == self.Status.PAID:
            if hasattr(self, "payment") and self.payment:
                return self.payment.created_at
            return self.updated_at
        elif self.status == self.Status.COMPLETED:
            return self.updated_at
        elif self.status == self.Status.PENALTY:
            if "latest_penalty_created_at" in self.__dict__:
                return self.latest_penalty_created_at or self.updated_at
            latest_penalty = self.penalties.order_by("-created_at").first()
            return latest_penalty.created_at if latest_penalty else self.updated_at
        elif self.status == self.Status.DECLINED:
            return self.declined_at if self.declined_at else self.updated_at
        elif self.status == self.Status.CANCELED:
            return self.updated_at
        return self.created_at

    @property
    def customer_display_name(self):
        """Returns customer name regardless of booking type (user or walk-in)."""
        if self.user:
            full_name = self.user.get_full_name()
            return full_name if full_name else self.user.username
        return self.guest_name or "Walk-in Guest"

    @property
    def customer_contact(self):
        """Returns customer contact info (email for users, phone for walk-ins)."""
        if self.user:
            return self.user.email
        return self.guest_contact or "—"

    @property
    def is_walkin(self):
        """True if this is a walk-in booking without a user account."""
        return self.user is None

    @property
    def total_with_penalties(self) -> Decimal:
        """Exact Decimal sum of booking grand_total and penalty_amount."""
        return (
            (self.grand_total or Decimal("0.00"))
            + (self.penalty_amount or Decimal("0.00"))
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    def __str__(self):
        customer = self.customer_display_name
        return f"Booking {self.id} - {customer} - {self.car.name}"
