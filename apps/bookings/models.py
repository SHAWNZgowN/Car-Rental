from django.db import models
from django.contrib.auth.models import User
from apps.rentals.models import Car, CarInstance, Driver
from django.utils import timezone
from decimal import Decimal, ROUND_HALF_UP
from uuid import uuid4

class Booking(models.Model):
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
        related_name='bookings',
        help_text='Specific vehicle assigned to this booking'
    )
    pickup_date = models.DateField()
    return_date = models.DateField()
    pickup_time = models.TimeField(null=True, blank=True)
    pickup_location = models.ForeignKey('PickupLocation', on_delete=models.SET_NULL, null=True)
    payment_method = models.CharField(max_length=50, choices=PaymentMethod.choices)
    with_driver = models.BooleanField(default=False)
    daily_rate = models.DecimalField(max_digits=10, decimal_places=2)
    number_of_days = models.PositiveIntegerField()
    total_price = models.DecimalField(max_digits=10, decimal_places=2, editable=False)
    convenience_fee = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)
    driver_fee = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)
    grand_total = models.DecimalField(max_digits=10, decimal_places=2, editable=False)
    penalty_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)
    status = models.CharField(max_length=25, choices=Status.choices, default=Status.PENDING)
    penalty_status = models.CharField(max_length=10, choices=[('none', 'None'), ('unpaid', 'Unpaid'), ('paid', 'Paid')], default='none')
    is_active = models.BooleanField(default=True)  
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    decline_reason = models.TextField(
        blank=True,
        null=True,
        help_text="Legacy field: comma-separated summary of decline reasons for backward compatibility"
    )
    
    decline_reasons = models.JSONField(
        default=list,
        blank=True,
        null=True,
        help_text="List of decline reasons (standard and custom)"
    )
    
    declined_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='declined_bookings',
        help_text="Staff member who declined the booking"
    )
    
    declined_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="Timestamp when booking was declined"
    )
    
    # Driver assignment (from global driver pool)
    driver = models.ForeignKey(
        Driver,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='bookings',
        help_text="Assigned driver from the global driver pool"
    )

    # --- Walk-In Guest Fields ---
    guest_name = models.CharField(
        max_length=255,
        blank=True,
        null=True,
        help_text="Guest name for walk-in bookings (when user is null)"
    )
    guest_contact = models.CharField(
        max_length=50,
        blank=True,
        null=True,
        help_text="Guest phone number for walk-in bookings"
    )
    guest_license_number = models.CharField(
        max_length=100,
        blank=True,
        null=True,
        help_text="Guest driver's license number for walk-in bookings"
    )
    guest_facebook = models.CharField(
        max_length=100,
        blank=True,
        null=True,
        help_text="Guest Facebook username for contact"
    )
    processed_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='processed_bookings',
        help_text="Staff member who processed this walk-in booking"
    )

    # --- Advance Booking Fields ---
    is_advance_booking = models.BooleanField(
        default=False,
        help_text="True if this booking was made while the target vehicle was in use"
    )
    blocks_car_instance = models.ForeignKey(
        CarInstance,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='blocked_by_bookings',
        help_text="Specific instance 'shadow locked' for this advance booking (instance status unchanged)"
    )
    grace_period_expires = models.DateTimeField(
        null=True,
        blank=True,
        help_text="Deadline for active renter confirmation or auto-transition"
    )
    notification_sent_to_active_renter = models.BooleanField(
        default=False,
        help_text="True if the active renter has been notified of this advance request"
    )
    conflicting_with_active_booking = models.ForeignKey(
        'self',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='advance_requests',
        help_text="The active rental that this advance booking is waiting on"
    )

    def save(self, *args, **kwargs):
        """
        Automatically calculates total_price, convenience_fee, and grand_total
        using Decimal for precision before saving.
        
        If update_fields is provided and contains only non-critical fields
        (fields that don't affect pricing or availability), skip the heavy
        validation and fee recalculation logic. This allows status-only
        updates (e.g., marking as PAID) without re-checking driver availability.
        
        Special flag: skip_driver_validation=True can be passed to skip driver
        availability checks (used for extensions where driver is already assigned).
        """
        # Extract custom flag before passing to parent save
        skip_driver_validation = kwargs.pop('skip_driver_validation', False)
        
        # Check if this is a partial update that doesn't affect pricing/availability
        update_fields = kwargs.get('update_fields')
        if update_fields:
            # Fields that require recalculation/validation when changed
            _critical_fields = {
                'pickup_date', 'return_date', 'with_driver',
                'car', 'daily_rate', 'number_of_days', 'payment_method'
            }
            # If none of the critical fields are being updated, skip recalculation
            if not set(update_fields).intersection(_critical_fields):
                return super().save(*args, **kwargs)
            
            # For extension updates (return_date, number_of_days changes with skip flag),
            # skip driver validation but allow the save to proceed
            if skip_driver_validation:
                return super().save(*args, **kwargs)
        
        if not isinstance(self.daily_rate, Decimal):
             self.daily_rate = Decimal(str(self.daily_rate))

        if self.number_of_days <= 0:
            raise ValueError("Number of days must be at least 1.")

        # Calculate base total_price
        self.total_price = (self.daily_rate * Decimal(self.number_of_days)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)

        # Calculate driver fee and validate driver availability
        driver_fee = Decimal('0.00')
        if self.with_driver:
            if not self.car.driver_available:
                raise ValueError("Driver service is not available for this car.")
            
            # Check driver availability using global driver pool
            # Note: Specific driver assignment happens after approval
            # At booking creation, we only check if the pool has capacity
            available_driver_count = Driver.get_available_driver_count(
                self.pickup_date,
                self.return_date,
                exclude_booking_pk=self.pk
            )
            
            if available_driver_count <= 0:
                raise ValueError("No driver available for the selected dates.")
            
            # --- New Driver Fee Calculation Logic ---
            weekday_days = 0
            weekend_days = 0
            if self.pickup_date and self.return_date and self.return_date >= self.pickup_date:
                for i in range(self.number_of_days):
                    current_date = self.pickup_date + timezone.timedelta(days=i)
                    if current_date.weekday() >= 5:  # Saturday or Sunday
                        weekend_days += 1
                    else:
                        weekday_days += 1
            
            driver_weekday_rate = self.car.driver_price_per_day if self.car.driver_price_per_day else Decimal('1500.00')
            driver_weekend_rate = self.car.driver_weekend_rate if self.car.driver_weekend_rate else Decimal('2000.00')
            
            driver_fee = (Decimal(weekday_days) * driver_weekday_rate) + (Decimal(weekend_days) * driver_weekend_rate)
            self.driver_fee = driver_fee.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        else:
            self.driver_fee = Decimal('0.00')

        # Calculate convenience_fee
        if self.payment_method == self.PaymentMethod.ONLINE_PAYMENT:
            convenience_percentage = Decimal('0.026')
            base_for_fee = self.total_price + self.driver_fee # Fee applies to total cost
            self.convenience_fee = (base_for_fee * convenience_percentage).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        else:
            self.convenience_fee = Decimal('0.00')

        # Calculate final grand_total
        self.grand_total = (self.total_price + self.driver_fee + self.convenience_fee).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)

        super().save(*args, **kwargs) # Call the original save method

    def get_action_date(self):
        """
        Returns the most relevant timestamp for the booking's current status.
        
        Logic:
        - PAID: Return payment.created_at (when payment was made)
        - COMPLETED: Return updated_at (when marked completed)
        - PENALTY: Return latest penalty created_at, else updated_at
        - DECLINED: Return declined_at if available, else updated_at
        - CANCELED: Return updated_at (when canceled)
        - PENDING/APPROVED: Return created_at (when booking was made)
        
        Returns:
            datetime: The most relevant action timestamp for the booking
        """
        if self.status == self.Status.PAID:
            # Return payment timestamp if available
            if hasattr(self, 'payment') and self.payment:
                return self.payment.created_at
            return self.updated_at
        
        elif self.status == self.Status.COMPLETED:
            # Use updated_at as proxy for completion time
            return self.updated_at
        
        elif self.status == self.Status.PENALTY:
            # Return latest penalty timestamp if available
            latest_penalty = self.penalties.order_by('-created_at').first()
            if latest_penalty:
                return latest_penalty.created_at
            return self.updated_at
        
        elif self.status == self.Status.DECLINED:
            # Return declined_at if available
            if self.declined_at:
                return self.declined_at
            return self.updated_at
        
        elif self.status == self.Status.CANCELED:
            # Return updated_at (when it was canceled)
            return self.updated_at
        
        else:
            # PENDING, APPROVED, or any other status: return created_at
            return self.created_at

    def can_extend(self):
        """
        Check if this booking can be extended.
        
        Extension Rules:
        1. Booking must have status='paid' AND car_instance__status='in_use'
        2. User must NOT have any future bookings (pickup_date > current_booking.return_date)
        3. NEW: No advance booking must be 'shadow locking' this car instance
        
        Returns:
            bool: True if booking can be extended, False otherwise
        """
        from datetime import timedelta
        
        # Check if this booking is currently active (PAID and IN_USE)
        if self.status != self.Status.PAID or not self.car_instance or self.car_instance.status != 'in_use':
            return False
        
        # Check if user has any future bookings after this booking's return date
        future_bookings = Booking.objects.filter(
            user=self.user,
            pickup_date__gt=self.return_date,
            status__in=[self.Status.PENDING, self.Status.APPROVED, self.Status.PAID]
        ).exists()
        
        if future_bookings:
            return False
        
        # NEW: Check for advance bookings "shadow locking" this specific car instance
        # Look for any booking that has locked this instance for pickup within 30 days
        advance_booking_blocking = Booking.objects.filter(
            blocks_car_instance=self.car_instance,
            pickup_date__lte=self.return_date + timedelta(days=30),
            status__in=[
                self.Status.PENDING_CONFIRMATION,
                self.Status.PENDING,
                self.Status.APPROVED
            ]
        ).exclude(pk=self.pk).exists()
        
        if advance_booking_blocking:
            return False
        
        return True

    def get_extension_info(self):
        """
        Get detailed extension limit information for this booking.
        
        Returns a dict with:
        - can_extend: bool - Whether extension is possible at all
        - is_blocked: bool - True if extension is blocked immediately (no available days)
        - is_limited: bool - True if extension is limited by a future booking
        - max_date: date or None - The latest date the user can extend to
        - reason: str or None - Human-readable reason for limitation
        - next_booking_start: date or None - When the next booking starts
        
        This method mirrors the logic in get_extension_limit API endpoint
        but is available as a model method for template use.
        """
        from datetime import timedelta
        from django.conf import settings
        
        # Default response for non-extendable bookings
        default_response = {
            'can_extend': False,
            'is_blocked': False,
            'is_limited': False,
            'max_date': None,
            'max_date_formatted': None,
            'reason': None,
            'next_booking_start': None,
        }
        
        # Basic eligibility: must be PAID with active car instance
        if self.status != self.Status.PAID:
            default_response['reason'] = 'Booking must be in PAID status to extend.'
            return default_response
        
        if not self.car_instance:
            default_response['reason'] = 'No vehicle assigned to this booking.'
            return default_response
        
        if self.car_instance.status != 'in_use':
            default_response['reason'] = 'Vehicle is not currently in use.'
            return default_response
        
        # Check for user's future bookings
        future_user_bookings = Booking.objects.filter(
            user=self.user,
            pickup_date__gt=self.return_date,
            status__in=[self.Status.PENDING, self.Status.APPROVED, self.Status.PAID]
        ).exists()
        
        if future_user_bookings:
            default_response['reason'] = 'You have another booking scheduled after this one.'
            return default_response
        
        # Get buffer settings
        turnaround_hours = getattr(settings, 'ADVANCE_BOOKING_TURNAROUND_HOURS', 24)
        buffer_days = turnaround_hours // 24
        
        # Find blocking bookings (advance bookings shadow locking this instance)
        blocking_bookings = Booking.objects.filter(
            blocks_car_instance=self.car_instance,
            pickup_date__gt=self.return_date,
            status__in=[
                self.Status.PENDING_CONFIRMATION,
                self.Status.PENDING,
                self.Status.APPROVED
            ]
        ).exclude(pk=self.pk).order_by('pickup_date')
        
        # Find regular future bookings on this instance
        regular_future_bookings = Booking.objects.filter(
            car_instance=self.car_instance,
            pickup_date__gt=self.return_date,
            status__in=[
                self.Status.PENDING,
                self.Status.APPROVED,
                self.Status.PAID
            ]
        ).exclude(pk=self.pk).order_by('pickup_date')
        
        # Find the earliest constraint
        earliest_blocking = None
        
        if blocking_bookings.exists():
            earliest_blocking = blocking_bookings.first().pickup_date
        
        if regular_future_bookings.exists():
            regular_first = regular_future_bookings.first().pickup_date
            if earliest_blocking is None or regular_first < earliest_blocking:
                earliest_blocking = regular_first
        
        # Calculate max_date
        if earliest_blocking:
            # max_date = pickup_date - buffer - 1 (last day user can have the car)
            max_date = earliest_blocking - timedelta(days=buffer_days + 1)
            
            # Check if max_date is before or on current return date (blocked immediately)
            if max_date <= self.return_date:
                return {
                    'can_extend': False,
                    'is_blocked': True,
                    'is_limited': False,
                    'max_date': None,
                    'max_date_formatted': None,
                    'reason': 'This vehicle is reserved for another customer immediately after your return.',
                    'next_booking_start': earliest_blocking,
                }
            
            return {
                'can_extend': True,
                'is_blocked': False,
                'is_limited': True,
                'max_date': max_date,
                'max_date_formatted': max_date.strftime('%b %d, %Y'),
                'reason': f'Vehicle reserved starting {earliest_blocking.strftime("%b %d")}.',
                'next_booking_start': earliest_blocking,
            }
        
        # No blocking bookings - can extend freely (up to reasonable limit)
        default_max_days = getattr(settings, 'MAX_EXTENSION_DAYS', 30)
        max_date = self.return_date + timedelta(days=default_max_days)
        
        return {
            'can_extend': True,
            'is_blocked': False,
            'is_limited': False,
            'max_date': max_date,
            'max_date_formatted': max_date.strftime('%b %d, %Y'),
            'reason': None,
            'next_booking_start': None,
        }

    # --- Null-Safe Properties for Walk-In Support ---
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

    def __str__(self):
        customer = self.customer_display_name
        return f"Booking {self.id} - {customer} - {self.car.name}"

