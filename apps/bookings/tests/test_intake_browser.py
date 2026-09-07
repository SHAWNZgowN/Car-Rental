import os
import shutil
import subprocess
import unittest
from datetime import time, timedelta
from io import BytesIO
from pathlib import Path

from django.conf import settings
from django.contrib.auth import (
    BACKEND_SESSION_KEY,
    HASH_SESSION_KEY,
    SESSION_KEY,
)
from django.contrib.auth.models import User
from django.contrib.sessions.backends.db import SessionStore
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import override_settings
from django.utils import timezone
from PIL import Image

from apps.bookings.models import Booking, PickupLocation
from apps.rentals.models import Car, CarInstance
from apps.users.models import Profile


TEST_ARTIFACT_ROOT = Path(__file__).resolve().parents[2] / ".tmp" / "bookings-tests"
BROWSER_MEDIA_ROOT = TEST_ARTIFACT_ROOT / "browser-media"
UPLOAD_FIXTURE_ROOT = TEST_ARTIFACT_ROOT / "browser-uploads"
NODE_CWD = Path("theme/static_src").resolve()
PLAYWRIGHT_SCRIPT_PATH = (NODE_CWD / "tests" / "booking-intake-scenario.mjs").resolve()
TEST_STORAGES = {
    **getattr(settings, "STORAGES", {}),
    "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
}


def create_fixture_image(path):
    image_bytes = BytesIO()
    Image.new("RGB", (20, 20), color="teal").save(image_bytes, format="JPEG")
    path.write_bytes(image_bytes.getvalue())
    return str(path)


