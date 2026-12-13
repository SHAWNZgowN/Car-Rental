"""HTTP view tests for Issue #14: strict image upload validation, randomized filenames, and private document delivery."""

import shutil
import tempfile
from datetime import timedelta
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import cloudinary
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.contrib.messages import get_messages
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from apps.bookings.models import Booking, PickupLocation
from apps.rentals.models import Car, CarInstance
from apps.users.storage import PrivateCloudinaryStorage

User = get_user_model()


def _make_png(name: str = "valid.png") -> SimpleUploadedFile:
    buf = BytesIO()
    Image.new("RGB", (16, 16), color="blue").save(buf, format="PNG")
    return SimpleUploadedFile(name, buf.getvalue(), content_type="image/png")


class DocumentUploadAndAccessSecurityTests(TestCase):
    def setUp(self):
        self.temp_dir = Path(tempfile.mkdtemp(prefix="doc-sec-test-"))
        self.media_dir = self.temp_dir / "media"
        self.private_dir = self.temp_dir / "private_media"
        self.media_dir.mkdir()
        self.private_dir.mkdir()

        self.storage_override = override_settings(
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
        self.storage_override.enable()
        self.addCleanup(self.storage_override.disable)
        self.addCleanup(lambda: shutil.rmtree(self.temp_dir, ignore_errors=True))

        self.staff_group, _ = Group.objects.get_or_create(name="Staff")
        self.owner = User.objects.create_user(
            username="owner@example.com",
            email="owner@example.com",
            password="Str0ng!Pass#2026",
        )
        self.other = User.objects.create_user(
            username="other@example.com",
            email="other@example.com",
            password="Str0ng!Pass#2026",
        )
        self.staff = User.objects.create_user(
            username="staff@example.com",
            email="staff@example.com",
            password="Str0ng!Pass#2026",
        )
        self.staff.groups.add(self.staff_group)

        self.location = PickupLocation.objects.create(
            name="Test Office", latitude=14.5995, longitude=120.9842
        )
        self.car = Car.objects.create(
            name="Test Sedan",
            brand=Car.Brand.TOYOTA,
            category=Car.Category.SEDAN,
            fuel_type=Car.FuelType.GASOLINE,
            transmission=Car.Transmission.AUTOMATIC,
            mileage=10000,
            seats=5,
            price=Decimal("2000.00"),
            driver_available=True,
            driver_price_per_day=Decimal("1000.00"),
        )
        CarInstance.objects.create(
            car=self.car,
            plate_number="SEC1234",
            mileage=10000,
            status=CarInstance.Status.AVAILABLE,
        )

    def _seed_booking_session(self, with_driver: bool = True):
        pickup = timezone.localdate() + timedelta(days=3)
        ret = pickup + timedelta(days=2)
        session = self.client.session
        session["selected_car"] = {"id": self.car.id}
        session["booking_details"] = {
            "pickup_date": pickup.isoformat(),
            "return_date": ret.isoformat(),
            "pickup_time": "10:00 AM",
            "pickup_time_24hr": "10:00",
            "pickup_location": self.location.name,
            "payment_method": Booking.PaymentMethod.ONLINE_PAYMENT,
            "with_driver": with_driver,
            "is_advance_booking": False,
        }
        session["personal_info"] = {
            "first_name": "Juan",
            "last_name": "Dela Cruz",
            "fb_username": "juan.delacruz",
            "phone": "09171234567",
        }
        session.save()

    def test_booking_upload_rejects_invalid_types_oversized_and_empty_files(self):
        self.client.force_login(self.owner)
        submit_url = reverse("submit_booking", kwargs={"car_id": self.car.id})

        bad_files = [
            SimpleUploadedFile("evil.html", b"<html><script>alert(1)</script></html>", content_type="text/html"),
            SimpleUploadedFile("fake.jpg", b"<html>not an image</html>", content_type="image/jpeg"),
            SimpleUploadedFile("vector.svg", b"<svg xmlns='http://www.w3.org/2000/svg'></svg>", content_type="image/svg+xml"),
            SimpleUploadedFile("payload.exe", b"MZ\x90\x00binary", content_type="application/octet-stream"),
            SimpleUploadedFile("empty.png", b"", content_type="image/png"),
            SimpleUploadedFile("huge.png", b"\x89PNG" + b"0" * (5 * 1024 * 1024 + 1), content_type="image/png"),
        ]

        for bad_file in bad_files:
            with self.subTest(filename=bad_file.name):
                self._seed_booking_session(with_driver=False)
                resp = self.client.post(
                    submit_url,
                    {
                        "valid_id_front": bad_file,
                        "valid_id_back": _make_png("back.png"),
                        "drivers_license_front": _make_png("dl_front.png"),
                        "drivers_license_back": _make_png("dl_back.png"),
                    },
                )
                self.assertEqual(resp.status_code, 302)
                self.assertEqual(resp["Location"], reverse("booking_list"))
                messages_list = [str(m) for m in get_messages(resp.wsgi_request)]
                self.assertTrue(messages_list)
                self.assertEqual(Booking.objects.count(), 0)

    def test_valid_upload_uses_randomized_private_storage_and_enforces_access_control(self):
        self.client.force_login(self.owner)
        self._seed_booking_session(with_driver=False)

        resp = self.client.post(
            reverse("submit_booking", kwargs={"car_id": self.car.id}),
            {
                "valid_id_front": _make_png("my_passport_secret.png"),
                "valid_id_back": _make_png("my_passport_back.png"),
                "drivers_license_front": _make_png("my_license_front.png"),
                "drivers_license_back": _make_png("my_license_back.png"),
            },
        )
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(Booking.objects.count(), 1)

        self.owner.profile.refresh_from_db()
        stored_name = self.owner.profile.valid_id_front.name
        self.assertNotIn(f"user_{self.owner.id}", stored_name)
        self.assertNotIn("my_passport_secret", stored_name)
        self.assertTrue(self.owner.profile.valid_id_front.storage.exists(stored_name))
        self.assertFalse((self.media_dir / stored_name).exists())

        # Unauthenticated public /media/ fetch cannot access private file
        self.client.logout()
        self.assertEqual(self.client.get(f"/media/{stored_name}").status_code, 404)

        doc_url = reverse(
            "identity_document",
            kwargs={"profile_id": self.owner.profile.id, "field_name": "valid_id_front"},
        )

        # Anonymous user redirected to login
        anon_resp = self.client.get(doc_url)
        self.assertEqual(anon_resp.status_code, 302)
        self.assertTrue(anon_resp["Location"].startswith(reverse("login")))

        # Another customer gets 403 Forbidden
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(doc_url).status_code, 403)

        # Owning customer gets 200 with no-store & nosniff headers and PNG bytes
        self.client.force_login(self.owner)
        owner_resp = self.client.get(doc_url)
        self.assertEqual(owner_resp.status_code, 200)
        self.assertEqual(owner_resp["Cache-Control"], "private, no-store")
        self.assertEqual(owner_resp["X-Content-Type-Options"], "nosniff")
        self.assertTrue(b"".join(owner_resp.streaming_content).startswith(b"\x89PNG"))

        # Staff group member gets 200 with PNG bytes
        self.client.force_login(self.staff)
        staff_resp = self.client.get(doc_url)
        self.assertEqual(staff_resp.status_code, 200)
        self.assertTrue(b"".join(staff_resp.streaming_content).startswith(b"\x89PNG"))

        # Disallowed field name returns 404
        bad_field_url = reverse(
            "identity_document",
            kwargs={"profile_id": self.owner.profile.id, "field_name": "profile_picture"},
        )
        self.assertEqual(self.client.get(bad_field_url).status_code, 404)

    def test_private_cloudinary_signed_url_expiry_delete_and_fail_closed_url(self):
        cloudinary.config(
            cloud_name="test-cloud",
            api_key="test-key",
            api_secret="test-secret",
            secure=True,
        )
        storage = PrivateCloudinaryStorage()

        with patch("apps.users.storage.time.time", return_value=1800000000):
            short_url = storage.signed_url("identity_docs/sample.png", expires_in=60)
            long_url = storage.signed_url("identity_docs/sample.png", expires_in=600)

        self.assertNotEqual(short_url, long_url)
        q_short = parse_qs(urlsplit(short_url).query)
        q_long = parse_qs(urlsplit(long_url).query)
        self.assertEqual(q_short.get("type"), ["authenticated"])
        self.assertEqual(q_long.get("type"), ["authenticated"])
        self.assertEqual(q_short.get("expires_at"), ["1800000060"])
        self.assertEqual(q_long.get("expires_at"), ["1800000600"])
        self.assertNotEqual(q_short.get("signature"), q_long.get("signature"))

        with patch(
            "apps.users.storage.cloudinary.uploader.destroy",
            return_value={"result": "ok"},
        ) as mock_destroy:
            self.assertTrue(storage.delete("identity_docs/sample.png"))
            mock_destroy.assert_called_once()
            _, kwargs = mock_destroy.call_args
            self.assertEqual(kwargs.get("type"), "authenticated")
            self.assertTrue(kwargs.get("invalidate"))
            self.assertEqual(kwargs.get("resource_type"), "image")

        with self.assertRaises(ValueError):
            storage.url("identity_docs/sample.png")
