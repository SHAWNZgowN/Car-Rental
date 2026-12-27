from decimal import Decimal

from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.urls import reverse
from django.utils.text import slugify


class CarQuerySet(models.QuerySet):
    """
    Custom QuerySet for Car model with performance optimizations.
    """

    def active(self):
        """
        Return only active/available cars.
        """
        return self.filter(status=self.model.Status.AVAILABLE)

    def search(self, query):
        """
        Search cars by name or brand.
        """
        if not query:
            return self
        return self.filter(
            models.Q(name__icontains=query) | models.Q(brand__icontains=query)
        )

    def with_availability(self):
        """
        Annotate queryset with availability counts.
        More efficient than calling properties in loops.
        """
        return self.annotate(
            total_instances=models.Count("instances", distinct=True),
            available_instances=models.Count(
                "instances",
                filter=models.Q(instances__status="available"),
                distinct=True,
            ),
        )

    def with_available_instances_only(self):
        """
        Filter to only cars that have at least one available instance.
        Optimized for public listing pages.
        """
        return self.filter(instances__status="available").distinct()

    def with_bookable_instances(self):
        """
        Filter to cars that are bookable (AVAILABLE now or IN_USE for advance booking).
        Annotates with availability counts for status badges.

        Used for public car discovery pages to enable advance booking feature.
        """
        return (
            self.filter(
                models.Q(instances__status="available")
                | models.Q(instances__status="in_use")
            )
            .distinct()
            .annotate(
                available_count=models.Count(
                    "instances",
                    filter=models.Q(instances__status="available"),
                    distinct=True,
                ),
                in_use_count=models.Count(
                    "instances",
                    filter=models.Q(instances__status="in_use"),
                    distinct=True,
                ),
            )
        )

    def with_instance_status(self, instance_status):
        """Filter cars that have at least one instance with the specified status."""
        return (
            self.filter(instances__status=instance_status)
            .distinct()
            .order_by("brand", "name")
        )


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
        IN_USE = "in_use", "In Use"
        MAINTENANCE = "maintenance", "Maintenance"

    # Fields
    name = models.CharField(max_length=100)
    slug = models.SlugField(max_length=140, unique=True, blank=True, db_index=True)
    brand = models.CharField(max_length=50, choices=Brand.choices)
    image = models.ImageField(upload_to="cars/")
    fuel_type = models.CharField(max_length=50, choices=FuelType.choices)
    transmission = models.CharField(max_length=10, choices=Transmission.choices)
    category = models.CharField(max_length=20, choices=Category.choices)

    # Driver Service Fields
    driver_available = models.BooleanField(
        default=True,
        help_text="Whether this car is available with driver service",
        verbose_name="Driver Service Available",
    )
    driver_price_per_day = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=1500.00,
        validators=[MinValueValidator(Decimal("0"))],
        help_text="Daily rate for driver service (in ₱)",
        verbose_name="Driver Rate (per day)",
    )
    max_driver_bookings = models.PositiveIntegerField(
        default=1,
        validators=[MinValueValidator(1)],
        help_text="Maximum number of concurrent driver bookings allowed",
        verbose_name="Max Driver Bookings",
    )
    driver_weekend_rate = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=2000.00,
        validators=[MinValueValidator(Decimal("0"))],
        help_text="Weekend rate for driver service (in ₱)",
        verbose_name="Driver Weekend Rate",
    )
    driver_notes = models.TextField(
        blank=True,
        help_text="Additional notes about driver service for this vehicle",
        verbose_name="Driver Service Notes",
    )

    # Vehicle Details (Legacy - use CarInstance for individual vehicles)
    mileage = models.PositiveIntegerField(
        default=0,
        validators=[MinValueValidator(0), MaxValueValidator(1_000_000)],
    )
    seats = models.PositiveIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(10)]
    )
    price = models.DecimalField(max_digits=7, decimal_places=2)
    quantity = models.PositiveIntegerField(
        default=1, validators=[MinValueValidator(1), MaxValueValidator(1000)]
    )
    plate_number = models.CharField(
        max_length=20,
        unique=True,
        null=True,
        blank=True,
        help_text="Unique vehicle plate number",
    )
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.AVAILABLE
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    # Custom Manager via CarQuerySet
    objects = CarQuerySet.as_manager()

    class Meta:
        app_label = "rentals"
        ordering = ["name"]
        indexes = [
            models.Index(fields=["brand"], name="rentals_car_brand_idx"),
            models.Index(fields=["category"], name="rentals_car_category_idx"),
            models.Index(fields=["fuel_type"], name="rentals_car_fuel_idx"),
            models.Index(fields=["transmission"], name="rentals_car_trans_idx"),
            models.Index(fields=["status"], name="rentals_car_status_idx"),
        ]

    def __str__(self):
        """Returns the car's brand, name, plate number, and status as a string."""
        return f"{self.brand} {self.name} - {self.plate_number} ({self.status})"

    def _generate_unique_slug(self) -> str:
        brand_slug = slugify(self.get_brand_display() or self.brand or "")
        name_slug = slugify(self.name or "")
        if (
            brand_slug
            and name_slug
            and name_slug != brand_slug
            and not name_slug.startswith(f"{brand_slug}-")
        ):
            base = f"{brand_slug}-{name_slug}"
        else:
            base = name_slug or brand_slug or "vehicle"
        base = base[:130].strip("-") or "vehicle"
        candidate = base
        suffix = 2
        qs = Car.objects.exclude(pk=self.pk) if self.pk else Car.objects.all()
        while qs.filter(slug=candidate).exists():
            candidate = f"{base[: 130 - len(str(suffix)) - 1]}-{suffix}"
            suffix += 1
        return candidate

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = self._generate_unique_slug()
            update_fields = kwargs.get("update_fields")
            if update_fields is not None:
                kwargs["update_fields"] = list(set(update_fields) | {"slug"})
        super().save(*args, **kwargs)

    def get_absolute_url(self) -> str:
        return reverse("car_detail", kwargs={"slug": self.slug})

    def get_available_count_for_dates(
        self, pickup_date, return_date, exclude_booking_pk=None
    ):
        """
        Returns the number of car instances available for the given date range.
        """
        from apps.bookings.models import Booking
        from apps.rentals.models.car_instance import CarInstance

        # Step 1: Count total usable instances (exclude MAINTENANCE)
        total_instances = self.instances.exclude(
            status=CarInstance.Status.MAINTENANCE
        ).count()

        # Step 2: Count bookings blocking an instance in the range. Single query
        # so an advance booking matching both car and shadow lock counts once.
        blocking = Booking.objects.blocking_overlap(pickup_date, return_date).filter(
            models.Q(car=self) | models.Q(blocks_car_instance__car=self)
        )
        if exclude_booking_pk:
            blocking = blocking.exclude(pk=exclude_booking_pk)

        # Step 3: Return available count (never negative)
        return max(0, total_instances - blocking.distinct().count())

    def instance_count(self):
        """Returns the total number of instances for this car type."""
        return self.instances.count()

    def available_instance_count(self):
        """Returns the number of instances currently available."""
        from apps.rentals.models.car_instance import CarInstance

        return self.instances.filter(status=CarInstance.Status.AVAILABLE).count()

    def booked_instance_count(self):
        """Returns the number of instances currently booked."""
        from apps.rentals.models.car_instance import CarInstance

        return self.instances.filter(status=CarInstance.Status.BOOKED).count()

    def in_use_instance_count(self):
        """Returns the number of instances currently in use."""
        from apps.rentals.models.car_instance import CarInstance

        return self.instances.filter(status=CarInstance.Status.IN_USE).count()

    def maintenance_instance_count(self):
        """Returns the number of instances currently in maintenance."""
        from apps.rentals.models.car_instance import CarInstance

        return self.instances.filter(status=CarInstance.Status.MAINTENANCE).count()
