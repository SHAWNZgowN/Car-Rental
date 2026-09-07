from decimal import Decimal

from django.test import TestCase

from apps.rentals.models import Car, CarInstance


class CarModelTests(TestCase):
    """Test Car model functionality including custom manager."""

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
            quantity=3,
            driver_available=True,
            driver_price_per_day=Decimal("1500.00"),
        )

    def test_car_creation(self):
        self.assertEqual(self.car.name, "Toyota Vios 2023")
        self.assertEqual(self.car.brand, Car.Brand.TOYOTA)
        self.assertEqual(self.car.price, Decimal("2500.00"))
        self.assertTrue(self.car.driver_available)

    def test_instance_count_property_zero(self):
        self.assertEqual(self.car.instance_count(), 0)

    def test_available_instance_count_zero(self):
        self.assertEqual(self.car.available_instance_count(), 0)

    def test_instance_count_with_instances(self):
        CarInstance.objects.create(
            car=self.car,
            plate_number="ABC1234",
            mileage=10000,
            status=CarInstance.Status.AVAILABLE,
        )
        CarInstance.objects.create(
            car=self.car,
            plate_number="DEF5678",
            mileage=15000,
            status=CarInstance.Status.BOOKED,
        )
        CarInstance.objects.create(
            car=self.car,
            plate_number="GHI9012",
            mileage=20000,
            status=CarInstance.Status.MAINTENANCE,
        )

        self.car.refresh_from_db()
        self.assertEqual(self.car.instance_count(), 3)

    def test_available_instance_count_mixed_statuses(self):
        CarInstance.objects.create(
            car=self.car,
            plate_number="ABC1234",
            mileage=10000,
            status=CarInstance.Status.AVAILABLE,
        )
        CarInstance.objects.create(
            car=self.car,
            plate_number="DEF5678",
            mileage=15000,
            status=CarInstance.Status.AVAILABLE,
        )
        CarInstance.objects.create(
            car=self.car,
            plate_number="GHI9012",
            mileage=20000,
            status=CarInstance.Status.BOOKED,
        )
        CarInstance.objects.create(
            car=self.car,
            plate_number="JKL3456",
            mileage=25000,
            status=CarInstance.Status.MAINTENANCE,
        )

        self.car.refresh_from_db()
        self.assertEqual(self.car.instance_count(), 4)
        self.assertEqual(self.car.available_instance_count(), 2)

    def test_custom_manager_with_available_instances_only(self):
        car_no_instances = Car.objects.create(
            name="Honda Civic",
            brand=Car.Brand.HONDA,
            category=Car.Category.SEDAN,
            fuel_type=Car.FuelType.GASOLINE,
            transmission=Car.Transmission.MANUAL,
            mileage=10000,
            seats=5,
            price=Decimal("2000.00"),
        )
        car_all_booked = Car.objects.create(
            name="Ford Ranger",
            brand=Car.Brand.FORD,
            category=Car.Category.TRUCK,
            fuel_type=Car.FuelType.DIESEL,
            transmission=Car.Transmission.MANUAL,
            mileage=30000,
            seats=5,
            price=Decimal("3500.00"),
        )
        CarInstance.objects.create(
            car=car_all_booked,
            plate_number="XYZ9999",
            mileage=30000,
            status=CarInstance.Status.BOOKED,
        )
        CarInstance.objects.create(
            car=self.car,
            plate_number="ABC1234",
            mileage=10000,
            status=CarInstance.Status.AVAILABLE,
        )

        available_cars = Car.objects.with_available_instances_only()
        self.assertEqual(available_cars.count(), 1)
        self.assertIn(self.car, available_cars)
        self.assertNotIn(car_no_instances, available_cars)
        self.assertNotIn(car_all_booked, available_cars)

    def test_custom_manager_with_availability_annotation(self):
        CarInstance.objects.create(
            car=self.car,
            plate_number="ABC1234",
            mileage=10000,
            status=CarInstance.Status.AVAILABLE,
        )
        CarInstance.objects.create(
            car=self.car,
            plate_number="DEF5678",
            mileage=15000,
            status=CarInstance.Status.BOOKED,
        )

        cars_with_availability = Car.objects.with_availability()
        car = cars_with_availability.get(id=self.car.id)

        self.assertEqual(car.total_instances, 2)
        self.assertEqual(car.available_instances, 1)
