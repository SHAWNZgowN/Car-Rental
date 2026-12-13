"""Access control and private storage tests for staff Driver license images."""

import shutil
import tempfile
from datetime import timedelta
from decimal import Decimal
from io import BytesIO
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from apps.bookings.models import Booking, PickupLocation
from apps.rentals.models import Car, Driver

User = get_user_model()


def _make_png(name: str = "license.png") -> SimpleUploadedFile:
    buf = BytesIO()
    Image.new("RGB", (16, 16), color="green").save(buf, format="PNG")
    return SimpleUploadedFile(name, buf.getvalue(), content_type="image/png")


class DriverLicensePrivateStorageTests(TestCase):
    def setUp(self):
        self.temp_dir = Path(tempfile.mkdtemp(prefix="driver-doc-test-"))
        self.media_dir = self.temp_dir / "media"
        self.private_dir = self.temp_dir / "private_media"
        self.media_dir.mkdir()
        self.private_dir.mkdir()

        storage_override = override_settings(
            MEDIA_ROOT=self.media_dir,
            PRIVATE_MEDIA_ROOT=self.private_dir,
            STORAGES={
                **settings.STORAGES,
                "default": {
                    "BACKEND": "django.core.files.storage.FileSystemStorage",
                    "OPTIONS": {"location": self.media_dir},
                },
                "private_documents": {
                    "BACKEND": "django.core.files.storage.FileSystemStorage",
                    "OPTIONS": {"location": self.private_dir, "base_url": None},
                },
            },
        )
        storage_override.enable()
        self.addCleanup(storage_override.disable)
        self.addCleanup(lambda: shutil.rmtree(self.temp_dir, ignore_errors=True))

        self.staff_group, _ = Group.objects.get_or_create(name="Staff")
        self.owner = User.objects.create_user(
            username="drv_owner", email="drv_owner@example.com", password="pass"
        )
        self.other = User.objects.create_user(
            username="drv_other", email="drv_other@example.com", password="pass"
        )
        self.staff = User.objects.create_user(
            username="drv_staff", email="drv_staff@example.com", password="pass"
        )
        self.staff.groups.add(self.staff_group)

        self.location = PickupLocation.objects.create(
            name="Test Hub", latitude=14.5995, longitude=120.9842
        )
        self.car = Car.objects.create(
            name="Driver Sedan",
            brand=Car.Brand.TOYOTA,
            category=Car.Category.SEDAN,
            fuel_type=Car.FuelType.GASOLINE,
            transmission=Car.Transmission.AUTOMATIC,
            mileage=10000,
            seats=5,
            price=Decimal("2000.00"),
            driver_available=True,
            driver_price_per_day=Decimal("1000.00"),
            driver_weekend_rate=Decimal("1000.00"),
        )

    def test_driver_license_uses_private_storage_and_enforces_access_control(self):
        driver = Driver.objects.create(
            first_name="Pedro",
            last_name="Santos",
            phone_number="09171230000",
            license_front=_make_png("pedro_secret_front.png"),
            license_back=_make_png("pedro_secret_back.png"),
        )
        stored_name = driver.license_front.name
        self.assertNotIn("pedro_secret_front", stored_name)
        self.assertTrue(driver.license_front.storage.exists(stored_name))
        self.assertFalse((self.media_dir / stored_name).exists())
        self.assertEqual(self.client.get(f"/media/{stored_name}").status_code, 404)

        license_url = reverse(
            "driver_license_document",
            kwargs={"driver_id": driver.id, "field_name": "license_front"},
        )

        anon_resp = self.client.get(license_url)
        self.assertEqual(anon_resp.status_code, 302)
        self.assertTrue(anon_resp["Location"].startswith(reverse("login")))

        self.client.force_login(self.other)
        self.assertEqual(self.client.get(license_url).status_code, 403)

        pickup = timezone.localdate() + timedelta(days=2)
        Booking.objects.create(
            user=self.owner,
            car=self.car,
            driver=driver,
            with_driver=True,
            pickup_date=pickup,
            return_date=pickup + timedelta(days=1),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.COUNTER_PAYMENT,
            daily_rate=Decimal("2000.00"),
            number_of_days=1,
            status=Booking.Status.APPROVED,
        )
        self.client.force_login(self.owner)
        owner_resp = self.client.get(license_url)
        self.assertEqual(owner_resp.status_code, 200)
        self.assertEqual(owner_resp["Cache-Control"], "private, no-store")
        self.assertEqual(owner_resp["X-Content-Type-Options"], "nosniff")
        self.assertTrue(b"".join(owner_resp.streaming_content).startswith(b"\x89PNG"))

        list_resp = self.client.get(reverse("booking_list"))
        self.assertEqual(list_resp.status_code, 200)
        self.assertContains(list_resp, license_url)

        self.client.force_login(self.staff)
        staff_resp = self.client.get(license_url)
        self.assertEqual(staff_resp.status_code, 200)
        self.assertTrue(b"".join(staff_resp.streaming_content).startswith(b"\x89PNG"))

        bad_url = reverse(
            "driver_license_document",
            kwargs={"driver_id": driver.id, "field_name": "phone_number"},
        )
        self.assertEqual(self.client.get(bad_url).status_code, 404)
