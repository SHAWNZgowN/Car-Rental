from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.test import TestCase

from apps.rentals.models import Car, CarInstance


class CarInstanceModelTests(TestCase):
    """Test CarInstance model functionality."""

    def setUp(self):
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

    def test_instance_creation(self):
        self.assertEqual(self.instance.plate_number, "ABC1234")
        self.assertEqual(self.instance.mileage, 10000)
        self.assertEqual(self.instance.status, CarInstance.Status.AVAILABLE)
        self.assertEqual(self.instance.car, self.car)

    def test_unique_plate_number(self):
        with self.assertRaises(IntegrityError):
            CarInstance.objects.create(
                car=self.car,
                plate_number="ABC1234",
                mileage=20000,
                status=CarInstance.Status.AVAILABLE,
            )

    def test_status_choices(self):
        statuses = [
            CarInstance.Status.AVAILABLE,
            CarInstance.Status.BOOKED,
            CarInstance.Status.IN_USE,
            CarInstance.Status.MAINTENANCE,
        ]

        for status in statuses:
            self.instance.status = status
            self.instance.save()
            self.instance.refresh_from_db()
            self.assertEqual(self.instance.status, status)

    def test_str_representation(self):
        expected = (
            f"{self.car.brand} {self.car.name} - ABC1234 "
            f"({self.instance.get_status_display()})"
        )
        self.assertEqual(str(self.instance), expected)

    def test_mileage_validation(self):
        self.instance.mileage = -1000
        with self.assertRaises(ValidationError):
            self.instance.full_clean()

    def test_status_filtering(self):
        available = CarInstance.objects.filter(status=CarInstance.Status.AVAILABLE)
        self.assertEqual(available.count(), 1)
        self.assertIn(self.instance, available)

        self.instance.status = CarInstance.Status.MAINTENANCE
        self.instance.save()

        available = CarInstance.objects.filter(status=CarInstance.Status.AVAILABLE)
        self.assertEqual(available.count(), 0)
