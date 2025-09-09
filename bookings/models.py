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

    class PaymentMethod(models.TextChoices):
        PAY_ON_PICKUP = "pay on pick-up", "Pay On Pick-up"
        ONLINE_PAYMENT = "online payment", "Online Payment"

    id = models.AutoField(primary_key=True)
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    car = models.ForeignKey(Car, on_delete=models.CASCADE)
    pickup_date = models.DateField()
    return_date = models.DateField()
    pickup_time = models.TimeField()
    return_time = models.TimeField()
    pickup_location = models.CharField(max_length=255)
    payment_method = models.CharField(max_length=50, choices=PaymentMethod.choices)
    daily_rate = models.DecimalField(max_digits=10, decimal_places=2)
    number_of_days = models.PositiveIntegerField()
    total_price = models.DecimalField(max_digits=10, decimal_places=2, editable=False)
    convenience_fee = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)
    grand_total = models.DecimalField(max_digits=10, decimal_places=2, editable=False)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    is_active = models.BooleanField(default=True)  
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def save(self, *args, **kwargs):
        """
        Automatically calculates total_price, convenience_fee, and grand_total
        using Decimal for precision before saving.
        """
        if not isinstance(self.daily_rate, Decimal):
             # Ensure daily_rate is Decimal if somehow it isn't
             self.daily_rate = Decimal(str(self.daily_rate))

        if self.number_of_days <= 0:
            raise ValueError("Number of days must be at least 1.")

        # Calculate total_price using Decimal
        self.total_price = (self.daily_rate * Decimal(self.number_of_days)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)

        # Calculate and set convenience_fee using Decimal
        if self.payment_method == self.PaymentMethod.ONLINE_PAYMENT:
            convenience_percentage = Decimal('0.026') # 2.6% as Decimal
            # Use quantize for proper rounding to 2 decimal places
            self.convenience_fee = (self.total_price * convenience_percentage).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        else:
            self.convenience_fee = Decimal('0.00') # Ensure it's Decimal zero

        # Calculate grand_total using the Decimal values just calculated/set
        self.grand_total = (self.total_price + self.convenience_fee).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)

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