from decimal import Decimal
from pathlib import Path

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse
from rest_framework.test import APIRequestFactory

from apps.rentals.models import Car, CarInstance, CarQuerySet

User = get_user_model()


class RentalsStandardizationTests(TestCase):
    """Test suite driving the refactor and standardization of the rentals app (Issue #5)."""

    def setUp(self):
        self.user = User.objects.create_user(
            username="tester",
            email="tester@example.com",
            password="password123",
        )
        self.client = Client()
        self.client.force_login(self.user)

        self.car1 = Car.objects.create(
            name="Toyota Vios",
            brand=Car.Brand.TOYOTA,
            category=Car.Category.SEDAN,
            fuel_type=Car.FuelType.GASOLINE,
            transmission=Car.Transmission.AUTOMATIC,
            mileage=15000,
            seats=5,
            price=Decimal("2500.00"),
            status=Car.Status.AVAILABLE,
        )
        self.car2 = Car.objects.create(
            name="Ford Ranger",
            brand=Car.Brand.FORD,
            category=Car.Category.TRUCK,
            fuel_type=Car.FuelType.DIESEL,
            transmission=Car.Transmission.MANUAL,
            mileage=30000,
            seats=5,
            price=Decimal("3500.00"),
            status=Car.Status.MAINTENANCE,
        )

        CarInstance.objects.create(
            car=self.car1,
            plate_number="VIOS-001",
            mileage=15000,
            status=CarInstance.Status.AVAILABLE,
        )

    def test_car_queryset_active(self):
        """CarQuerySet.active() should filter cars by available status."""
        active_cars = Car.objects.active()
        self.assertIn(self.car1, active_cars)
        self.assertNotIn(self.car2, active_cars)

    def test_car_queryset_search(self):
        """CarQuerySet.search(query) should filter cars by name or brand."""
        toyota_search = Car.objects.search("vios")
        self.assertIn(self.car1, toyota_search)
        self.assertNotIn(self.car2, toyota_search)

        ford_search = Car.objects.search("Ford")
        self.assertIn(self.car2, ford_search)
        self.assertNotIn(self.car1, ford_search)

        empty_search = Car.objects.search("")
        self.assertEqual(empty_search.count(), Car.objects.count())

    def test_car_queryset_with_bookable_instances(self):
        """CarQuerySet.with_bookable_instances() should return cars with available/in_use instances."""
        bookable = Car.objects.with_bookable_instances()
        self.assertIn(self.car1, bookable)
        self.assertNotIn(self.car2, bookable)

    def test_car_objects_manager_is_car_queryset(self):
        """Car.objects should be an instance of CarQuerySet via as_manager()."""
        self.assertIsInstance(Car.objects.all(), CarQuerySet)

    def test_filters_module_apply_car_filters(self):
        """Test filtering logic extracted to rentals/filters.py."""
        from apps.rentals.filters import CarFilter, apply_car_filters

        qs = Car.objects.all()
        filtered = apply_car_filters(qs, brand=Car.Brand.TOYOTA)
        self.assertIn(self.car1, filtered)
        self.assertNotIn(self.car2, filtered)

        filtered_class = CarFilter.apply(qs, brand=Car.Brand.FORD)
        self.assertIn(self.car2, filtered_class)
        self.assertNotIn(self.car1, filtered_class)

    def test_car_catalog_service_in_services_module(self):
        """Test CarCatalogService in rentals/services.py."""
        from apps.rentals.services import CarCatalogService, build_catalog_filters

        params = {"brand": "toyota", "page": "2"}
        filters = CarCatalogService.build_catalog_filters(params)
        self.assertEqual(filters.brand, "toyota")
        self.assertEqual(filters.page_number, "2")

        compat_filters = build_catalog_filters(params)
        self.assertEqual(compat_filters.brand, "toyota")

    def test_views_module_consolidated(self):
        """Verify views.py is a consolidated single file module."""
        rentals_dir = Path(__file__).resolve().parent.parent
        self.assertTrue(
            (rentals_dir / "views.py").is_file(), "rentals/views.py should be a file"
        )
        self.assertFalse(
            (rentals_dir / "views").is_dir(),
            "rentals/views directory should be deleted",
        )

        response = self.client.get(reverse("home"))
        self.assertEqual(response.status_code, 200)

        response = self.client.get(reverse("about"))
        self.assertEqual(response.status_code, 200)

    def test_services_module_consolidated(self):
        """Verify services.py is a consolidated single file module."""
        rentals_dir = Path(__file__).resolve().parent.parent
        self.assertTrue(
            (rentals_dir / "services.py").is_file(),
            "rentals/services.py should be a file",
        )
        self.assertFalse(
            (rentals_dir / "services").is_dir(),
            "rentals/services directory should be deleted",
        )

    def test_permissions_and_serializers_stubs(self):
        """Verify permissions.py and serializers.py stubs exist and function."""
        from apps.rentals.permissions import IsAdminOrReadOnly
        from apps.rentals.serializers import (
            CarSerializer,
        )

        perm = IsAdminOrReadOnly()
        rf = APIRequestFactory()
        req_get = rf.get("/rentals/cars/")
        req_get.user = self.user
        self.assertTrue(perm.has_permission(req_get, None))

        req_post = rf.post("/rentals/cars/")
        req_post.user = self.user
        self.assertFalse(perm.has_permission(req_post, None))

        serializer = CarSerializer(self.car1)
        self.assertEqual(serializer.data["name"], "Toyota Vios")

    def test_no_file_exceeds_300_lines(self):
        """Enforce acceptance criterion: No file in rentals exceeds 300 lines."""
        rentals_dir = Path(__file__).resolve().parent.parent
        oversized_files = []

        for py_file in rentals_dir.rglob("*.py"):
            # Skip migrations directory
            if "migrations" in py_file.parts:
                continue
            with open(py_file, encoding="utf-8") as f:
                lines = f.readlines()
                if len(lines) > 300:
                    oversized_files.append((py_file.name, len(lines)))

        self.assertEqual(
            oversized_files,
            [],
            f"Files exceeding 300 lines in rentals: {oversized_files}",
        )

    def test_queries_directory_removed(self):
        """Enforce acceptance criterion: rentals/queries/ directory deleted."""
        rentals_dir = Path(__file__).resolve().parent.parent
        queries_dir = rentals_dir / "queries"
        self.assertFalse(
            queries_dir.exists(), "rentals/queries/ directory should be deleted"
        )
