from django.db import models


class AdvanceBookingRequest(models.Model):
    """
    Audit trail model for the Advance Booking negotiation process.
    
    Tracks communication between the system and the active renter
    when an advance booking request is made for their vehicle.
    """
    
    class Status(models.TextChoices):
        PENDING = 'pending', 'Pending'
        NOTIFIED = 'notified', 'Renter Notified'
        CONFIRMED = 'confirmed', 'Renter Confirmed Return'
        AUTO_CONFIRMED = 'auto_confirmed', 'Auto-Confirmed (Grace Expired)'
        CANCELED = 'canceled', 'Canceled'
    
    booking = models.OneToOneField(
        'Booking',
        on_delete=models.CASCADE,
        related_name='advance_request',
        help_text="The advance booking this request is for"
    )
    active_renter_booking = models.ForeignKey(
        'Booking',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='received_advance_requests',
        help_text="The active rental whose return this advance booking is waiting on"
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True
    )
    
    # Notification tracking
    notification_sent_at = models.DateTimeField(null=True, blank=True)
    renter_response_at = models.DateTimeField(null=True, blank=True)
    
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        ordering = ['-created_at']
        verbose_name = 'Advance Booking Request'
        verbose_name_plural = 'Advance Booking Requests'
    
    def __str__(self):
        return f"AdvanceRequest #{self.id} for Booking #{self.booking_id} ({self.get_status_display()})"
