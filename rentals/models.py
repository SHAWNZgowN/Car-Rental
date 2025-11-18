from django.db import models
from django.core.validators import MinValueValidator, MaxValueValidator


class CarQuerySet(models.QuerySet):
    """
    Custom QuerySet for Car model with performance optimizations.
    """
    
    def with_availability(self):
        """
        Annotate queryset with availability counts.
        More efficient than calling properties in loops.
        """
        return self.annotate(
            total_instances=models.Count('instances', distinct=True),
            available_instances=models.Count(
                'instances',
                filter=models.Q(instances__status='available'),
                distinct=True
            )
        )
    
    def with_available_instances_only(self):
        """
        Filter to only cars that have at least one available instance.
        Optimized for public listing pages.
        """
        return self.filter(
            instances__status='available'
        ).distinct()


class CarManager(models.Manager):
    """
    Custom manager for Car model.
    """
    
    def get_queryset(self):
        return CarQuerySet(self.model, using=self._db)
    
    def with_availability(self):
        """Shortcut to get cars with availability annotation."""
        return self.get_queryset().with_availability()
    
    def with_available_instances_only(self):
        """Shortcut to get only cars with available instances."""
        return self.get_queryset().with_available_instances_only()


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
    
    # Custom Manager
    objects = CarManager()
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        """Returns the car's brand, name, plate number, and status as a string."""
        return f"{self.brand} {self.name} - {self.plate_number} ({self.status})"
    
    def get_available_count_for_dates(self, pickup_date, return_date, exclude_booking_pk=None):
        """
        Returns the number of car instances available for the given date range.
        
        Args:
            pickup_date: Start date of the rental period
            return_date: End date of the rental period
            exclude_booking_pk: Optional booking ID to exclude (for edit scenarios)
        
        Returns:
            int: Count of available instances (never negative)
        
        Business Rules:
            - Excludes instances with status MAINTENANCE
            - Excludes instances assigned to overlapping APPROVED/PAID/PENDING bookings
            - Two bookings overlap if: pickup_date < other.return_date AND return_date > other.pickup_date
        """
        from bookings.models import Booking
        
        # Step 1: Count total usable instances (exclude MAINTENANCE)
        total_instances = self.instances.exclude(
            status=CarInstance.Status.MAINTENANCE
        ).count()
        
        # Step 2: Count instances blocked by overlapping bookings
        overlapping_bookings = Booking.objects.filter(
            car=self,
            status__in=[Booking.Status.APPROVED, Booking.Status.PAID, Booking.Status.PENDING],
            pickup_date__lt=return_date,  # Booking starts before requested return
            return_date__gt=pickup_date   # Booking ends after requested pickup
        )
        
        # Step 3: Exclude current booking (for edit scenarios)
        if exclude_booking_pk:
            overlapping_bookings = overlapping_bookings.exclude(pk=exclude_booking_pk)
        
        blocked_count = overlapping_bookings.count()
        
        # Step 4: Return available count (never negative)
        return max(0, total_instances - blocked_count)
    
    def instance_count(self):
        """
        Returns the total number of instances for this car type.
        
        Returns:
            int: Total count of CarInstance records
        """
        return self.instances.count()
    
    def available_instance_count(self):
        """
        Returns the number of instances currently available (not booked, in use, or maintenance).
        
        Returns:
            int: Count of instances with status AVAILABLE
        """
        return self.instances.filter(status=CarInstance.Status.AVAILABLE).count()
    
    def booked_instance_count(self):
        """
        Returns the number of instances currently booked.
        
        Returns:
            int: Count of instances with status BOOKED
        """
        return self.instances.filter(status=CarInstance.Status.BOOKED).count()
    
    def in_use_instance_count(self):
        """
        Returns the number of instances currently in use.
        
        Returns:
            int: Count of instances with status IN_USE
        """
        return self.instances.filter(status=CarInstance.Status.IN_USE).count()
    
    def maintenance_instance_count(self):
        """
        Returns the number of instances currently in maintenance.
        
        Returns:
            int: Count of instances with status MAINTENANCE
        """
        return self.instances.filter(status=CarInstance.Status.MAINTENANCE).count()


class CarInstance(models.Model):
    """
    Represents an individual physical vehicle instance of a Car type.
    Each instance has its own plate number, status, and mileage.
    """
    
    class Status(models.TextChoices):
        AVAILABLE = "available", "Available"
        BOOKED = "booked", "Booked"
        IN_USE = "in_use", "In Use"
        MAINTENANCE = "maintenance", "Maintenance"
    
    car = models.ForeignKey(
        Car, 
        on_delete=models.CASCADE, 
        related_name='instances',
        help_text="The car type this instance belongs to"
    )
    plate_number = models.CharField(
        max_length=20, 
        unique=True,
        help_text="Unique vehicle plate number"
    )
    status = models.CharField(
        max_length=20, 
        choices=Status.choices, 
        default=Status.AVAILABLE
    )
    mileage = models.PositiveIntegerField(
        validators=[MinValueValidator(0), MaxValueValidator(1_000_000)],
        help_text="Current mileage in kilometers"
    )
    notes = models.TextField(
        blank=True,
        help_text="Maintenance notes or other remarks"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        ordering = ['plate_number']
        verbose_name = 'Car Instance'
        verbose_name_plural = 'Car Instances'
        indexes = [
            models.Index(fields=['status'], name='rentals_carins_status_idx'),
            models.Index(fields=['car'], name='rentals_carins_car_idx'),
        ]
    
    def __str__(self):
        return f"{self.car.brand} {self.car.name} - {self.plate_number} ({self.get_status_display()})"
