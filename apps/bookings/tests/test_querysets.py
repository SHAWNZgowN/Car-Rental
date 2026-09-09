from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase

from apps.bookings.models import (
    Booking,
    BookingQuerySet,
    PickupLocation,
)
from apps.rentals.models import Car, CarInstance


class BookingQuerySetTests(TestCase):
    """Test custom BookingQuerySet and BookingManager methods."""

    def setUp(self):
        self.user = User.objects.create_user(
            username="testuser_qs",
            email="test_qs@example.com",
            password="testpass123",
        )
        self.car = Car.objects.create(
            name="Toyota Vios Test",
            brand=Car.Brand.TOYOTA,
            category=Car.Category.SEDAN,
            fuel_type=Car.FuelType.GASOLINE,
            transmission=Car.Transmission.AUTOMATIC,
            mileage=15000,
            seats=5,
            price=Decimal("2500.00"),
            driver_available=True,
            max_driver_bookings=2,
        )
        self.instance1 = CarInstance.objects.create(
            car=self.car,
            plate_number="QS1234",
            mileage=10000,
            status=CarInstance.Status.AVAILABLE,
        )
        self.instance2 = CarInstance.objects.create(
            car=self.car,
            plate_number="QS5678",
            mileage=20000,
            status=CarInstance.Status.AVAILABLE,
        )
        self.location = PickupLocation.objects.create(
            name="Queryset Test Office",
            latitude=14.5995,
            longitude=120.9842,
        )

    def test_manager_attached(self):
        self.assertIsInstance(Booking.objects.all(), BookingQuerySet)

    def test_status_filters(self):
        b1 = Booking.objects.create(
            user=self.user,
            car=self.car,
            pickup_date=date.today() + timedelta(days=1),
            return_date=date.today() + timedelta(days=2),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.COUNTER_PAYMENT,
            daily_rate=Decimal("2500.00"),
            number_of_days=1,
            status=Booking.Status.PENDING,
        )
        b2 = Booking.objects.create(
            user=self.user,
            car=self.car,
            pickup_date=date.today() + timedelta(days=3),
            return_date=date.today() + timedelta(days=4),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.COUNTER_PAYMENT,
            daily_rate=Decimal("2500.00"),
            number_of_days=1,
            status=Booking.Status.APPROVED,
        )
        b3 = Booking.objects.create(
            user=self.user,
            car=self.car,
            pickup_date=date.today() + timedelta(days=5),
            return_date=date.today() + timedelta(days=6),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.COUNTER_PAYMENT,
            daily_rate=Decimal("2500.00"),
            number_of_days=1,
            status=Booking.Status.PAID,
        )
        b4 = Booking.objects.create(
            user=self.user,
            car=self.car,
            pickup_date=date.today() + timedelta(days=7),
            return_date=date.today() + timedelta(days=8),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.COUNTER_PAYMENT,
            daily_rate=Decimal("2500.00"),
            number_of_days=1,
            status=Booking.Status.COMPLETED,
        )
        b5 = Booking.objects.create(
            user=self.user,
            car=self.car,
            pickup_date=date.today() + timedelta(days=9),
            return_date=date.today() + timedelta(days=10),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.COUNTER_PAYMENT,
            daily_rate=Decimal("2500.00"),
            number_of_days=1,
            status=Booking.Status.CANCELED,
        )

        self.assertIn(b1, Booking.objects.pending())
        self.assertNotIn(b2, Booking.objects.pending())

        self.assertIn(b2, Booking.objects.approved())
        self.assertIn(b3, Booking.objects.paid())
        self.assertIn(b4, Booking.objects.completed())
        self.assertIn(b5, Booking.objects.canceled())
        self.assertEqual(Booking.objects.for_user(self.user).count(), 5)

    def test_find_available_instance_order_by_mileage(self):
        found = Booking.objects.find_available_instance(self.car)
        self.assertEqual(found, self.instance1)

    def test_find_available_instance_with_shadow_locking(self):
        Booking.objects.create(
            user=self.user,
            car=self.car,
            blocks_car_instance=self.instance1,
            pickup_date=date.today() + timedelta(days=5),
            return_date=date.today() + timedelta(days=8),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.COUNTER_PAYMENT,
            daily_rate=Decimal("2500.00"),
            number_of_days=3,
            status=Booking.Status.PENDING_CONFIRMATION,
            is_advance_booking=True,
        )

        found = Booking.objects.find_available_instance(
            self.car,
            pickup_date=date.today() + timedelta(days=6),
            return_date=date.today() + timedelta(days=7),
        )
        self.assertEqual(found, self.instance2)

    def test_check_driver_availability(self):
        slots = Booking.objects.check_driver_availability(
            self.car,
            date.today() + timedelta(days=1),
            date.today() + timedelta(days=3),
        )
        self.assertEqual(slots, 2)

    def test_no_model_or_admin_file_exceeds_300_lines(self):
        """Enforce acceptance criterion: No model or admin file in bookings exceeds 300 lines."""
        from pathlib import Path

        bookings_dir = Path(__file__).resolve().parent.parent
        oversized_files = []

        for target_subdir in ["models", "admin"]:
            dir_path = bookings_dir / target_subdir
            for py_file in dir_path.glob("*.py"):
                with open(py_file, encoding="utf-8") as f:
                    lines = f.readlines()
                    if len(lines) > 300:
                        oversized_files.append((py_file.name, len(lines)))

        self.assertEqual(
            oversized_files,
            [],
            f"Files exceeding 300 lines in bookings models/admin: {oversized_files}",
        )

    def test_queries_directory_removed(self):
        """Enforce acceptance criterion: bookings/queries/ directory deleted."""
        from pathlib import Path

        bookings_dir = Path(__file__).resolve().parent.parent
        queries_dir = bookings_dir / "queries"
        self.assertFalse(
            queries_dir.exists(), "bookings/queries/ directory should be deleted"
        )
