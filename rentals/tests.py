"""
Unit tests for rentals app models and functionality.

Test Coverage:
- Car model: Custom manager and availability methods
- CarInstance model: Status transitions and validation
- Availability calculations: instance_count and available_instance_count
"""

from django.test import TestCase
from django.core.exceptions import ValidationError
from django.db.models import Q
from decimal import Decimal
from .models import Car, CarInstance


class CarModelTests(TestCase):
    """Test Car model functionality including custom manager."""
    
    def setUp(self):
        """Create test car type."""
        self.car = Car.objects.create(
            name="Toyota Vios 2023",
            brand=Car.Brand.TOYOTA,
            category=Car.Category.SEDAN,
            fuel_type=Car.FuelType.GASOLINE,
            transmission=Car.Transmission.AUTOMATIC,
            mileage=15000,
            seats=5,
            price=Decimal('2500.00'),
            quantity=3,
            driver_available=True,
            driver_price_per_day=Decimal('1500.00')
        )
    
    def test_car_creation(self):
        """Test basic car creation with all required fields."""
        self.assertEqual(self.car.name, "Toyota Vios 2023")
        self.assertEqual(self.car.brand, Car.Brand.TOYOTA)
        self.assertEqual(self.car.price, Decimal('2500.00'))
        self.assertTrue(self.car.driver_available)
    
    def test_instance_count_property_zero(self):
        """Test instance_count when no instances exist."""
        count = self.car.instance_count()  # Call as method
        self.assertEqual(count, 0)
    
    def test_available_instance_count_zero(self):
        """Test available_instance_count when no instances exist."""
        count = self.car.available_instance_count()  # Call as method
        self.assertEqual(count, 0)
    
    def test_instance_count_with_instances(self):
        """Test instance_count with multiple instances."""
        # Create 3 instances with different statuses
        CarInstance.objects.create(
            car=self.car,
            plate_number="ABC1234",
            mileage=10000,
            status=CarInstance.Status.AVAILABLE
        )
        CarInstance.objects.create(
            car=self.car,
            plate_number="DEF5678",
            mileage=15000,
            status=CarInstance.Status.BOOKED
        )
        CarInstance.objects.create(
            car=self.car,
            plate_number="GHI9012",
            mileage=20000,
            status=CarInstance.Status.MAINTENANCE
        )
        
        # Refresh from database
        self.car.refresh_from_db()
        
        self.assertEqual(self.car.instance_count(), 3)
    
    def test_available_instance_count_mixed_statuses(self):
        """Test available_instance_count with mixed statuses."""
        # Create instances: 2 available, 1 booked, 1 in maintenance
        CarInstance.objects.create(
            car=self.car,
            plate_number="ABC1234",
            mileage=10000,
            status=CarInstance.Status.AVAILABLE
        )
        CarInstance.objects.create(
            car=self.car,
            plate_number="DEF5678",
            mileage=15000,
            status=CarInstance.Status.AVAILABLE
        )
        CarInstance.objects.create(
            car=self.car,
            plate_number="GHI9012",
            mileage=20000,
            status=CarInstance.Status.BOOKED
        )
        CarInstance.objects.create(
            car=self.car,
            plate_number="JKL3456",
            mileage=25000,
            status=CarInstance.Status.MAINTENANCE
        )
        
        self.car.refresh_from_db()
        
        self.assertEqual(self.car.instance_count(), 4)
        self.assertEqual(self.car.available_instance_count(), 2)
    
    def test_custom_manager_with_available_instances_only(self):
        """Test custom manager filters only cars with available instances."""
        # Create another car with no instances
        car_no_instances = Car.objects.create(
            name="Honda Civic",
            brand=Car.Brand.HONDA,
            category=Car.Category.SEDAN,
            fuel_type=Car.FuelType.GASOLINE,
            transmission=Car.Transmission.MANUAL,
            mileage=10000,
            seats=5,
            price=Decimal('2000.00')
        )
        
        # Create car with only booked instances
        car_all_booked = Car.objects.create(
            name="Ford Ranger",
            brand=Car.Brand.FORD,
            category=Car.Category.TRUCK,
            fuel_type=Car.FuelType.DIESEL,
            transmission=Car.Transmission.MANUAL,
            mileage=30000,
            seats=5,
            price=Decimal('3500.00')
        )
        CarInstance.objects.create(
            car=car_all_booked,
            plate_number="XYZ9999",
            mileage=30000,
            status=CarInstance.Status.BOOKED
        )
        
        # Add available instance to our test car
        CarInstance.objects.create(
            car=self.car,
            plate_number="ABC1234",
            mileage=10000,
            status=CarInstance.Status.AVAILABLE
        )
        
        # Test custom manager
        available_cars = Car.objects.with_available_instances_only()
        
        self.assertEqual(available_cars.count(), 1)
        self.assertIn(self.car, available_cars)
        self.assertNotIn(car_no_instances, available_cars)
        self.assertNotIn(car_all_booked, available_cars)
    
    def test_custom_manager_with_availability_annotation(self):
        """Test custom manager annotates availability counts."""
        # Create instances
        CarInstance.objects.create(
            car=self.car,
            plate_number="ABC1234",
            mileage=10000,
            status=CarInstance.Status.AVAILABLE
        )
        CarInstance.objects.create(
            car=self.car,
            plate_number="DEF5678",
            mileage=15000,
            status=CarInstance.Status.BOOKED
        )
        
        # Use custom manager
        cars_with_availability = Car.objects.with_availability()
        car = cars_with_availability.get(id=self.car.id)
        
        self.assertEqual(car.total_instances, 2)
        self.assertEqual(car.available_instances, 1)