class Payment(models.Model):
    class PaymentStatus(models.TextChoices):
        PENDING = 'pending', 'Pending'
        PROCESSING = 'processing', 'Processing' # Added for clarity
        SUCCEEDED = 'succeeded', 'Succeeded'
        FAILED = 'failed', 'Failed'
        CANCELLED = 'cancelled', 'Cancelled'
        AWAITING_NEXT_ACTION = 'awaiting_next_action', 'Awaiting Action' # Added
        AWAITING_PAYMENT_METHOD = 'awaiting_payment_method', 'Awaiting Method' # Added

    booking = models.OneToOneField(Booking, on_delete=models.CASCADE, related_name='payment')
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    status = models.CharField(max_length=50, choices=PaymentStatus.choices, default=PaymentStatus.PENDING)
    payment_intent_id = models.CharField(max_length=100, unique=True)
    payment_method_id = models.CharField(max_length=100, blank=True, null=True)

    receipt_number = models.UUIDField(
    default=None,     
    null=True,         
    blank=True,        
    editable=False,     
    unique=True        
    )

    raw_response = models.JSONField(blank=True, null=True)
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Payment for Booking #{self.booking_id} - {self.status} - {self.payment_intent_id}"

class PickupLocation(models.Model):
    name = models.CharField(max_length=255, unique=True)
    google_maps_link = models.CharField(max_length=500, blank=True, null=True)
    latitude = models.FloatField(blank=True, null=True)
    longitude = models.FloatField(blank=True, null=True)
    is_rental_office = models.BooleanField(default=False, help_text="Designates this location as the rental office (return location)")

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['is_rental_office'],
                condition=models.Q(is_rental_office=True),
                name='unique_rental_office'
            )
        ]

    @classmethod
    def get_rental_office(cls):
        """Returns the default rental office location (return location)"""
        return cls.objects.filter(is_rental_office=True).first()

    def save(self, *args, **kwargs):
        if self.is_rental_office:
            # If this location is being set as rental office, unset any existing ones
            PickupLocation.objects.filter(is_rental_office=True).update(is_rental_office=False)
        super().save(*args, **kwargs)

        def __str__(self):

            return f"{self.name}{' (Rental Office)' if self.is_rental_office else ''}"

    

    