@override_settings(MEDIA_ROOT=BROWSER_MEDIA_ROOT, STORAGES=TEST_STORAGES)
class BookingIntakeBrowserTests(StaticLiveServerTestCase):
    _playwright_startup_error = None

    @classmethod
    def setUpClass(cls):
        shutil.rmtree(BROWSER_MEDIA_ROOT, ignore_errors=True)
        shutil.rmtree(UPLOAD_FIXTURE_ROOT, ignore_errors=True)
        BROWSER_MEDIA_ROOT.mkdir(parents=True, exist_ok=True)
        UPLOAD_FIXTURE_ROOT.mkdir(parents=True, exist_ok=True)
        cls._playwright_startup_error = cls._detect_playwright_startup_error()
        if cls._playwright_startup_error:
            raise unittest.SkipTest(cls._playwright_startup_error)
        super().setUpClass()

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(BROWSER_MEDIA_ROOT, ignore_errors=True)
        shutil.rmtree(UPLOAD_FIXTURE_ROOT, ignore_errors=True)

    @classmethod
    def _detect_playwright_startup_error(cls):
        result = subprocess.run(
            [
                "node",
                "-e",
                "import('@playwright/test').then(() => console.log('playwright-ok')).catch(err => { console.error(err); process.exit(1); })",
            ],
            cwd=NODE_CWD,
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode == 0:
            return None

        stderr = (result.stderr or "").strip()
        stdout = (result.stdout or "").strip()
        details = stderr or stdout or "Unknown Playwright startup error"
        return f"Browser tests skipped: Playwright cannot start in this environment. {details}"

    def setUp(self):
        self.password = "testpass123"
        self.location = PickupLocation.objects.create(
            name="Main Office",
            latitude=14.5995,
            longitude=120.9842,
        )
        self.car = Car.objects.create(
            name="Toyota Vios 2023",
            brand=Car.Brand.TOYOTA,
            category=Car.Category.SEDAN,
            fuel_type=Car.FuelType.GASOLINE,
            transmission=Car.Transmission.AUTOMATIC,
            mileage=15000,
            seats=5,
            price="2500.00",
            driver_available=True,
            driver_price_per_day="1500.00",
            driver_weekend_rate="2000.00",
        )
        self.instance = CarInstance.objects.create(
            car=self.car,
            plate_number=f"ABC{CarInstance.objects.count() + 1000}",
            mileage=10000,
            status=CarInstance.Status.AVAILABLE,
        )
        self.pickup_date = timezone.localdate() + timedelta(days=3)
        self.return_date = self.pickup_date + timedelta(days=2)

        self.valid_id_front_path = create_fixture_image(
            Path(UPLOAD_FIXTURE_ROOT) / f"valid-front-{self._testMethodName}.jpg"
        )
        self.valid_id_back_path = create_fixture_image(
            Path(UPLOAD_FIXTURE_ROOT) / f"valid-back-{self._testMethodName}.jpg"
        )
        self.license_front_path = create_fixture_image(
            Path(UPLOAD_FIXTURE_ROOT) / f"license-front-{self._testMethodName}.jpg"
        )
        self.license_back_path = create_fixture_image(
            Path(UPLOAD_FIXTURE_ROOT) / f"license-back-{self._testMethodName}.jpg"
        )

    def create_user(self, *, email, verified=False):
        user = User.objects.create_user(
            username=email,
            email=email,
            password=self.password,
            first_name="Juan",
            last_name="Dela Cruz",
        )
        if verified:
            user.profile.status = Profile.Status.VERIFIED
            user.profile.fb_username = "juan.verified"
            user.profile.phone = "09171234567"
            user.profile.save()
        return user

    def run_browser_scenario(self, scenario, user, extra_env=None):
        env = os.environ.copy()
        env.update(
            {
                "BASE_URL": self.live_server_url.replace("localhost", "127.0.0.1"),
                "CAR_ID": str(self.car.id),
                "PICKUP_DATE": self.pickup_date.isoformat(),
                "RETURN_DATE": self.return_date.isoformat(),
                "PICKUP_TIME": "10:00",
                "PICKUP_LOCATION": self.location.name,
                "SCENARIO": scenario,
                "VALID_ID_FRONT_PATH": self.valid_id_front_path,
                "VALID_ID_BACK_PATH": self.valid_id_back_path,
                "LICENSE_FRONT_PATH": self.license_front_path,
                "LICENSE_BACK_PATH": self.license_back_path,
            }
        )
        session = SessionStore()
        session[SESSION_KEY] = str(user.pk)
        session[BACKEND_SESSION_KEY] = "django.contrib.auth.backends.ModelBackend"
        session[HASH_SESSION_KEY] = user.get_session_auth_hash()
        session.save()
        env["SESSION_COOKIE_NAME"] = "sessionid"
        env["SESSION_COOKIE_VALUE"] = session.session_key
        if extra_env:
            env.update(extra_env)

        result = subprocess.run(
            ["node", str(PLAYWRIGHT_SCRIPT_PATH)],
            cwd=NODE_CWD,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        if result.returncode != 0:
            self.fail(
                "Playwright scenario failed\n"
                f"Scenario: {scenario}\n"
                f"stdout:\n{result.stdout}\n"
                f"stderr:\n{result.stderr}"
            )

    def test_unverified_user_must_fix_invalid_phone_before_reaching_summary(self):
        user = self.create_user(email="browser-unverified@example.com")
        self.run_browser_scenario("unverified_invalid_phone", user)

    def test_verified_user_skips_step_two(self):
        user = self.create_user(email="browser-verified@example.com", verified=True)
        self.run_browser_scenario("verified_skip", user)

    def test_self_drive_flow_uploads_documents_and_submits(self):
        user = self.create_user(email="browser-submit@example.com")
        self.run_browser_scenario("self_drive_submit", user)
        self.assertTrue(Booking.objects.filter(user=user, car=self.car).exists())

    def test_blocked_date_is_exposed_to_date_picker_state(self):
        blocker = self.create_user(email="browser-blocker@example.com")
        Booking.objects.create(
            user=blocker,
            car=self.car,
            car_instance=self.instance,
            pickup_date=self.pickup_date,
            return_date=self.return_date,
            pickup_time=time(10, 0),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.ONLINE_PAYMENT,
            daily_rate=self.car.price,
            number_of_days=2,
            status=Booking.Status.PENDING,
        )

        user = self.create_user(email="browser-viewer@example.com")
        self.run_browser_scenario(
            "blocked_date_state",
            user,
            extra_env={"BLOCKED_DATE": self.pickup_date.isoformat()},
        )