class CarInstanceModelTests(TestCase):
    """Test CarInstance model functionality."""
    
    def setUp(self):
        """Create test car and instance."""
        self.car = Car.objects.create(
            name="Toyota Vios 2023",
            brand=Car.Brand.TOYOTA,
            category=Car.Category.SEDAN,
            fuel_type=Car.FuelType.GASOLINE,
            transmission=Car.Transmission.AUTOMATIC,
            mileage=15000,
            seats=5,
            price=Decimal('2500.00')
        )
        
        self.instance = CarInstance.objects.create(
            car=self.car,
            plate_number="ABC1234",
            mileage=10000,
            status=CarInstance.Status.AVAILABLE
        )
    
    def test_instance_creation(self):
        """Test basic instance creation."""
        self.assertEqual(self.instance.plate_number, "ABC1234")
        self.assertEqual(self.instance.mileage, 10000)
        self.assertEqual(self.instance.status, CarInstance.Status.AVAILABLE)
        self.assertEqual(self.instance.car, self.car)
    
    def test_unique_plate_number(self):
        """Test that plate numbers must be unique."""
        with self.assertRaises(Exception):  # IntegrityError
            CarInstance.objects.create(
                car=self.car,
                plate_number="ABC1234",  # Duplicate
                mileage=20000,
                status=CarInstance.Status.AVAILABLE
            )
    
    def test_status_choices(self):
        """Test all valid status choices."""
        statuses = [
            CarInstance.Status.AVAILABLE,
            CarInstance.Status.BOOKED,
            CarInstance.Status.IN_USE,
            CarInstance.Status.MAINTENANCE
        ]
        
        for status in statuses:
            self.instance.status = status
            self.instance.save()
            self.instance.refresh_from_db()
            self.assertEqual(self.instance.status, status)
    
    def test_str_representation(self):
        """Test string representation of instance."""
        expected = f"{self.car.brand} {self.car.name} - ABC1234 ({self.instance.get_status_display()})"
        self.assertEqual(str(self.instance), expected)
    
    def test_mileage_validation(self):
        """Test mileage must be positive."""
        self.instance.mileage = -1000
        with self.assertRaises(ValidationError):
            self.instance.full_clean()
    
    def test_status_filtering(self):
        """Test filtering instances by status."""
        # Get all available instances
        available = CarInstance.objects.filter(status=CarInstance.Status.AVAILABLE)
        self.assertEqual(available.count(), 1)
        self.assertIn(self.instance, available)
        
        # Change to maintenance
        self.instance.status = CarInstance.Status.MAINTENANCE
        self.instance.save()
        
        # Should no longer be in available filter
        available = CarInstance.objects.filter(status=CarInstance.Status.AVAILABLE)
        self.assertEqual(available.count(), 0)


