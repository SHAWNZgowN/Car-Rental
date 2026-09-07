from decimal import Decimal

from django.test import TestCase

from apps.rentals.models import Car, CarInstance


class AvailabilityCalculationTests(TestCase):
    """Test availability calculations across multiple cars and instances."""

    def setUp(self):
        self.car1 = Car.objects.create(
            name="Toyota Vios",
            brand=Car.Brand.TOYOTA,
            category=Car.Category.SEDAN,
            fuel_type=Car.FuelType.GASOLINE,
            transmission=Car.Transmission.AUTOMATIC,
            mileage=15000,
            seats=5,
            price=Decimal("2500.00"),
        )
        CarInstance.objects.create(
            car=self.car1,
            plate_number="CAR1-A",
            mileage=10000,
            status=CarInstance.Status.AVAILABLE,
        )
        CarInstance.objects.create(
            car=self.car1,
            plate_number="CAR1-B",
            mileage=15000,
            status=CarInstance.Status.AVAILABLE,
        )
        CarInstance.objects.create(
            car=self.car1,
            plate_number="CAR1-C",
            mileage=20000,
            status=CarInstance.Status.BOOKED,
        )

        self.car2 = Car.objects.create(
            name="Honda Civic",
            brand=Car.Brand.HONDA,
            category=Car.Category.SEDAN,
            fuel_type=Car.FuelType.GASOLINE,
            transmission=Car.Transmission.MANUAL,
            mileage=10000,
            seats=5,
            price=Decimal("2000.00"),
        )
        CarInstance.objects.create(
            car=self.car2,
            plate_number="CAR2-A",
            mileage=10000,
            status=CarInstance.Status.MAINTENANCE,
        )
        CarInstance.objects.create(
            car=self.car2,
            plate_number="CAR2-B",
            mileage=15000,
            status=CarInstance.Status.MAINTENANCE,
        )

        self.car3 = Car.objects.create(
            name="Ford Ranger",
            brand=Car.Brand.FORD,
            category=Car.Category.TRUCK,
            fuel_type=Car.FuelType.DIESEL,
            transmission=Car.Transmission.MANUAL,
            mileage=30000,
            seats=5,
            price=Decimal("3500.00"),
        )

    def test_instance_count_multiple_cars(self):
        self.assertEqual(self.car1.instance_count(), 3)
        self.assertEqual(self.car2.instance_count(), 2)
        self.assertEqual(self.car3.instance_count(), 0)

    def test_available_instance_count_multiple_cars(self):
        self.assertEqual(self.car1.available_instance_count(), 2)
        self.assertEqual(self.car2.available_instance_count(), 0)
        self.assertEqual(self.car3.available_instance_count(), 0)

    def test_queryset_filtering_by_availability(self):
        available_cars = Car.objects.with_available_instances_only()

        self.assertEqual(available_cars.count(), 1)
        self.assertIn(self.car1, available_cars)
        self.assertNotIn(self.car2, available_cars)
        self.assertNotIn(self.car3, available_cars)

    def test_availability_after_status_change(self):
        self.assertEqual(self.car2.available_instance_count(), 0)

        instance = CarInstance.objects.get(plate_number="CAR2-A")
        instance.status = CarInstance.Status.AVAILABLE
        instance.save()

        self.car2.refresh_from_db()
        self.assertEqual(self.car2.available_instance_count(), 1)

    def test_bulk_availability_query(self):
        cars = Car.objects.with_availability().order_by("id")
        car_list = list(cars)

        car1_annotated = next(c for c in car_list if c.id == self.car1.id)
        self.assertEqual(car1_annotated.total_instances, 3)
        self.assertEqual(car1_annotated.available_instances, 2)

        car2_annotated = next(c for c in car_list if c.id == self.car2.id)
        self.assertEqual(car2_annotated.total_instances, 2)
        self.assertEqual(car2_annotated.available_instances, 0)

        car3_annotated = next(c for c in car_list if c.id == self.car3.id)
        self.assertEqual(car3_annotated.total_instances, 0)
        self.assertEqual(car3_annotated.available_instances, 0)
