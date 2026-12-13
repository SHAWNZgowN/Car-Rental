from datetime import date, time, timedelta
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.utils import timezone

from apps.bookings.helpers import check_and_cancel_expired_bookings
from apps.bookings.models import Booking, PickupLocation
from apps.rentals.models import Car, CarInstance


@override_settings(BOOKING_EXPIRY_SECONDS=60)
class AutoCancellationTests(TestCase):
    """Test auto-cancellation of expired approved bookings."""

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
            plate_number="XYZ9999",
            mileage=5000,
            status=CarInstance.Status.AVAILABLE,
        )
        self.location = PickupLocation.objects.create(
            name="Test Office",
            latitude=14.5995,
            longitude=120.9842,
        )

    def test_expired_booking_is_cancelled(self):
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
            convenience_fee=Decimal("130.00"),
            grand_total=Decimal("5130.00"),
            status=Booking.Status.APPROVED,
        )
        self.instance.status = CarInstance.Status.BOOKED
        self.instance.save()

        future_time = timezone.now() + timedelta(seconds=61)
        with patch("django.utils.timezone.now", return_value=future_time):
            cancelled_count = check_and_cancel_expired_bookings()

        booking.refresh_from_db()
        self.instance.refresh_from_db()

        self.assertEqual(booking.status, Booking.Status.CANCELED)
        self.assertEqual(self.instance.status, CarInstance.Status.AVAILABLE)
        self.assertEqual(cancelled_count, 1)

    def test_non_expired_booking_not_cancelled(self):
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
            convenience_fee=Decimal("130.00"),
            grand_total=Decimal("5130.00"),
            status=Booking.Status.APPROVED,
        )
        self.instance.status = CarInstance.Status.BOOKED
        self.instance.save()

        cancelled_count = check_and_cancel_expired_bookings()

        booking.refresh_from_db()
        self.instance.refresh_from_db()

        self.assertEqual(booking.status, Booking.Status.APPROVED)
        self.assertEqual(self.instance.status, CarInstance.Status.BOOKED)
        self.assertEqual(cancelled_count, 0)

    def test_paid_booking_not_cancelled(self):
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
            convenience_fee=Decimal("130.00"),
            grand_total=Decimal("5130.00"),
            status=Booking.Status.PAID,
        )
        self.instance.status = CarInstance.Status.BOOKED
        self.instance.save()

        future_time = timezone.now() + timedelta(seconds=61)
        with patch("django.utils.timezone.now", return_value=future_time):
            cancelled_count = check_and_cancel_expired_bookings()

        booking.refresh_from_db()
        self.instance.refresh_from_db()

        self.assertEqual(booking.status, Booking.Status.PAID)
        self.assertEqual(self.instance.status, CarInstance.Status.BOOKED)
        self.assertEqual(cancelled_count, 0)

    def test_admin_notification_created_on_cancellation(self):
        from apps.admin_panel.models import Notification

        admin_user = User.objects.create_user(
            username="admin",
            email="admin@example.com",
            password="adminpass123",
            is_staff=True,
        )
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
            convenience_fee=Decimal("130.00"),
            grand_total=Decimal("5130.00"),
            status=Booking.Status.APPROVED,
        )
        self.instance.status = CarInstance.Status.BOOKED
        self.instance.save()

        future_time = timezone.now() + timedelta(seconds=61)
        with patch("django.utils.timezone.now", return_value=future_time):
            check_and_cancel_expired_bookings()

        notification = Notification.objects.filter(
            user=admin_user,
            message__contains=f"Booking #{booking.id}",
        ).first()

        self.assertIsNotNone(notification)
        self.assertIn("auto-cancelled", notification.message)

    def test_booking_list_get_throttles_expired_sweep_and_command_runs_unthrottled(self):
        from django.core.cache import cache
        from django.core.management import call_command
        from django.urls import reverse

        cache.clear()
        self.client.force_login(self.user)
        with patch(
            "apps.bookings.services.cancellations.check_and_cancel_expired_bookings",
            return_value=0,
        ) as mock_sweep:
            self.assertEqual(self.client.get(reverse("booking_list")).status_code, 200)
            self.assertEqual(self.client.get(reverse("booking_list")).status_code, 200)
            self.assertEqual(mock_sweep.call_count, 1)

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
            status=Booking.Status.APPROVED,
        )
        future_time = timezone.now() + timedelta(seconds=61)
        with patch("django.utils.timezone.now", return_value=future_time):
            call_command("cancel_expired_bookings")
        booking.refresh_from_db()
        self.assertEqual(booking.status, Booking.Status.CANCELED)