class AvailabilityCalculationTests(TestCase):
    """Test availability calculations across multiple cars and instances."""
    
    def setUp(self):
        """Create multiple cars with different instance configurations."""
        # Car 1: 3 instances (2 available, 1 booked)
        self.car1 = Car.objects.create(
            name="Toyota Vios",
            brand=Car.Brand.TOYOTA,
            category=Car.Category.SEDAN,
            fuel_type=Car.FuelType.GASOLINE,
            transmission=Car.Transmission.AUTOMATIC,
            mileage=15000,
            seats=5,
            price=Decimal('2500.00')
        )
        CarInstance.objects.create(car=self.car1, plate_number="CAR1-A", mileage=10000, status=CarInstance.Status.AVAILABLE)
        CarInstance.objects.create(car=self.car1, plate_number="CAR1-B", mileage=15000, status=CarInstance.Status.AVAILABLE)
        CarInstance.objects.create(car=self.car1, plate_number="CAR1-C", mileage=20000, status=CarInstance.Status.BOOKED)
        
        # Car 2: 2 instances (all maintenance)
        self.car2 = Car.objects.create(
            name="Honda Civic",
            brand=Car.Brand.HONDA,
            category=Car.Category.SEDAN,
            fuel_type=Car.FuelType.GASOLINE,
            transmission=Car.Transmission.MANUAL,
            mileage=10000,
            seats=5,
            price=Decimal('2000.00')
        )
        CarInstance.objects.create(car=self.car2, plate_number="CAR2-A", mileage=10000, status=CarInstance.Status.MAINTENANCE)
        CarInstance.objects.create(car=self.car2, plate_number="CAR2-B", mileage=15000, status=CarInstance.Status.MAINTENANCE)
        
        # Car 3: No instances
        self.car3 = Car.objects.create(
            name="Ford Ranger",
            brand=Car.Brand.FORD,
            category=Car.Category.TRUCK,
            fuel_type=Car.FuelType.DIESEL,
            transmission=Car.Transmission.MANUAL,
            mileage=30000,
            seats=5,
            price=Decimal('3500.00')
        )
    
    def test_instance_count_multiple_cars(self):
        """Test instance_count for multiple cars."""
        self.assertEqual(self.car1.instance_count(), 3)
        self.assertEqual(self.car2.instance_count(), 2)
        self.assertEqual(self.car3.instance_count(), 0)
    
    def test_available_instance_count_multiple_cars(self):
        """Test available_instance_count for multiple cars."""
        self.assertEqual(self.car1.available_instance_count(), 2)
        self.assertEqual(self.car2.available_instance_count(), 0)
        self.assertEqual(self.car3.available_instance_count(), 0)
    
    def test_queryset_filtering_by_availability(self):
        """Test filtering cars that have available instances."""
        available_cars = Car.objects.with_available_instances_only()
        
        self.assertEqual(available_cars.count(), 1)
        self.assertIn(self.car1, available_cars)
        self.assertNotIn(self.car2, available_cars)
        self.assertNotIn(self.car3, available_cars)
    
    def test_availability_after_status_change(self):
        """Test availability counts update after status changes."""
        # Initially car2 has 0 available
        self.assertEqual(self.car2.available_instance_count(), 0)
        
        # Change one instance to available
        instance = CarInstance.objects.get(plate_number="CAR2-A")
        instance.status = CarInstance.Status.AVAILABLE
        instance.save()
        
        # Refresh and check
        self.car2.refresh_from_db()
        self.assertEqual(self.car2.available_instance_count(), 1)
    
    def test_bulk_availability_query(self):
        """Test efficient bulk availability queries using custom manager."""
        # Use with_availability() to get annotated counts
        cars = Car.objects.with_availability().order_by('id')
        
        # Convert to list to evaluate queryset
        car_list = list(cars)
        
        # Verify annotations
        car1_annotated = next(c for c in car_list if c.id == self.car1.id)
        self.assertEqual(car1_annotated.total_instances, 3)
        self.assertEqual(car1_annotated.available_instances, 2)
        
        car2_annotated = next(c for c in car_list if c.id == self.car2.id)
        self.assertEqual(car2_annotated.total_instances, 2)
        self.assertEqual(car2_annotated.available_instances, 0)
        
        car3_annotated = next(c for c in car_list if c.id == self.car3.id)
        self.assertEqual(car3_annotated.total_instances, 0)
        self.assertEqual(car3_annotated.available_instances, 0)


