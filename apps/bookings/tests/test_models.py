from datetime import date, time, timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase

from apps.bookings.models import Booking, PickupLocation
from apps.rentals.models import Car, CarInstance


class BookingModelTests(TestCase):
    """Test Booking model basic functionality."""

    def setUp(self):
        self.user = User.objects.create_user(
            username="testuser",
            email="test@example.com",
            password="testpass123",
        )
        self.car = Car.objects.create(
            name="Toyota Vios 2023",
            brand=Car.Brand.TOYOTA,
            category=Car.Category.SEDAN,
            fuel_type=Car.FuelType.GASOLINE,
            transmission=Car.Transmission.AUTOMATIC,
            mileage=15000,
            seats=5,
            price=Decimal("2500.00"),
        )
        self.instance = CarInstance.objects.create(
            car=self.car,
            plate_number="ABC1234",
            mileage=10000,
            status=CarInstance.Status.AVAILABLE,
        )
        self.location = PickupLocation.objects.create(
            name="Main Office",
            latitude=14.5995,
            longitude=120.9842,
        )

    def test_booking_creation(self):
        booking = Booking.objects.create(
            user=self.user,
            car=self.car,
            pickup_date=date.today() + timedelta(days=1),
            return_date=date.today() + timedelta(days=3),
            pickup_time=time(10, 0),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.ONLINE_PAYMENT,
            daily_rate=Decimal("2500.00"),
            number_of_days=2,
            total_price=Decimal("5000.00"),
            convenience_fee=Decimal("100.00"),
            grand_total=Decimal("5100.00"),
            status=Booking.Status.PENDING,
        )

        self.assertEqual(booking.user, self.user)
        self.assertEqual(booking.car, self.car)
        self.assertEqual(booking.status, Booking.Status.PENDING)
        self.assertIsNone(booking.car_instance)

    def test_booking_with_assigned_instance(self):
        booking = Booking.objects.create(
            user=self.user,
            car=self.car,
            car_instance=self.instance,
            pickup_date=date.today() + timedelta(days=1),
            return_date=date.today() + timedelta(days=3),
            pickup_time=time(10, 0),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.ONLINE_PAYMENT,
            daily_rate=Decimal("2500.00"),
            number_of_days=2,
            total_price=Decimal("5000.00"),
            convenience_fee=Decimal("100.00"),
            grand_total=Decimal("5100.00"),
            status=Booking.Status.APPROVED,
        )

        self.assertEqual(booking.car_instance, self.instance)

    def test_booking_status_choices(self):
        booking = Booking.objects.create(
            user=self.user,
            car=self.car,
            pickup_date=date.today() + timedelta(days=1),
            return_date=date.today() + timedelta(days=3),
            pickup_time=time(10, 0),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.ONLINE_PAYMENT,
            daily_rate=Decimal("2500.00"),
            number_of_days=2,
            total_price=Decimal("5000.00"),
            grand_total=Decimal("5000.00"),
        )

        statuses = [
            Booking.Status.PENDING,
            Booking.Status.APPROVED,
            Booking.Status.PAID,
            Booking.Status.COMPLETED,
            Booking.Status.COMPLETED,
            Booking.Status.CANCELED,
            Booking.Status.DECLINED,
        ]

        for status in statuses:
            booking.status = status
            booking.save()
            booking.refresh_from_db()
            self.assertEqual(booking.status, status)
