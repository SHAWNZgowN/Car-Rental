from django.db import models
from django.contrib.auth.models import User
from rentals.models import Car
from django.utils import timezone
from decimal import Decimal, ROUND_HALF_UP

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

    class PaymentMethod(models.TextChoices):
        ONLINE_PAYMENT = "online payment", "Online Payment"

    id = models.AutoField(primary_key=True)
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    car = models.ForeignKey(Car, on_delete=models.CASCADE)
    pickup_date = models.DateField()
    return_date = models.DateField()
    pickup_time = models.TimeField()
    return_time = models.TimeField()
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
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    penalty_status = models.CharField(max_length=10, choices=[('none', 'None'), ('unpaid', 'Unpaid'), ('paid', 'Paid')], default='none')
    is_active = models.BooleanField(default=True)  
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    decline_reason = models.TextField(
        blank=True,
        null=True,
        help_text="Reason for declining the booking"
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

    def save(self, *args, **kwargs):
        """
        Automatically calculates total_price, convenience_fee, and grand_total
        using Decimal for precision before saving.
        """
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
            
            # Check for overlapping bookings with driver
            overlapping_bookings = Booking.objects.filter(
                car=self.car,
                with_driver=True,
                pickup_date__lte=self.return_date,
                return_date__gte=self.pickup_date,
                status__in=[self.Status.PENDING, self.Status.APPROVED, self.Status.PAID]
            )
            
            # Exclude self in case of updates
            if self.pk:
                overlapping_bookings = overlapping_bookings.exclude(pk=self.pk)
            
            if overlapping_bookings.count() >= self.car.max_driver_bookings:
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

    def __str__(self):
        return f"Booking {self.id} - {self.user.username} - {self.car.name}"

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

    