class DriverModelTests(TestCase):
    """Test Driver model functionality including availability methods."""
    
    def setUp(self):
        """Create test drivers and bookings."""
        from django.contrib.auth.models import User
        from bookings.models import Booking, PickupLocation
        from datetime import date
        from .models import Driver
        
        self.Driver = Driver
        
        # Create a test user
        self.user = User.objects.create_user(
            username='testcustomer',
            email='test@example.com',
            password='testpass123'
        )
        
        # Create test car
        self.car = Car.objects.create(
            name="Test Sedan",
            brand=Car.Brand.TOYOTA,
            category=Car.Category.SEDAN,
            fuel_type=Car.FuelType.GASOLINE,
            transmission=Car.Transmission.AUTOMATIC,
            mileage=10000,
            seats=5,
            price=Decimal('2000.00'),
            driver_available=True,
            driver_price_per_day=Decimal('1500.00'),
            driver_weekend_rate=Decimal('2000.00')
        )
        
        # Create car instance
        self.car_instance = CarInstance.objects.create(
            car=self.car,
            plate_number="TEST-001",
            status=CarInstance.Status.AVAILABLE,
            mileage=10000
        )
        
        # Create pickup location
        self.pickup_location = PickupLocation.objects.create(
            name="Test Location",
            google_maps_link="https://maps.google.com"
        )
        
        # Create test drivers
        self.driver1 = Driver.objects.create(
            first_name="John",
            last_name="Doe",
            phone_number="09171234567",
            status=Driver.Status.AVAILABLE
        )
        
        self.driver2 = Driver.objects.create(
            first_name="Jane",
            last_name="Smith",
            phone_number="09181234567",
            status=Driver.Status.AVAILABLE
        )
        
        self.driver3_unavailable = Driver.objects.create(
            first_name="Bob",
            last_name="Wilson",
            phone_number="09191234567",
            status=Driver.Status.UNAVAILABLE  # Manually unavailable
        )
    
    def test_driver_full_name(self):
        """Test driver full_name property."""
        self.assertEqual(self.driver1.full_name, "John Doe")
        self.assertEqual(self.driver2.full_name, "Jane Smith")
    
    def test_driver_is_available_manual_status(self):
        """Test that manually unavailable drivers are not available."""
        from datetime import date, timedelta
        
        today = date.today()
        pickup = today + timedelta(days=1)
        return_date = today + timedelta(days=5)
        
        # Available driver should be available
        self.assertTrue(self.driver1.is_available_for_dates(pickup, return_date))
        
        # Manually unavailable driver should NOT be available
        self.assertFalse(self.driver3_unavailable.is_available_for_dates(pickup, return_date))
    
    def test_get_available_drivers_basic(self):
        """Test getting available drivers without bookings."""
        from datetime import date, timedelta
        
        today = date.today()
        pickup = today + timedelta(days=1)
        return_date = today + timedelta(days=5)
        
        # Should return 2 available drivers (excluding manually unavailable)
        available = self.Driver.get_available_drivers(pickup, return_date)
        self.assertEqual(available.count(), 2)
        self.assertIn(self.driver1, available)
        self.assertIn(self.driver2, available)
        self.assertNotIn(self.driver3_unavailable, available)
    
    def test_get_available_drivers_with_booking_conflict(self):
        """Test that drivers with conflicting bookings are excluded."""
        from datetime import date, timedelta, time
        from bookings.models import Booking
        
        today = date.today()
        pickup = today + timedelta(days=1)
        return_date = today + timedelta(days=5)
        
        # Create an approved booking with driver1
        booking = Booking.objects.create(
            user=self.user,
            car=self.car,
            car_instance=self.car_instance,
            pickup_date=pickup,
            return_date=return_date,
            pickup_time=time(9, 0),
            pickup_location=self.pickup_location,
            payment_method=Booking.PaymentMethod.ONLINE_PAYMENT,
            with_driver=True,
            driver=self.driver1,
            daily_rate=self.car.price,
            number_of_days=4,
            status=Booking.Status.APPROVED
        )
        
        # driver1 should now be excluded due to conflicting booking
        available = self.Driver.get_available_drivers(pickup, return_date)
        self.assertEqual(available.count(), 1)
        self.assertNotIn(self.driver1, available)
        self.assertIn(self.driver2, available)
    
    def test_get_available_drivers_no_conflict_different_dates(self):
        """Test driver available when booking is for different dates."""
        from datetime import date, timedelta, time
        from bookings.models import Booking
        
        today = date.today()
        
        # Booking for days 1-5
        booking_pickup = today + timedelta(days=1)
        booking_return = today + timedelta(days=5)
        
        # Check availability for days 10-15 (no overlap)
        check_pickup = today + timedelta(days=10)
        check_return = today + timedelta(days=15)
        
        # Create an approved booking with driver1 for days 1-5
        booking = Booking.objects.create(
            user=self.user,
            car=self.car,
            car_instance=self.car_instance,
            pickup_date=booking_pickup,
            return_date=booking_return,
            pickup_time=time(9, 0),
            pickup_location=self.pickup_location,
            payment_method=Booking.PaymentMethod.ONLINE_PAYMENT,
            with_driver=True,
            driver=self.driver1,
            daily_rate=self.car.price,
            number_of_days=4,
            status=Booking.Status.APPROVED
        )
        
        # For non-overlapping dates, driver1 should be available
        available = self.Driver.get_available_drivers(check_pickup, check_return)
        self.assertEqual(available.count(), 2)
        self.assertIn(self.driver1, available)
        self.assertIn(self.driver2, available)
    
    def test_get_available_driver_count_with_pending(self):
        """Test that pending bookings reduce available count."""
        from datetime import date, timedelta, time
        from bookings.models import Booking
        
        today = date.today()
        pickup = today + timedelta(days=1)
        return_date = today + timedelta(days=5)
        
        # Initial count should be 2
        count = self.Driver.get_available_driver_count(pickup, return_date)
        self.assertEqual(count, 2)
        
        # Create a pending booking requesting a driver (no driver assigned yet)
        booking = Booking.objects.create(
            user=self.user,
            car=self.car,
            pickup_date=pickup,
            return_date=return_date,
            pickup_time=time(9, 0),
            pickup_location=self.pickup_location,
            payment_method=Booking.PaymentMethod.ONLINE_PAYMENT,
            with_driver=True,
            driver=None,  # Not assigned yet
            daily_rate=self.car.price,
            number_of_days=4,
            status=Booking.Status.PENDING
        )
        
        # Count should now be 1 (one spot reserved for pending)
        count = self.Driver.get_available_driver_count(pickup, return_date)
        self.assertEqual(count, 1)
    
    def test_driver_availability_excludes_self_booking(self):
        """Test that driver's own booking is excluded when checking availability for edit."""
        from datetime import date, timedelta, time
        from bookings.models import Booking
        
        today = date.today()
        pickup = today + timedelta(days=1)
        return_date = today + timedelta(days=5)
        
        # Create booking with driver1
        booking = Booking.objects.create(
            user=self.user,
            car=self.car,
            car_instance=self.car_instance,
            pickup_date=pickup,
            return_date=return_date,
            pickup_time=time(9, 0),
            pickup_location=self.pickup_location,
            payment_method=Booking.PaymentMethod.ONLINE_PAYMENT,
            with_driver=True,
            driver=self.driver1,
            daily_rate=self.car.price,
            number_of_days=4,
            status=Booking.Status.APPROVED
        )
        
        # When checking for THIS booking's edit, driver1 should still be available
        # (exclude_booking_pk parameter)
        is_available = self.driver1.is_available_for_dates(
            pickup, return_date, exclude_booking_pk=booking.pk
        )
        self.assertTrue(is_available)
        
        # But for a NEW booking, driver1 should NOT be available
        is_available_new = self.driver1.is_available_for_dates(pickup, return_date)
        self.assertFalse(is_available_new)
