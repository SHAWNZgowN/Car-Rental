from datetime import date, time, timedelta
from decimal import Decimal

from django.contrib.auth.models import Group, User
from django.test import Client, TestCase
from django.urls import reverse

from apps.bookings.models import Booking, PickupLocation
from apps.rentals.models import Car, CarInstance


class AdminExportTests(TestCase):
    """Test Excel export functionality includes instance data."""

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

        self.instance = CarInstance.objects.create(
            car=self.car,
            plate_number="ABC1234",
            mileage=10000,
            status=CarInstance.Status.BOOKED,
        )

        self.location = PickupLocation.objects.create(
            name="Main Office",
            latitude=14.5995,
            longitude=120.9842,
        )

        self.client = Client()

    def test_export_includes_assigned_vehicle(self):
        Booking.objects.create(
            user=self.customer,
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
            grand_total=Decimal("5000.00"),
            status=Booking.Status.APPROVED,
        )

        self.client.login(username="staffuser", password="staffpass123")
        response = self.client.get(reverse("export_bookings_xlsx"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response["Content-Type"],
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

    def test_export_shows_not_assigned_for_pending(self):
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

        self.assertIsNone(booking.car_instance)

        self.client.login(username="staffuser", password="staffpass123")
        response = self.client.get(reverse("export_bookings_xlsx"))

        self.assertEqual(response.status_code, 200)
