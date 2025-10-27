from django.db import models
from django.core.validators import MinValueValidator, MaxValueValidator


class Car(models.Model):
    """
    Represents a car with attributes such as brand, model, fuel type, transmission,
    category, mileage, seats, price, quantity, plate number, and status.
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
        IN_USE = "in_use", "In Use"              # ✅ New status
        MAINTENANCE = "maintenance", "Maintenance"

    # Fields
    name = models.CharField(max_length=100)
    brand = models.CharField(max_length=50, choices=Brand.choices)
    image = models.ImageField(upload_to="cars/")
    fuel_type = models.CharField(max_length=50, choices=FuelType.choices)
    transmission = models.CharField(max_length=10, choices=Transmission.choices)
    category = models.CharField(max_length=20, choices=Category.choices)
    
    # Driver Service Fields
    driver_available = models.BooleanField(
        default=True, 
        help_text="Whether this car is available with driver service",
        verbose_name="Driver Service Available"
    )
    driver_price_per_day = models.DecimalField(
        max_digits=10, 
        decimal_places=2, 
        default=1500.00,
        validators=[MinValueValidator(0)],
        help_text="Daily rate for driver service (in ₱)",
        verbose_name="Driver Rate (per day)"
    )
    max_driver_bookings = models.PositiveIntegerField(
        default=1,
        validators=[MinValueValidator(1)],
        help_text="Maximum number of concurrent driver bookings allowed",
        verbose_name="Max Driver Bookings"
    )
    driver_weekend_rate = models.DecimalField(
        max_digits=10, 
        decimal_places=2, 
        default=2000.00,
        validators=[MinValueValidator(0)],
        help_text="Weekend rate for driver service (in ₱)",
        verbose_name="Driver Weekend Rate"
    )
    driver_notes = models.TextField(
        blank=True,
        help_text="Additional notes about driver service for this vehicle",
        verbose_name="Driver Service Notes"
    )
    
    # Vehicle Details
    mileage = models.PositiveIntegerField(
        validators=[MinValueValidator(0), MaxValueValidator(1_000_000)]
    )
    seats = models.PositiveIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(10)]
    )
    price = models.DecimalField(max_digits=7, decimal_places=2)
    quantity = models.PositiveIntegerField(  
        default=1, validators=[MinValueValidator(1), MaxValueValidator(1000)]
    )
    plate_number = models.CharField( 
        max_length=20, unique=True, null=True, blank=True,
        help_text="Unique vehicle plate number"
    )
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.AVAILABLE
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        """Returns the car's brand, name, plate number, and status as a string."""
        return f"{self.brand} {self.name} - {self.plate_number} ({self.status})"
