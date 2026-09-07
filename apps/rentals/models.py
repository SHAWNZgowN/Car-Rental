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
    
    def with_bookable_instances(self):
        """
        Filter to cars that are bookable (AVAILABLE now or IN_USE for advance booking).
        Annotates with availability counts for status badges.
        
        Used for public car discovery pages to enable advance booking feature.
        """
        return self.filter(
            models.Q(instances__status='available') | 
            models.Q(instances__status='in_use')
        ).distinct().annotate(
            available_count=models.Count(
                'instances',
                filter=models.Q(instances__status='available'),
                distinct=True
            ),
            in_use_count=models.Count(
                'instances',
                filter=models.Q(instances__status='in_use'),
                distinct=True
            )
        )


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
    
    def with_bookable_instances(self):
        """Shortcut to get cars bookable now or via advance booking."""
        return self.get_queryset().with_bookable_instances()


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
    
    # Vehicle Details (Legacy - use CarInstance for individual vehicles)
    mileage = models.PositiveIntegerField(
        default=0,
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
            - Excludes instances "shadow-locked" by PENDING_CONFIRMATION advance bookings
            - Two bookings overlap if: pickup_date < other.return_date AND return_date > other.pickup_date
        """
        from apps.bookings.models import Booking
        from django.db.models import Q
        
        # Step 1: Count total usable instances (exclude MAINTENANCE)
        total_instances = self.instances.exclude(
            status=CarInstance.Status.MAINTENANCE
        ).count()
        
        # Step 2: Count instances blocked by overlapping standard bookings
        overlapping_standard = Booking.objects.filter(
            car=self,
            status__in=[Booking.Status.APPROVED, Booking.Status.PAID, Booking.Status.PENDING],
            pickup_date__lt=return_date,
            return_date__gt=pickup_date
        )
        
        # Step 3: Count instances "shadow-locked" by PENDING_CONFIRMATION advance bookings
        # These bookings reserve a specific instance via blocks_car_instance
        overlapping_advance = Booking.objects.filter(
            blocks_car_instance__car=self,
            status=Booking.Status.PENDING_CONFIRMATION,
            pickup_date__lt=return_date,
            return_date__gt=pickup_date
        )
        
        # Step 4: Exclude current booking (for edit scenarios)
        if exclude_booking_pk:
            overlapping_standard = overlapping_standard.exclude(pk=exclude_booking_pk)
            overlapping_advance = overlapping_advance.exclude(pk=exclude_booking_pk)
        
        # Combine counts (distinct instances)
        standard_count = overlapping_standard.count()
        advance_count = overlapping_advance.count()
        blocked_count = standard_count + advance_count
        
        # Step 5: Return available count (never negative)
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

    def will_be_available_by(self, target_date):
        """
        Check if this car instance will be available by the target date.
        
        Used for Advance Booking eligibility. Checks the current in-use rental's
        return date plus the turnaround buffer against the target date.
        
        Args:
            target_date: The date to check availability for (typically pickup_date)
            
        Returns:
            tuple: (is_available: bool, active_booking: Booking or None)
        """
        from django.conf import settings
        from datetime import timedelta
        from apps.bookings.models import Booking
        
        # If already available, immediately return True
        if self.status == self.Status.AVAILABLE:
            return (True, None)
        
        # If in maintenance WITHOUT a pending advance booking conflict, consider it blocked
        if self.status == self.Status.MAINTENANCE:
            return (False, None)
        
        # For IN_USE or BOOKED, find the active rental
        active_booking = Booking.objects.filter(
            car_instance=self,
            status__in=[Booking.Status.PAID, Booking.Status.APPROVED]
        ).first()
        
        if not active_booking:
            # Instance is locked but no active booking found (edge case)
            return (False, None)
        
        # Get turnaround buffer from settings (default 24 hours)
        turnaround_hours = getattr(settings, 'ADVANCE_BOOKING_TURNAROUND_HOURS', 24)
        buffer_delta = timedelta(hours=turnaround_hours)
        
        # Calculate earliest available date
        earliest_available = active_booking.return_date + buffer_delta
        
        # Check if target date is after the buffer period
        if target_date >= earliest_available.date() if hasattr(earliest_available, 'date') else target_date >= earliest_available:
            return (True, active_booking)
        
        return (False, active_booking)


class Driver(models.Model):
    """
    Represents a driver in the global driver pool.
    Drivers can be assigned to bookings that request driver service.
    """
    
    class Status(models.TextChoices):
        AVAILABLE = "available", "Available"
        UNAVAILABLE = "unavailable", "Unavailable"
        LEAVE = "leave", "On Leave"
    
    first_name = models.CharField(max_length=100)
    last_name = models.CharField(max_length=100)
    phone_number = models.CharField(max_length=20)
    license_front = models.ImageField(
        upload_to="drivers/licenses/",
        help_text="Front image of driver's license"
    )
    license_back = models.ImageField(
        upload_to="drivers/licenses/",
        help_text="Back image of driver's license"
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.AVAILABLE,
        help_text="Manual availability status (for leave, sickness, etc.)"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        ordering = ['last_name', 'first_name']
        verbose_name = 'Driver'
        verbose_name_plural = 'Drivers'
    
    def __str__(self):
        return f"{self.first_name} {self.last_name}"
    
    @property
    def full_name(self):
        return f"{self.first_name} {self.last_name}"
    
    def is_available_for_dates(self, pickup_date, return_date, exclude_booking_pk=None):
        """
        Check if this driver is available for the given date range.
        
        Args:
            pickup_date: Start date of the rental period
            return_date: End date of the rental period
            exclude_booking_pk: Optional booking ID to exclude (for edit scenarios)
        
        Returns:
            bool: True if driver is available, False otherwise
        """
        # First check manual status
        if self.status != self.Status.AVAILABLE:
            return False
        
        # Check for overlapping bookings
        from apps.bookings.models import Booking
        
        overlapping_bookings = Booking.objects.filter(
            driver=self,
            status__in=[
                Booking.Status.APPROVED,
                Booking.Status.PAID,
                Booking.Status.PENDING,  # Pending bookings also block the driver
            ],
            pickup_date__lt=return_date,  # Booking starts before requested return
            return_date__gt=pickup_date   # Booking ends after requested pickup
        )
        
        if exclude_booking_pk:
            overlapping_bookings = overlapping_bookings.exclude(pk=exclude_booking_pk)
        
        return not overlapping_bookings.exists()
    
    @classmethod
    def get_available_drivers(cls, pickup_date, return_date, exclude_booking_pk=None):
        """
        Get all drivers available for the given date range.
        
        This returns drivers who are:
        1. Manually marked as Available (status = 'available')
        2. Not assigned to any active booking (Approved/Paid/In Use) during the date range
        
        Args:
            pickup_date: Start date of the rental period
            return_date: End date of the rental period
            exclude_booking_pk: Optional booking ID to exclude (for edit scenarios)
        
        Returns:
            QuerySet: Available Driver objects
        """
        from apps.bookings.models import Booking
        
        # Get all manually available drivers
        available_drivers = cls.objects.filter(status=cls.Status.AVAILABLE)
        
        # Find drivers with conflicting bookings
        conflicting_bookings = Booking.objects.filter(
            driver__isnull=False,
            status__in=[
                Booking.Status.APPROVED,
                Booking.Status.PAID,
            ],
            pickup_date__lt=return_date,
            return_date__gt=pickup_date
        )
        
        if exclude_booking_pk:
            conflicting_bookings = conflicting_bookings.exclude(pk=exclude_booking_pk)
        
        # Exclude drivers with conflicts
        busy_driver_ids = conflicting_bookings.values_list('driver_id', flat=True)
        available_drivers = available_drivers.exclude(pk__in=busy_driver_ids)
        
        return available_drivers
    
    @classmethod
    def get_available_driver_count(cls, pickup_date, return_date, exclude_booking_pk=None):
        """
        Get count of available drivers for the given date range, accounting for pending bookings.
        
        This returns the count of drivers who are:
        1. Manually marked as Available
        2. Not assigned to active bookings (Approved/Paid) during the date range
        3. Minus the count of pending bookings with driver (that haven't been assigned yet)
        
        This prevents overbooking by reserving spots for pending requests.
        
        Args:
            pickup_date: Start date of the rental period
            return_date: End date of the rental period
            exclude_booking_pk: Optional booking ID to exclude (for edit scenarios)
        
        Returns:
            int: Number of available drivers (never negative)
        """
        from apps.bookings.models import Booking
        
        # Get physically available drivers (not on active bookings)
        available_drivers = cls.get_available_drivers(pickup_date, return_date, exclude_booking_pk)
        available_count = available_drivers.count()
        
        # Count pending bookings with driver that overlap with the date range
        # These haven't been assigned yet but should "reserve" a driver spot
        pending_with_driver = Booking.objects.filter(
            with_driver=True,
            driver__isnull=True,  # Not yet assigned
            status__in=[
                Booking.Status.PENDING,
                Booking.Status.APPROVED,
                Booking.Status.PAID,
            ],
            pickup_date__lt=return_date,
            return_date__gt=pickup_date
        )
        
        if exclude_booking_pk:
            pending_with_driver = pending_with_driver.exclude(pk=exclude_booking_pk)
        
        pending_count = pending_with_driver.count()
        
        # Return available minus reserved for pending (never negative)
        return max(0, available_count - pending_count)
