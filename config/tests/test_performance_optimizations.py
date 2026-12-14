"""HTTP and caching seam tests for Render Free Tier optimizations (Issue #29)."""

from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.admin_panel.context_processors.notifications import notifications
from apps.admin_panel.models import Notification
from apps.admin_panel.services.exports import build_booking_reports_workbook
from apps.rentals.models import Car, CarInstance
from apps.rentals.services import CarCatalogService
from apps.rentals.templatetags.media_tags import optimize_car_image


class HealthzEndpointTests(TestCase):
    def test_healthz_returns_200_zero_queries_no_session_and_no_ssl_redirect(self):
        with override_settings(
            SECURE_SSL_REDIRECT=True, SECURE_REDIRECT_EXEMPT=[r"^healthz$"]
        ):
            with self.assertNumQueries(0):
                response = self.client.get("/healthz")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b"ok")
        self.assertEqual(response["Cache-Control"], "no-store")
        self.assertNotIn("sessionid", response.cookies)


class NotificationCachingTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user(
            username="cust_cache", email="cust_cache@example.com", password="pw"
        )

    def test_customer_notification_count_cached_and_invalidated(self):
        from django.test import RequestFactory

        rf = RequestFactory()
        req = rf.get("/rentals/home/")
        req.user = self.user

        # First call populates cache
        ctx1 = notifications(req)
        self.assertEqual(ctx1["notification_count"], 0)

        # Second call hits notification count cache (only 1 auth_group check, 0 notification queries)
        with self.assertNumQueries(1):
            ctx2 = notifications(req)
        self.assertEqual(ctx2["notification_count"], 0)

        # Creating a notification invalidates cache immediately
        with self.captureOnCommitCallbacks(execute=True):
            n = Notification.objects.create(
                user=self.user,
                audience=Notification.Audience.CUSTOMER,
                message="Booking approved",
            )
        self.assertEqual(notifications(req)["notification_count"], 1)

        # Marking read invalidates cache immediately
        with self.captureOnCommitCallbacks(execute=True):
            n.mark_as_read()
        self.assertEqual(notifications(req)["notification_count"], 0)

    def test_notification_context_falls_back_when_cache_raises(self):
        from django.test import RequestFactory

        rf = RequestFactory()
        req = rf.get("/rentals/home/")
        req.user = self.user

        with patch("config.utils.cache.cache.get", side_effect=RuntimeError("redis down")):
            ctx = notifications(req)
        self.assertEqual(ctx["notification_count"], 0)


class CatalogCachingTests(TestCase):
    def setUp(self):
        cache.clear()
        self.car = Car.objects.create(
            name="Vios",
            brand=Car.Brand.TOYOTA,
            category=Car.Category.SEDAN,
            transmission=Car.Transmission.AUTOMATIC,
            fuel_type=Car.FuelType.GASOLINE,
            seats=5,
            price=Decimal("2000.00"),
        )
        self.instance = CarInstance.objects.create(
            car=self.car,
            plate_number="ABC-1234",
            status=CarInstance.Status.AVAILABLE,
            mileage=0,
        )

    def test_catalog_page_cached_and_invalidated_on_car_change(self):
        filters = CarCatalogService.build_catalog_filters({})
        page1 = CarCatalogService.build_paginated_catalog_page(filters)
        self.assertEqual(page1.paginator.count, 1)

        with self.assertNumQueries(0):
            page2 = CarCatalogService.build_paginated_catalog_page(filters)
        self.assertEqual(page2.paginator.count, 1)
        self.assertEqual(list(page2.object_list)[0].pk, self.car.pk)

        with self.captureOnCommitCallbacks(execute=True):
            self.instance.status = CarInstance.Status.MAINTENANCE
            self.instance.save()

        page3 = CarCatalogService.build_paginated_catalog_page(filters)
        self.assertEqual(page3.paginator.count, 0)


class MediaAndExportOptimizationTests(TestCase):
    def test_optimize_car_image_rewrites_public_cloudinary_only(self):
        public_url = "https://res.cloudinary.com/demo/image/upload/v123/cars/vios.jpg"
        self.assertEqual(
            optimize_car_image(public_url, 800),
            "https://res.cloudinary.com/demo/image/upload/f_auto,q_auto,w_800,c_limit/v123/cars/vios.jpg",
        )
        # Idempotent
        self.assertEqual(
            optimize_car_image(optimize_car_image(public_url, 800), 800),
            "https://res.cloudinary.com/demo/image/upload/f_auto,q_auto,w_800,c_limit/v123/cars/vios.jpg",
        )
        # Local & private/non-upload URLs untouched
        self.assertEqual(optimize_car_image("/media/cars/vios.jpg"), "/media/cars/vios.jpg")
        private_url = "https://api.cloudinary.com/v1_1/demo/image/download?signature=abc"
        self.assertEqual(optimize_car_image(private_url), private_url)

    def test_lazy_openpyxl_workbook_still_builds_valid_xlsx(self):
        output = build_booking_reports_workbook([])
        self.assertTrue(output.startswith(b"PK"))
        self.assertEqual(reverse("healthz"), "/healthz")
