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

    def test_concurrent_intake_submissions_block_duplicate_booking_under_profile_lock(self):
        import threading
        from types import SimpleNamespace

        from django.db import connections

        from apps.bookings.services.intake_service import (
            BookingIntakeError,
            BookingIntakeService,
        )
        from apps.bookings.services.intake_submission import BookingSubmission

        # Two available car instances so only the Profile row lock prevents double-booking
        CarInstance.objects.create(
            car=self.car,
            plate_number="DEF5678",
            mileage=12000,
            status=CarInstance.Status.AVAILABLE,
        )
        pickup = date.today() + timedelta(days=3)
        ret = pickup + timedelta(days=2)
        submission = BookingSubmission(
            booking_details={},
            personal_info={
                "first_name": "Juan",
                "last_name": "Dela Cruz",
                "fb_username": "juan.dc",
                "phone": "09171234567",
            },
            pickup_date=pickup,
            return_date=ret,
            pickup_time=time(10, 0),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.ONLINE_PAYMENT,
            with_driver=False,
            is_advance_booking=False,
        )
        barrier = threading.Barrier(2)
        outcomes = []

        def worker():
            try:
                barrier.wait(timeout=5)
                req = SimpleNamespace(user=self.user1, FILES={})
                BookingIntakeService.create_booking_from_submission(
                    req, self.car, submission
                )
                outcomes.append("created")
            except BookingIntakeError:
                outcomes.append("blocked")
            finally:
                connections.close_all()

        threads = [threading.Thread(target=worker) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10)

        self.assertEqual(sorted(outcomes), ["blocked", "created"])
        self.assertEqual(Booking.objects.filter(user=self.user1).count(), 1)

    def test_cancel_customer_booking_rejects_booking_transitioned_to_paid(self):
        from apps.bookings.services.cancellations import cancel_customer_booking

        self.instance.status = CarInstance.Status.BOOKED
        self.instance.save(update_fields=["status"])
        booking = Booking.objects.create(
            user=self.user1,
            car=self.car,
            car_instance=self.instance,
            pickup_date=date.today() + timedelta(days=1),
            return_date=date.today() + timedelta(days=3),
            pickup_time=time(10, 0),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.ONLINE_PAYMENT,
            daily_rate=Decimal("2500.00"),
            number_of_days=2,
            status=Booking.Status.APPROVED,
        )

        # Simulate concurrent payment + rental start after the caller fetched `booking`
        Booking.objects.filter(pk=booking.pk).update(status=Booking.Status.PAID)
        CarInstance.objects.filter(pk=self.instance.pk).update(
            status=CarInstance.Status.IN_USE
        )

        # Pass the stale in-memory APPROVED booking object
        ok, _msg = cancel_customer_booking(booking, user=self.user1)
        self.assertFalse(ok)
        booking.refresh_from_db()
        self.instance.refresh_from_db()
        self.assertEqual(booking.status, Booking.Status.PAID)
        self.assertEqual(self.instance.status, CarInstance.Status.IN_USE)
