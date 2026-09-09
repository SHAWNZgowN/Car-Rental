from django.db import models


class Penalty(models.Model):
    booking = models.ForeignKey(
        "Booking", on_delete=models.CASCADE, related_name="penalties"
    )
    name = models.CharField(max_length=255)
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Penalty for Booking #{self.booking_id} - {self.name} ({self.amount})"
