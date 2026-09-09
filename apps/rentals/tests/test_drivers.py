from datetime import date, time, timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase

from apps.bookings.models import Booking, PickupLocation
from apps.rentals.models import Car, CarInstance, Driver


class DriverModelTests(TestCase):
    """Test Driver model functionality including availability methods."""

    def setUp(self):
        self.user = User.objects.create_user(
            username="testcustomer",
            email="test@example.com",
            password="testpass123",
        )

        self.car = Car.objects.create(
            name="Test Sedan",
            brand=Car.Brand.TOYOTA,
            category=Car.Category.SEDAN,
            fuel_type=Car.FuelType.GASOLINE,
            transmission=Car.Transmission.AUTOMATIC,
            mileage=10000,
            seats=5,
            price=Decimal("2000.00"),
            driver_available=True,
            driver_price_per_day=Decimal("1500.00"),
            driver_weekend_rate=Decimal("2000.00"),
        )
        self.car_instance = CarInstance.objects.create(
            car=self.car,
            plate_number="TEST-001",
            status=CarInstance.Status.AVAILABLE,
            mileage=10000,
        )
        self.pickup_location = PickupLocation.objects.create(
            name="Test Location",
            google_maps_link="https://maps.google.com",
        )
        self.driver1 = Driver.objects.create(
            first_name="John",
            last_name="Doe",
            phone_number="09171234567",
            status=Driver.Status.AVAILABLE,
        )
        self.driver2 = Driver.objects.create(
            first_name="Jane",
            last_name="Smith",
            phone_number="09181234567",
            status=Driver.Status.AVAILABLE,
        )
        self.driver3_unavailable = Driver.objects.create(
            first_name="Bob",
            last_name="Wilson",
            phone_number="09191234567",
            status=Driver.Status.UNAVAILABLE,
        )

    def test_driver_full_name(self):
        self.assertEqual(self.driver1.full_name, "John Doe")
        self.assertEqual(self.driver2.full_name, "Jane Smith")

    def test_driver_is_available_manual_status(self):
        pickup = date.today() + timedelta(days=1)
        return_date = date.today() + timedelta(days=5)

        self.assertTrue(self.driver1.is_available_for_dates(pickup, return_date))
        self.assertFalse(
            self.driver3_unavailable.is_available_for_dates(pickup, return_date)
        )

    def test_get_available_drivers_basic(self):
        pickup = date.today() + timedelta(days=1)
        return_date = date.today() + timedelta(days=5)

        available = Driver.get_available_drivers(pickup, return_date)
        self.assertEqual(available.count(), 2)
        self.assertIn(self.driver1, available)
        self.assertIn(self.driver2, available)
        self.assertNotIn(self.driver3_unavailable, available)

    def test_get_available_drivers_with_booking_conflict(self):
        pickup = date.today() + timedelta(days=1)
        return_date = date.today() + timedelta(days=5)

        Booking.objects.create(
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
            status=Booking.Status.APPROVED,
        )

        available = Driver.get_available_drivers(pickup, return_date)
        self.assertEqual(available.count(), 1)
        self.assertNotIn(self.driver1, available)
        self.assertIn(self.driver2, available)

    def test_get_available_drivers_no_conflict_different_dates(self):
        booking_pickup = date.today() + timedelta(days=1)
        booking_return = date.today() + timedelta(days=5)
        check_pickup = date.today() + timedelta(days=10)
        check_return = date.today() + timedelta(days=15)

        Booking.objects.create(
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
            status=Booking.Status.APPROVED,
        )

        available = Driver.get_available_drivers(check_pickup, check_return)
        self.assertEqual(available.count(), 2)
        self.assertIn(self.driver1, available)
        self.assertIn(self.driver2, available)

    def test_get_available_driver_count_with_pending(self):
        pickup = date.today() + timedelta(days=1)
        return_date = date.today() + timedelta(days=5)

        count = Driver.get_available_driver_count(pickup, return_date)
        self.assertEqual(count, 2)

        Booking.objects.create(
            user=self.user,
            car=self.car,
            pickup_date=pickup,
            return_date=return_date,
            pickup_time=time(9, 0),
            pickup_location=self.pickup_location,
            payment_method=Booking.PaymentMethod.ONLINE_PAYMENT,
            with_driver=True,
            driver=None,
            daily_rate=self.car.price,
            number_of_days=4,
            status=Booking.Status.PENDING,
        )

        count = Driver.get_available_driver_count(pickup, return_date)
        self.assertEqual(count, 1)

    def test_driver_availability_excludes_self_booking(self):
        pickup = date.today() + timedelta(days=1)
        return_date = date.today() + timedelta(days=5)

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
            status=Booking.Status.APPROVED,
        )

        is_available = self.driver1.is_available_for_dates(
            pickup,
            return_date,
            exclude_booking_pk=booking.pk,
        )
        self.assertTrue(is_available)

        is_available_new = self.driver1.is_available_for_dates(pickup, return_date)
        self.assertFalse(is_available_new)
