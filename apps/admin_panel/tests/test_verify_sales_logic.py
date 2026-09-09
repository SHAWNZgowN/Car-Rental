from decimal import Decimal
from io import StringIO

from django.contrib.auth.models import User
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from apps.bookings.models import Booking, PickupLocation
from apps.rentals.models import Car, CarInstance


class VerifySalesLogicCommandTests(TestCase):
    """Test verify_sales_logic management command."""

    def _create_car(self, price=Decimal("2500.00")):
        return Car.objects.create(
            name="Toyota Vios",
            brand=Car.Brand.TOYOTA,
            category=Car.Category.SEDAN,
            fuel_type=Car.FuelType.GASOLINE,
            transmission=Car.Transmission.AUTOMATIC,
            mileage=15000,
            seats=5,
            price=price,
        )

    def test_command_fails_when_no_car_exists(self):
        out = StringIO()
        err = StringIO()
        with self.assertRaises(CommandError):
            call_command("verify_sales_logic", stdout=out, stderr=err)

    def test_command_fails_when_no_location_exists(self):
        self._create_car()
        out = StringIO()
        err = StringIO()
        with self.assertRaises(CommandError):
            call_command("verify_sales_logic", stdout=out, stderr=err)

    def test_command_verifies_sales_logic_successfully(self):
        car = self._create_car(price=Decimal("1000.00"))
        CarInstance.objects.create(
            car=car,
            plate_number="XYZ123",
            mileage=1000,
            status=CarInstance.Status.AVAILABLE,
        )
        PickupLocation.objects.create(
            name="Main Branch",
            latitude=14.5995,
            longitude=120.9842,
        )

        out = StringIO()
        call_command("verify_sales_logic", stdout=out)
        output = out.getvalue()

        self.assertIn("SUCCESS: Sales logic is working correctly!", output)
        self.assertIn("PAID booking", output)
        self.assertIn("COMPLETED booking", output)
        self.assertIn("PENALTY (paid)", output)
        self.assertIn("PENALTY (unpaid):       EXCLUDED", output)

        # Ensure cleanup
        self.assertFalse(User.objects.filter(username="sales_test_user").exists())
        self.assertEqual(
            Booking.objects.filter(user__username="sales_test_user").count(), 0
        )
