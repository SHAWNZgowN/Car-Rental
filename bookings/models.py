from django.db import models
from django.contrib.auth.models import User
from rentals.models import Car

class Booking(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        APPROVED = "approved", "Approved"
        CANCELED = "canceled", "Canceled"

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
        """Automatically calculates total_price and grand_total before saving."""
        if self.number_of_days <= 0:
            raise ValueError("Number of days must be at least 1.")

        self.total_price = self.daily_rate * self.number_of_days
        self.grand_total = (
            self.total_price + self.convenience_fee
            if self.payment_method == self.PaymentMethod.ONLINE_PAYMENT
            else self.total_price
        )

        super().save(*args, **kwargs)

    def __str__(self):
        return f"Booking {self.id} - {self.user.username} - {self.car.name}"