class Penalty(models.Model):

    booking = models.ForeignKey(Booking, on_delete=models.CASCADE, related_name='penalties')

    name = models.CharField(max_length=255)

    amount = models.DecimalField(max_digits=10, decimal_places=2)

    created_at = models.DateTimeField(auto_now_add=True)



    def __str__(self):

        return f"Penalty for Booking #{self.booking.id} - {self.name} ({self.amount})"


class BookingExtension(models.Model):
    """
    Records each time a customer extends their booking return date.
    Uses RESERVED status with TTL to prevent double-booking during payment.
    """
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        RESERVED = "reserved", "Reserved"    # TTL reservation while paying
        PAID = "paid", "Paid"
        FAILED = "failed", "Failed"
        CANCELLED = "cancelled", "Cancelled"

    booking = models.ForeignKey(
        'Booking', 
        on_delete=models.CASCADE, 
        related_name='extensions',
        help_text='The booking being extended'
    )
    
    # Date range
    previous_return_date = models.DateField(
        help_text="Original return date before this extension"
    )
    new_return_date = models.DateField(
        help_text="New extended return date"
    )
    number_of_days = models.PositiveIntegerField(
        default=0, 
        help_text="Additional days added by this extension"
    )
    
    # Financial breakdown (independent calculation per extension)
    subtotal = models.DecimalField(
        max_digits=10, 
        decimal_places=2, 
        default=0, 
        help_text="Car rental cost for extension period only"
    )
    driver_fee = models.DecimalField(
        max_digits=10, 
        decimal_places=2, 
        default=0, 
        help_text="Driver fee for extension period (if applicable)"
    )
    convenience_fee = models.DecimalField(
        max_digits=10, 
        decimal_places=2, 
        default=0, 
        help_text="2.6% convenience fee on extension subtotal + driver fee"
    )
    total = models.DecimalField(
        max_digits=10, 
        decimal_places=2, 
        default=0, 
        help_text="Total cost of this extension (subtotal + driver_fee + convenience_fee)"
    )
    
    # Payment metadata (independent from Payment model due to OneToOne constraint)
    payment_intent_id = models.CharField(
        max_length=255, 
        null=True, 
        blank=True, 
        db_index=True,
        help_text="PayMongo payment intent ID for this extension"
    )
    receipt_number = models.UUIDField(
        default=uuid4, 
        editable=False, 
        unique=True,
        help_text="Unique receipt number for this extension payment"
    )
    status = models.CharField(
        max_length=20, 
        choices=Status.choices, 
        default=Status.PENDING, 
        db_index=True,
        help_text="Current status of the extension"
    )
    
    # TTL reservation system (prevents double-booking during payment)
    reserved_until = models.DateTimeField(
        null=True, 
        blank=True, 
        help_text="UTC expiry time for RESERVED status (typically 15 minutes from creation)"
    )
    
    # Timestamps
    created_at = models.DateTimeField(
        auto_now_add=True, 
        db_index=True,
        help_text="When this extension was requested"
    )
    updated_at = models.DateTimeField(
        auto_now=True,
        help_text="Last update timestamp"
    )

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['booking', 'status']),
            models.Index(fields=['status', 'reserved_until']),
            models.Index(fields=['payment_intent_id']),
        ]
        verbose_name = 'Booking Extension'
        verbose_name_plural = 'Booking Extensions'

    def __str__(self):
        return f"Extension #{self.id} - Booking #{self.booking.id} ({self.get_status_display()})"

    def mark_paid(self, payment_intent_id=None):
        """
        Mark this extension as paid and clear reservation.
        Called after successful payment confirmation.
        """
        self.status = self.Status.PAID
        if payment_intent_id:
            self.payment_intent_id = payment_intent_id
        self.reserved_until = None  # Clear TTL after payment
        self.save(update_fields=['status', 'payment_intent_id', 'reserved_until', 'updated_at'])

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
        Booking,
        on_delete=models.CASCADE,
        related_name='advance_request',
        help_text="The advance booking this request is for"
    )
    active_renter_booking = models.ForeignKey(
        Booking,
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
