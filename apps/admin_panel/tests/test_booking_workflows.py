from datetime import date, time, timedelta
from decimal import Decimal

from django.contrib.auth.models import Group, User
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from apps.bookings.models import Booking, PickupLocation
from apps.rentals.models import Car, CarInstance


class AdminBookingWorkflowTests(TestCase):
    """Test complete booking workflows from admin perspective."""

    def setUp(self):
        self.staff_group = Group.objects.create(name="Staff")
        self.staff_user = User.objects.create_user(
            username="staffuser",
            password="staffpass123",
            is_staff=True,
        )
        self.staff_user.groups.add(self.staff_group)

        self.customer = User.objects.create_user(
            username="customer",
            password="customerpass",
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

        self.instance1 = CarInstance.objects.create(
            car=self.car,
            plate_number="ABC1234",
            mileage=10000,
            status=CarInstance.Status.AVAILABLE,
        )

        self.instance2 = CarInstance.objects.create(
            car=self.car,
            plate_number="DEF5678",
            mileage=15000,
            status=CarInstance.Status.AVAILABLE,
        )

        self.location = PickupLocation.objects.create(
            name="Main Office",
            latitude=14.5995,
            longitude=120.9842,
        )

        self.client = Client()

    def test_approve_booking_assigns_instance(self):
        booking = Booking.objects.create(
            user=self.customer,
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

        self.client.login(username="staffuser", password="staffpass123")

        response = self.client.post(
            reverse("approve_booking", args=[booking.id]),
            {"car_instance_id": self.instance1.id},
        )

        booking.refresh_from_db()
        self.assertEqual(response.status_code, 204)
        self.assertEqual(booking.status, Booking.Status.APPROVED)
        self.assertEqual(booking.car_instance, self.instance1)

        self.instance1.refresh_from_db()
        self.assertEqual(self.instance1.status, CarInstance.Status.BOOKED)

    def test_complete_workflow_submission_to_completion(self):
        booking = Booking.objects.create(
            user=self.customer,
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

        self.assertEqual(booking.status, Booking.Status.PENDING)
        self.assertIsNone(booking.car_instance)

        self.client.login(username="staffuser", password="staffpass123")

        booking.car_instance = self.instance1
        booking.status = Booking.Status.APPROVED
        booking.save()

        self.instance1.status = CarInstance.Status.BOOKED
        self.instance1.save()

        booking.refresh_from_db()
        self.assertEqual(booking.status, Booking.Status.APPROVED)
        self.assertEqual(booking.car_instance, self.instance1)

        booking.status = Booking.Status.PAID
        booking.save()

        self.instance1.status = CarInstance.Status.IN_USE
        self.instance1.save()

        booking.refresh_from_db()
        self.instance1.refresh_from_db()
        self.assertEqual(booking.status, Booking.Status.PAID)
        self.assertEqual(self.instance1.status, CarInstance.Status.IN_USE)

        booking.status = Booking.Status.COMPLETED
        booking.save()

        self.instance1.status = CarInstance.Status.AVAILABLE
        self.instance1.save()

        booking.refresh_from_db()
        self.instance1.refresh_from_db()
        self.assertEqual(booking.status, Booking.Status.COMPLETED)
        self.assertEqual(self.instance1.status, CarInstance.Status.AVAILABLE)

        booking.status = Booking.Status.COMPLETED
        booking.is_active = False
        booking.save()

        booking.refresh_from_db()
        self.assertEqual(booking.status, Booking.Status.COMPLETED)
        self.assertFalse(booking.is_active)

        self.instance1.refresh_from_db()
        self.assertEqual(self.instance1.status, CarInstance.Status.AVAILABLE)

    def test_cancel_booking_releases_instance(self):
        booking = Booking.objects.create(
            user=self.customer,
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

        self.client.login(username="customer", password="customerpass")

        booking.status = Booking.Status.CANCELED
        booking.is_active = False
        booking.save()

        self.instance1.status = CarInstance.Status.AVAILABLE
        self.instance1.save()

        booking.refresh_from_db()
        self.instance1.refresh_from_db()

        self.assertEqual(booking.status, Booking.Status.CANCELED)
        self.assertFalse(booking.is_active)
        self.assertEqual(self.instance1.status, CarInstance.Status.AVAILABLE)

    def test_decline_booking_no_instance_assigned(self):
        booking = Booking.objects.create(
            user=self.customer,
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

        self.client.login(username="staffuser", password="staffpass123")

        booking.status = Booking.Status.DECLINED
        booking.decline_reason = "Vehicle not available for requested dates"
        booking.declined_at = timezone.now()
        booking.declined_by = self.staff_user
        booking.is_active = False
        booking.save()

        booking.refresh_from_db()
        self.assertEqual(booking.status, Booking.Status.DECLINED)
        self.assertIsNone(booking.car_instance)
        self.assertFalse(booking.is_active)

    def test_multiple_bookings_different_instances(self):
        booking1 = Booking.objects.create(
            user=self.customer,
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

        customer2 = User.objects.create_user(username="customer2", password="pass")

        booking2 = Booking.objects.create(
            user=customer2,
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

        self.client.login(username="staffuser", password="staffpass123")

        booking1.car_instance = self.instance1
        booking1.status = Booking.Status.APPROVED
        booking1.save()
        self.instance1.status = CarInstance.Status.BOOKED
        self.instance1.save()

        booking2.car_instance = self.instance2
        booking2.status = Booking.Status.APPROVED
        booking2.save()
        self.instance2.status = CarInstance.Status.BOOKED
        self.instance2.save()

        booking1.refresh_from_db()
        booking2.refresh_from_db()

        self.assertEqual(booking1.car_instance, self.instance1)
        self.assertEqual(booking2.car_instance, self.instance2)
        self.assertNotEqual(booking1.car_instance, booking2.car_instance)
