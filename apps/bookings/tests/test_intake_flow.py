import shutil
import tempfile
from datetime import time, timedelta
from decimal import Decimal
from io import BytesIO
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.messages import get_messages
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from apps.admin_panel.models import Notification
from apps.bookings.models import AdvanceBookingRequest, Booking, PickupLocation
from apps.rentals.models import Car, CarInstance
from apps.users.models import Profile

TEST_ARTIFACT_ROOT = Path(__file__).resolve().parents[2] / ".tmp" / "bookings-tests"
TEST_ARTIFACT_ROOT.mkdir(parents=True, exist_ok=True)
TEST_MEDIA_ROOT = tempfile.mkdtemp(
    prefix="booking-intake-test-media-",
    dir=TEST_ARTIFACT_ROOT,
)
TEST_STORAGES = {
    **getattr(settings, "STORAGES", {}),
    "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
}


def make_uploaded_image(name):
    file_obj = BytesIO()
    Image.new("RGB", (20, 20), color="navy").save(file_obj, format="JPEG")
    return SimpleUploadedFile(name, file_obj.getvalue(), content_type="image/jpeg")


@override_settings(MEDIA_ROOT=TEST_MEDIA_ROOT, STORAGES=TEST_STORAGES)
class BookingIntakeFlowTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TEST_MEDIA_ROOT, ignore_errors=True)

    def setUp(self):
        self.password = "testpass123"
        self.user = User.objects.create_user(
            username="customer@example.com",
            email="customer@example.com",
            password=self.password,
            first_name="Juan",
            last_name="Dela Cruz",
        )
        self.other_user = User.objects.create_user(
            username="other@example.com",
            email="other@example.com",
            password=self.password,
        )
        self.admin = User.objects.create_user(
            username="admin@example.com",
            email="admin@example.com",
            password=self.password,
            is_staff=True,
        )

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
            price=Decimal("2500.00"),
            driver_available=True,
            driver_price_per_day=Decimal("1500.00"),
            driver_weekend_rate=Decimal("2000.00"),
        )
        self.instance = CarInstance.objects.create(
            car=self.car,
            plate_number="ABC1234",
            mileage=10000,
            status=CarInstance.Status.AVAILABLE,
        )
        self.pickup_date = timezone.localdate() + timedelta(days=3)
        self.return_date = self.pickup_date + timedelta(days=2)

    def start_booking_flow(self, user=None):
        self.client.force_login(user or self.user)
        return self.client.get(reverse("book_car", kwargs={"car_id": self.car.id}))

    def post_step_one(self, **overrides):
        payload = {
            "pickup_date": self.pickup_date.isoformat(),
            "return_date": self.return_date.isoformat(),
            "pickup_time": "10:00",
            "pickup_location": self.location.name,
            "payment_method": Booking.PaymentMethod.ONLINE_PAYMENT,
        }
        payload.update(overrides)
        return self.client.post(
            reverse("booking_step_1", kwargs={"car_id": self.car.id}),
            payload,
            HTTP_HX_REQUEST="true",
        )

    def seed_submit_session(self, *, is_advance_booking=False, with_driver=False):
        session = self.client.session
        session["selected_car"] = {"id": self.car.id}
        session["booking_details"] = {
            "pickup_date": self.pickup_date.isoformat(),
            "return_date": self.return_date.isoformat(),
            "pickup_time": "10:00 AM",
            "pickup_time_24hr": "10:00",
            "pickup_location": self.location.name,
            "payment_method": Booking.PaymentMethod.ONLINE_PAYMENT,
            "with_driver": with_driver,
            "is_advance_booking": is_advance_booking,
        }
        session["personal_info"] = {
            "first_name": "Juan",
            "last_name": "Dela Cruz",
            "fb_username": "juan.delacruz",
            "phone": "09171234567",
        }
        session.save()

    def upload_payload(self):
        return {
            "valid_id_front": make_uploaded_image("valid-front.jpg"),
            "valid_id_back": make_uploaded_image("valid-back.jpg"),
            "drivers_license_front": make_uploaded_image("license-front.jpg"),
            "drivers_license_back": make_uploaded_image("license-back.jpg"),
        }

    def test_book_car_seeds_session_and_renders_booking_page(self):
        response = self.start_booking_flow()

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Booking Details")
        session = self.client.session
        self.assertEqual(session["selected_car"]["id"], self.car.id)
        self.assertNotIn("booking_details", session)
        self.assertNotIn("personal_info", session)

    def test_step_one_rejects_today_pickup(self):
        self.start_booking_flow()

        response = self.client.post(
            reverse("booking_step_1", kwargs={"car_id": self.car.id}),
            {
                "pickup_date": timezone.localdate().isoformat(),
                "return_date": (timezone.localdate() + timedelta(days=2)).isoformat(),
                "pickup_time": "10:00",
                "pickup_location": self.location.name,
                "payment_method": Booking.PaymentMethod.ONLINE_PAYMENT,
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Booking Details")
        messages = [message.message for message in get_messages(response.wsgi_request)]
        self.assertIn("Bookings must be made at least 1 day in advance.", messages)
        self.assertNotIn("booking_details", self.client.session)

    def test_step_one_unverified_user_goes_to_step_two(self):
        self.start_booking_flow()

        response = self.post_step_one()

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Personal Information")
        session = self.client.session
        self.assertEqual(
            session["booking_details"]["pickup_date"], self.pickup_date.isoformat()
        )
        self.assertFalse(session["booking_details"]["is_advance_booking"])
        self.assertNotIn("personal_info", session)

    def test_step_one_verified_user_skips_to_summary(self):
        self.user.profile.status = Profile.Status.VERIFIED
        self.user.profile.fb_username = "juan.verified"
        self.user.profile.phone = "09171234567"
        self.user.profile.save()
        self.start_booking_flow()

        response = self.post_step_one()

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Review Your Booking")
        self.assertEqual(
            self.client.session["personal_info"]["fb_username"], "juan.verified"
        )

    def test_step_two_normalizes_phone_and_renders_summary(self):
        self.start_booking_flow()
        self.post_step_one()

        response = self.client.post(
            reverse("booking_step_2"),
            {
                "first_name": "Juan",
                "last_name": "Dela Cruz",
                "fb_username": "juan.delacruz",
                "phone": "+639171234567",
            },
            HTTP_HX_REQUEST="true",
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Review Your Booking")
        session = self.client.session
        self.assertEqual(session["personal_info"]["phone"], "09171234567")
        self.assertEqual(session["booking_details"]["number_of_days"], 2)

    def test_submit_booking_standard_creates_booking_and_clears_session(self):
        self.client.force_login(self.user)
        self.seed_submit_session()

        response = self.client.post(
            reverse("submit_booking", kwargs={"car_id": self.car.id}),
            self.upload_payload(),
        )

        self.assertRedirects(response, reverse("booking_list"))
        booking = Booking.objects.latest("id")
        self.instance.refresh_from_db()

        self.assertEqual(booking.status, Booking.Status.PENDING)
        self.assertEqual(booking.car_instance, self.instance)
        self.assertEqual(self.instance.status, CarInstance.Status.BOOKED)
        self.assertEqual(Notification.objects.filter(user=self.admin).count(), 1)
        self.assertNotIn("booking_details", self.client.session)
        self.assertNotIn("personal_info", self.client.session)
        self.assertNotIn("selected_car", self.client.session)

    def test_submit_booking_advance_creates_pending_confirmation_and_audit_trail(self):
        self.client.force_login(self.user)
        self.seed_submit_session(is_advance_booking=True)
        self.instance.status = CarInstance.Status.IN_USE
        self.instance.save(update_fields=["status"])
        Booking.objects.create(
            user=self.other_user,
            car=self.car,
            car_instance=self.instance,
            pickup_date=timezone.localdate(),
            return_date=self.pickup_date - timedelta(days=2),
            pickup_time=time(10, 0),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.ONLINE_PAYMENT,
            daily_rate=self.car.price,
            number_of_days=1,
            status=Booking.Status.PAID,
        )

        response = self.client.post(
            reverse("submit_booking", kwargs={"car_id": self.car.id}),
            self.upload_payload(),
        )

        self.assertRedirects(response, reverse("booking_list"))
        booking = Booking.objects.latest("id")
        self.assertEqual(booking.status, Booking.Status.PENDING_CONFIRMATION)
        self.assertEqual(booking.blocks_car_instance, self.instance)
        self.assertTrue(AdvanceBookingRequest.objects.filter(booking=booking).exists())

    def test_get_occupied_dates_returns_blocked_pickup_date(self):
        Booking.objects.create(
            user=self.other_user,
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

        response = self.client.get(
            reverse("get_occupied_dates", kwargs={"car_id": self.car.id})
        )

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["success"])
        self.assertIn(self.pickup_date.isoformat(), payload["blocked_dates"])

    def test_direct_intake_posts_block_unverified_repeat_and_penalized_customers(self):
        # 1. Unverified repeat customer (has COMPLETED booking, profile still UNVERIFIED)
        Booking.objects.create(
            user=self.user,
            car=self.car,
            pickup_date=timezone.localdate() - timedelta(days=5),
            return_date=timezone.localdate() - timedelta(days=3),
            pickup_time=time(10, 0),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.ONLINE_PAYMENT,
            daily_rate=self.car.price,
            number_of_days=2,
            status=Booking.Status.COMPLETED,
        )
        # Ensure profile remains UNVERIFIED (bypassing any completion signal)
        self.user.profile.status = Profile.Status.UNVERIFIED
        self.user.profile.save(update_fields=["status"])
        self.client.force_login(self.user)
        self.seed_submit_session()

        r1 = self.post_step_one()
        self.assertRedirects(r1, reverse("booking_list"))

        r2 = self.client.post(
            reverse("booking_step_2"),
            {
                "first_name": "Juan",
                "last_name": "Dela Cruz",
                "fb_username": "juan.delacruz",
                "phone": "09171234567",
            },
        )
        self.assertRedirects(r2, reverse("booking_list"))

        r3 = self.client.post(
            reverse("submit_booking", kwargs={"car_id": self.car.id}),
            self.upload_payload(),
        )
        self.assertRedirects(r3, reverse("booking_list"))
        self.assertEqual(Booking.objects.filter(user=self.user).count(), 1)

        # 2. Penalized customer (even if verified) is blocked across all intake POSTs
        CarInstance.objects.create(
            car=self.car,
            plate_number="XYZ9876",
            mileage=10000,
            status=CarInstance.Status.AVAILABLE,
        )
        self.user.profile.status = Profile.Status.VERIFIED
        self.user.profile.save(update_fields=["status"])
        Booking.objects.create(
            user=self.user,
            car=self.car,
            pickup_date=timezone.localdate() - timedelta(days=2),
            return_date=timezone.localdate() - timedelta(days=1),
            pickup_time=time(10, 0),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.ONLINE_PAYMENT,
            daily_rate=self.car.price,
            number_of_days=1,
            status=Booking.Status.PENALTY,
        )
        self.assertRedirects(self.post_step_one(), reverse("booking_list"))
        self.assertRedirects(
            self.client.post(
                reverse("submit_booking", kwargs={"car_id": self.car.id}),
                self.upload_payload(),
            ),
            reverse("booking_list"),
        )
        self.assertEqual(Booking.objects.filter(user=self.user).count(), 2)

    def test_submit_booking_rejects_session_selected_car_mismatch(self):
        other_car = Car.objects.create(
            name="Honda Civic",
            brand=Car.Brand.HONDA,
            category=Car.Category.SEDAN,
            fuel_type=Car.FuelType.GASOLINE,
            transmission=Car.Transmission.AUTOMATIC,
            mileage=5000,
            seats=5,
            price=Decimal("3000.00"),
        )
        CarInstance.objects.create(
            car=other_car,
            plate_number="OTH999",
            mileage=5000,
            status=CarInstance.Status.AVAILABLE,
        )
        self.client.force_login(self.user)
        self.seed_submit_session()

        resp = self.client.post(
            reverse("submit_booking", kwargs={"car_id": other_car.id}),
            self.upload_payload(),
        )
        self.assertRedirects(resp, reverse("home"))
        self.assertFalse(Booking.objects.filter(user=self.user).exists())

    def test_submit_booking_unexpected_error_hides_raw_exception_text(self):
        from unittest.mock import patch

        self.client.force_login(self.user)
        self.seed_submit_session()

        with patch(
            "apps.bookings.services.intake_service.Booking.objects.create",
            side_effect=RuntimeError("RAW_SQL_INTERNAL_SECRET"),
        ):
            resp = self.client.post(
                reverse("submit_booking", kwargs={"car_id": self.car.id}),
                self.upload_payload(),
            )
        self.assertRedirects(resp, reverse("home"))
        msgs = [m.message for m in get_messages(resp.wsgi_request)]
        self.assertTrue(msgs)
        self.assertFalse(any("RAW_SQL_INTERNAL_SECRET" in m for m in msgs))


@override_settings(MEDIA_ROOT=TEST_MEDIA_ROOT, STORAGES=TEST_STORAGES)
class IdentityDocumentUploadTransactionTests(
    __import__("django.test", fromlist=["TransactionTestCase"]).TransactionTestCase
):
    def setUp(self):
        self.user = User.objects.create_user(
            username="upload_tx@example.com",
            email="upload_tx@example.com",
            password="pass",
            first_name="Upload",
            last_name="Tester",
        )
        self.location = PickupLocation.objects.create(
            name="Upload Office", latitude=14.5995, longitude=120.9842
        )
        self.car = Car.objects.create(
            name="Upload Vios",
            brand=Car.Brand.TOYOTA,
            category=Car.Category.SEDAN,
            fuel_type=Car.FuelType.GASOLINE,
            transmission=Car.Transmission.AUTOMATIC,
            mileage=10000,
            seats=5,
            price=Decimal("2500.00"),
        )
        self.instance = CarInstance.objects.create(
            car=self.car,
            plate_number="UPL-001",
            mileage=10000,
            status=CarInstance.Status.AVAILABLE,
        )
        self.pickup_date = timezone.localdate() + timedelta(days=3)
        self.return_date = self.pickup_date + timedelta(days=2)

    def test_identity_documents_upload_outside_atomic_transaction(self):
        from unittest.mock import patch

        from django.db import connection

        self.client.force_login(self.user)
        session = self.client.session
        session["selected_car"] = {"id": self.car.id}
        session["booking_details"] = {
            "pickup_date": self.pickup_date.isoformat(),
            "return_date": self.return_date.isoformat(),
            "pickup_time": "10:00 AM",
            "pickup_time_24hr": "10:00",
            "pickup_location": self.location.name,
            "payment_method": Booking.PaymentMethod.ONLINE_PAYMENT,
            "with_driver": False,
            "is_advance_booking": False,
        }
        session["personal_info"] = {
            "first_name": "Upload",
            "last_name": "Tester",
            "fb_username": "upload.tester",
            "phone": "09171234567",
        }
        session.save()

        storage = Profile._meta.get_field("valid_id_front").storage
        original_save = storage.save
        atomic_states = []

        def tracked_save(name, content, *args, **kwargs):
            atomic_states.append(connection.in_atomic_block)
            return original_save(name, content, *args, **kwargs)

        with patch.object(storage, "save", side_effect=tracked_save):
            resp = self.client.post(
                reverse("submit_booking", kwargs={"car_id": self.car.id}),
                {
                    "valid_id_front": make_uploaded_image("id-f.jpg"),
                    "valid_id_back": make_uploaded_image("id-b.jpg"),
                    "drivers_license_front": make_uploaded_image("dl-f.jpg"),
                    "drivers_license_back": make_uploaded_image("dl-b.jpg"),
                },
            )

        self.assertRedirects(resp, reverse("booking_list"), fetch_redirect_response=False)
        self.assertEqual(len(atomic_states), 4)
        self.assertTrue(all(in_tx is False for in_tx in atomic_states))
        profile = Profile.objects.get(user=self.user)
        self.assertTrue(bool(profile.valid_id_front.name))
        self.assertTrue(bool(profile.drivers_license_back.name))
