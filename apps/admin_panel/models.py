from django.contrib.auth.models import User
from django.db import models
from django.utils import timezone


class Notification(models.Model):
    class NotificationType(models.TextChoices):
        BOOKING_CREATED = "booking_created", "Booking Created"
        BOOKING_APPROVED = "booking_approved", "Booking Approved"
        BOOKING_DECLINED = "booking_declined", "Booking Declined"
        BOOKING_PAID = "booking_paid", "Booking Paid"
        PICKUP_TODAY = "pickup_today", "Pickup Today"
        RETURN_TODAY = "return_today", "Return Today"
        PENALTY_ADDED = "penalty_added", "Penalty Added"
        BOOKING_COMPLETED = "booking_completed", "Booking Completed"
        PAYMENT_FAILED = "payment_failed", "Payment Failed"
        BOOKING_UPDATE = "booking_update", "Booking Update"

    class Audience(models.TextChoices):
        STAFF = "staff", "Staff"
        CUSTOMER = "customer", "Customer"
        ALL = "all", "All Users"

    # Core fields
    user = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name="notifications"
    )
    audience = models.CharField(
        max_length=20,
        choices=Audience.choices,
        default=Audience.STAFF,
        db_index=True,
        help_text="Target audience for this notification",
    )
    notification_type = models.CharField(
        max_length=50,
        choices=NotificationType.choices,
        default=NotificationType.BOOKING_CREATED,
    )
    title = models.CharField(max_length=255, default="", blank=True)
    message = models.CharField(max_length=500)
    link = models.CharField(max_length=255, blank=True, null=True)

    # Visual metadata for frontend
    icon = models.CharField(
        max_length=50, default="fa-bell", help_text="FontAwesome icon class"
    )
    color = models.CharField(
        max_length=20, default="blue", help_text="Tailwind color name"
    )
    priority = models.IntegerField(
        default=0,
        choices=[(0, "Normal"), (1, "High"), (2, "Urgent")],
        help_text="0=normal, 1=high, 2=urgent",
    )

    # Related data
    related_booking_id = models.IntegerField(
        null=True,
        blank=True,
        db_index=True,
        help_text="Related booking ID for deep linking",
    )
    metadata = models.JSONField(
        default=dict, blank=True, help_text="Extra contextual data (JSON)"
    )

    # Status tracking
    is_read = models.BooleanField(default=False)
    read_at = models.DateTimeField(null=True, blank=True)

    # SSE delivery tracking
    sent_via_sse = models.BooleanField(
        default=False, help_text="Sent via Server-Sent Events"
    )
    delivered_at = models.DateTimeField(null=True, blank=True)

    # Timestamps
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-created_at",)
        indexes = [
            models.Index(fields=["user", "is_read"]),
            models.Index(fields=["created_at"]),
            models.Index(fields=["notification_type"]),
            models.Index(fields=["audience", "is_read"]),
            models.Index(fields=["user", "audience", "is_read"]),
        ]

    def __str__(self):
        return f"{self.title} - {self.user.username}"

    def mark_as_read(self):
        """Mark notification as read and set read timestamp"""
        if not self.is_read:
            self.is_read = True
            self.read_at = timezone.now()
            self.save(update_fields=["is_read", "read_at"])
