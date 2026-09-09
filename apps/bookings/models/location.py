from django.db import models


class PickupLocation(models.Model):
    name = models.CharField(max_length=255, unique=True)
    google_maps_link = models.CharField(max_length=500, blank=True, null=True)
    latitude = models.FloatField(blank=True, null=True)
    longitude = models.FloatField(blank=True, null=True)
    is_rental_office = models.BooleanField(
        default=False,
        help_text="Designates this location as the rental office (return location)",
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["is_rental_office"],
                condition=models.Q(is_rental_office=True),
                name="unique_rental_office",
            )
        ]

    @classmethod
    def get_rental_office(cls):
        """Returns the default rental office location (return location)"""
        return cls.objects.filter(is_rental_office=True).first()

    def save(self, *args, **kwargs):
        if self.is_rental_office:
            # If this location is being set as rental office, unset any existing ones
            PickupLocation.objects.filter(is_rental_office=True).update(
                is_rental_office=False
            )
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.name}{' (Rental Office)' if self.is_rental_office else ''}"
