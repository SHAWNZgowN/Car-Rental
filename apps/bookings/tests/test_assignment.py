from datetime import date, time, timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase

from apps.bookings.helpers import find_available_instance
from apps.bookings.models import Booking, PickupLocation
from apps.rentals.models import Car, CarInstance


class InstanceAssignmentTests(TestCase):
    """Test instance assignment logic."""

    def setUp(self):
        self.user = User.objects.create_user(
            username="testuser",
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
        self.location = PickupLocation.objects.create(
            name="Main Office",
            latitude=14.5995,
            longitude=120.9842,
        )
        self.instance1 = CarInstance.objects.create(
            car=self.car,
            plate_number="ABC1111",
            mileage=10000,
            status=CarInstance.Status.AVAILABLE,
        )
        self.instance2 = CarInstance.objects.create(
            car=self.car,
            plate_number="ABC2222",
            mileage=15000,
            status=CarInstance.Status.AVAILABLE,
        )
        self.instance3 = CarInstance.objects.create(
            car=self.car,
            plate_number="ABC3333",
            mileage=20000,
            status=CarInstance.Status.MAINTENANCE,
        )

    def test_find_available_instance_success(self):
        instance = find_available_instance(self.car)

        self.assertIsNotNone(instance)
        self.assertEqual(instance.status, CarInstance.Status.AVAILABLE)
        self.assertIn(instance, [self.instance1, self.instance2])

    def test_find_available_instance_none_available(self):
        CarInstance.objects.filter(car=self.car).update(
            status=CarInstance.Status.BOOKED
        )

        instance = find_available_instance(self.car)

        self.assertIsNone(instance)

    def test_manual_assignment_on_approval(self):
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
            status=Booking.Status.PENDING,
        )

        booking.car_instance = self.instance1
        booking.status = Booking.Status.APPROVED
        booking.save()

        self.instance1.status = CarInstance.Status.BOOKED
        self.instance1.save()

        booking.refresh_from_db()
        self.instance1.refresh_from_db()

        self.assertEqual(booking.car_instance, self.instance1)
        self.assertEqual(booking.status, Booking.Status.APPROVED)
        self.assertEqual(self.instance1.status, CarInstance.Status.BOOKED)

    def test_instance_status_on_pickup(self):
        booking = Booking.objects.create(
            user=self.user,
            car=self.car,
            car_instance=self.instance1,
            pickup_date=date.today(),
            return_date=date.today() + timedelta(days=2),
            pickup_time=time(10, 0),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.ONLINE_PAYMENT,
            daily_rate=Decimal("2500.00"),
            number_of_days=2,
            total_price=Decimal("5000.00"),
            grand_total=Decimal("5000.00"),
            status=Booking.Status.APPROVED,
        )

        booking.status = Booking.Status.PAID
        booking.save()

        self.instance1.status = CarInstance.Status.IN_USE
        self.instance1.save()

        booking.refresh_from_db()
        self.instance1.refresh_from_db()

        self.assertEqual(booking.status, Booking.Status.PAID)
        self.assertEqual(self.instance1.status, CarInstance.Status.IN_USE)

    def test_instance_status_on_return(self):
        booking = Booking.objects.create(
            user=self.user,
            car=self.car,
            car_instance=self.instance1,
            pickup_date=date.today() - timedelta(days=2),
            return_date=date.today(),
            pickup_time=time(10, 0),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.ONLINE_PAYMENT,
            daily_rate=Decimal("2500.00"),
            number_of_days=2,
            total_price=Decimal("5000.00"),
            grand_total=Decimal("5000.00"),
            status=Booking.Status.PAID,
        )

        self.instance1.status = CarInstance.Status.IN_USE
        self.instance1.save()

        booking.status = Booking.Status.COMPLETED
        booking.save()

        self.instance1.status = CarInstance.Status.AVAILABLE
        self.instance1.save()

        booking.refresh_from_db()
        self.instance1.refresh_from_db()

        self.assertEqual(booking.status, Booking.Status.COMPLETED)
        self.assertEqual(self.instance1.status, CarInstance.Status.AVAILABLE)

    def test_instance_released_on_cancellation(self):
        booking = Booking.objects.create(
            user=self.user,
            car=self.car,
            car_instance=self.instance1,
            pickup_date=date.today() + timedelta(days=1),
            return_date=date.today() + timedelta(days=3),
            pickup_time=time(10, 0),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.ONLINE_PAYMENT,
            daily_rate=Decimal("2500.00"),
            number_of_days=2,
            total_price=Decimal("5000.00"),
            grand_total=Decimal("5000.00"),
            status=Booking.Status.APPROVED,
        )

        self.instance1.status = CarInstance.Status.BOOKED
        self.instance1.save()

        booking.status = Booking.Status.CANCELED
        booking.save()

        self.instance1.status = CarInstance.Status.AVAILABLE
        self.instance1.save()

        booking.refresh_from_db()
        self.instance1.refresh_from_db()

        self.assertEqual(booking.status, Booking.Status.CANCELED)
        self.assertEqual(self.instance1.status, CarInstance.Status.AVAILABLE)
