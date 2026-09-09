from uuid import uuid4

from django.db import models
from django.utils import timezone


class BookingExtension(models.Model):
    """
    Records each time a customer extends their booking return date.
    Uses RESERVED status with TTL to prevent double-booking during payment.
    """

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        RESERVED = "reserved", "Reserved"  # TTL reservation while paying
        PAID = "paid", "Paid"
        FAILED = "failed", "Failed"
        CANCELLED = "cancelled", "Cancelled"

    booking = models.ForeignKey(
        "Booking",
        on_delete=models.CASCADE,
        related_name="extensions",
        help_text="The booking being extended",
    )

    # Date range
    previous_return_date = models.DateField(
        help_text="Original return date before this extension"
    )
    new_return_date = models.DateField(help_text="New extended return date")
    number_of_days = models.PositiveIntegerField(
        default=0, help_text="Additional days added by this extension"
    )

    # Financial breakdown (independent calculation per extension)
    subtotal = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=0,
        help_text="Car rental cost for extension period only",
    )
    driver_fee = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=0,
        help_text="Driver fee for extension period (if applicable)",
    )
    convenience_fee = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=0,
        help_text="2.6% convenience fee on extension subtotal + driver fee",
    )
    total = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=0,
        help_text="Total cost of this extension (subtotal + driver_fee + convenience_fee)",
    )

    # Payment metadata (independent from Payment model due to OneToOne constraint)
    payment_intent_id = models.CharField(
        max_length=255,
        null=True,
        blank=True,
        db_index=True,
        help_text="PayMongo payment intent ID for this extension",
    )
    receipt_number = models.UUIDField(
        default=uuid4,
        editable=False,
        unique=True,
        help_text="Unique receipt number for this extension payment",
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
        help_text="Current status of the extension",
    )

    # TTL reservation system (prevents double-booking during payment)
    reserved_until = models.DateTimeField(
        null=True,
        blank=True,
        help_text="UTC expiry time for RESERVED status (typically 15 minutes from creation)",
    )

    # Timestamps
    created_at = models.DateTimeField(
        auto_now_add=True, db_index=True, help_text="When this extension was requested"
    )
    updated_at = models.DateTimeField(auto_now=True, help_text="Last update timestamp")

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["booking", "status"]),
            models.Index(fields=["status", "reserved_until"]),
            models.Index(fields=["payment_intent_id"]),
        ]
        verbose_name = "Booking Extension"
        verbose_name_plural = "Booking Extensions"

    def __str__(self):
        return f"Extension #{self.id} - Booking #{self.booking_id} ({self.get_status_display()})"

    def mark_paid(self, payment_intent_id=None):
        """
        Mark this extension as paid and clear reservation.
        Called after successful payment confirmation.
        """
        self.status = self.Status.PAID
        if payment_intent_id:
            self.payment_intent_id = payment_intent_id
        self.reserved_until = None  # Clear TTL after payment
        self.save(
            update_fields=[
                "status",
                "payment_intent_id",
                "reserved_until",
                "updated_at",
            ]
        )

    def is_reservation_expired(self):
        """
        Check if RESERVED status has expired based on reserved_until timestamp.
        Returns True if status is RESERVED and current time > reserved_until.
        """
        if self.status != self.Status.RESERVED or not self.reserved_until:
            return False
        return timezone.now() > self.reserved_until

    def get_extension_summary(self):
        """
        Returns a formatted summary string for display purposes.
        """
        return (
            f"{self.previous_return_date.strftime('%b %d')} → "
            f"{self.new_return_date.strftime('%b %d, %Y')} "
            f"({self.number_of_days} days) - ₱{self.total:,.2f}"
        )
