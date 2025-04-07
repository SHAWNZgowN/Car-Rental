from django.db import models
from django.core.validators import MinValueValidator, MaxValueValidator


class Car(models.Model):
    """
    Represents a car with attributes such as brand, model, fuel type, transmission,
    category, mileage, seats, price, and timestamps for creation and updates.
    """

    class Category(models.TextChoices):
        SEDAN = "sedan", "Sedan"
        SUV = "suv", "SUV"
        TRUCK = "truck", "Truck"
        CONVERTIBLE = "convertible", "Convertible"
        VAN = "van", "Van"

    class Transmission(models.TextChoices):
        MANUAL = "manual", "Manual"
        AUTOMATIC = "automatic", "Automatic"

    class Brand(models.TextChoices):
        TOYOTA = "toyota", "Toyota"
        FORD = "ford", "Ford"
        HONDA = "honda", "Honda"
        NISSAN = "nissan", "Nissan"
        MITSUBISHI = "mitsubishi", "Mitsubishi"
        MG = "mg", "MG"
        KIA = "kia", "Kia"
        ISUZU = "isuzu", "Isuzu"
        SUZUKI = "suzuki", "Suzuki"
        HYUNDAI = "hyundai", "Hyundai"

    class FuelType(models.TextChoices):
        GASOLINE = "gasoline", "Gasoline"
        DIESEL = "diesel", "Diesel"

    class Status(models.TextChoices):
        AVAILABLE = "available", "Available"
        BOOKED = "booked", "Booked"
        MAINTENANCE = "maintenance", "Maintenance"

    # Fields
    name = models.CharField(max_length=100, unique=True)
    brand = models.CharField(max_length=50, choices=Brand.choices)
    image = models.ImageField(upload_to="cars/")
    fuel_type = models.CharField(max_length=50, choices=FuelType.choices)
    transmission = models.CharField(max_length=10, choices=Transmission.choices)
    category = models.CharField(max_length=20, choices=Category.choices)
    mileage = models.PositiveIntegerField(validators=[MinValueValidator(0), MaxValueValidator(1_000_000)])
    seats = models.PositiveIntegerField(validators=[MinValueValidator(1), MaxValueValidator(10)])
    price = models.DecimalField(max_digits=7, decimal_places=2)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.AVAILABLE)  
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        """Returns the car's brand and model as a string."""
        return f"{self.brand} {self.name} ({self.status})"
