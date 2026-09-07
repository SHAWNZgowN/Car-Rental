from datetime import date, time, timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.db import transaction
from django.test import TransactionTestCase

from apps.bookings.helpers import find_available_instance
from apps.bookings.models import Booking, PickupLocation
from apps.rentals.models import Car, CarInstance


class ConcurrencyTests(TransactionTestCase):
    """Test concurrent booking scenarios and race conditions."""

    def setUp(self):
        self.user1 = User.objects.create_user(username="user1", password="pass")
        self.user2 = User.objects.create_user(username="user2", password="pass")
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

    def test_prevent_double_booking_same_instance(self):
        booking1 = Booking.objects.create(
            user=self.user1,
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
            status=Booking.Status.PENDING,
        )
        booking2 = Booking.objects.create(
            user=self.user2,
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
            status=Booking.Status.PENDING,
        )

        with transaction.atomic():
            booking1.car_instance = self.instance
            booking1.status = Booking.Status.APPROVED
            booking1.save()

            self.instance.status = CarInstance.Status.BOOKED
            self.instance.save()

        with transaction.atomic():
            available_instance = find_available_instance(self.car)
            self.assertIsNone(available_instance)

        booking1.refresh_from_db()
        booking2.refresh_from_db()

        self.assertEqual(booking1.car_instance, self.instance)
        self.assertIsNone(booking2.car_instance)

    def test_sequential_bookings_different_dates(self):
        booking1 = Booking.objects.create(
            user=self.user1,
            car=self.car,
            car_instance=self.instance,
            pickup_date=date(2025, 1, 1),
            return_date=date(2025, 1, 3),
            pickup_time=time(10, 0),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.ONLINE_PAYMENT,
            daily_rate=Decimal("2500.00"),
            number_of_days=2,
            total_price=Decimal("5000.00"),
            grand_total=Decimal("5000.00"),
            status=Booking.Status.COMPLETED,
        )

        self.instance.status = CarInstance.Status.AVAILABLE
        self.instance.save()

        booking2 = Booking.objects.create(
            user=self.user2,
            car=self.car,
            pickup_date=date(2025, 1, 5),
            return_date=date(2025, 1, 7),
            pickup_time=time(10, 0),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.ONLINE_PAYMENT,
            daily_rate=Decimal("2500.00"),
            number_of_days=2,
            total_price=Decimal("5000.00"),
            grand_total=Decimal("5000.00"),
            status=Booking.Status.PENDING,
        )

        with transaction.atomic():
            available_instance = find_available_instance(self.car)

            self.assertIsNotNone(available_instance)
            self.assertEqual(available_instance, self.instance)

            booking2.car_instance = available_instance
            booking2.status = Booking.Status.APPROVED
            booking2.save()

            available_instance.status = CarInstance.Status.BOOKED
            available_instance.save()

        booking1.refresh_from_db()
        booking2.refresh_from_db()

        self.assertEqual(booking1.car_instance, self.instance)
        self.assertEqual(booking2.car_instance, self.instance)
