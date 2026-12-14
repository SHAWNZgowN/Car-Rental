from django.db import models
from django.utils import timezone


class Payment(models.Model):
    class PaymentStatus(models.TextChoices):
        PENDING = "pending", "Pending"
        PROCESSING = "processing", "Processing"
        SUCCEEDED = "succeeded", "Succeeded"
        FAILED = "failed", "Failed"
        CANCELLED = "cancelled", "Cancelled"
        AWAITING_NEXT_ACTION = "awaiting_next_action", "Awaiting Action"
        AWAITING_PAYMENT_METHOD = "awaiting_payment_method", "Awaiting Method"

    booking = models.OneToOneField(
        "Booking", on_delete=models.CASCADE, related_name="payment"
    )
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    status = models.CharField(
        max_length=50, choices=PaymentStatus.choices, default=PaymentStatus.PENDING
    )
    payment_intent_id = models.CharField(max_length=100, unique=True)
    payment_method_id = models.CharField(max_length=100, blank=True, null=True)

    receipt_number = models.UUIDField(
        default=None, null=True, blank=True, editable=False, unique=True
    )

    raw_response = models.JSONField(blank=True, null=True)
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [
            models.Index(fields=["status"], name="payment_status_idx"),
        ]

    def __str__(self):
        return f"Payment for Booking #{self.booking_id} - {self.status} - {self.payment_intent_id}"


class PayMongoWebhookEvent(models.Model):
    """Persisted webhook event IDs for replay deduplication."""

    event_id = models.CharField(max_length=100, unique=True)
    event_type = models.CharField(max_length=100, blank=True, default="")
    payment_intent_id = models.CharField(max_length=100, blank=True, default="")
    processed_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.event_id} ({self.event_type})"
