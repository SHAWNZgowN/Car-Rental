import hashlib
import hmac
import json
import time
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.admin_panel.models import Notification
from apps.bookings.models import Booking, Payment, PickupLocation
from apps.rentals.models import Car, CarInstance

User = get_user_model()


@override_settings(PAYMONGO_WEBHOOK_SECRET="whsec_e2e_test_secret_xyz")
class PayMongoWebhookSimulationTests(TestCase):
    """End-to-end verification of PayMongo webhook event processing and status transitions."""

    def setUp(self):
        self.staff = User.objects.create_user(
            username="staff_webhook_user",
            email="staff_wh@example.com",
            password="pass",
            is_staff=True,
        )

        self.customer = User.objects.create_user(
            username="customer_webhook_user",
            email="cust_wh@example.com",
            password="pass",
        )
        self.location = PickupLocation.objects.create(
            name="HQ Hub", latitude=14.5, longitude=121.0
        )
        self.car = Car.objects.create(
            name="Vios Test",
            brand=Car.Brand.TOYOTA,
            category=Car.Category.SEDAN,
            fuel_type=Car.FuelType.GASOLINE,
            transmission=Car.Transmission.AUTOMATIC,
            mileage=10000,
            seats=5,
            price=Decimal("2000.00"),
        )
        self.instance = CarInstance.objects.create(
            car=self.car,
            plate_number="WH-9999",
            mileage=10000,
            status=CarInstance.Status.BOOKED,
        )
        self.client = Client()

    def _create_booking_with_payment(self, intent_id: str) -> tuple[Booking, Payment]:
        today = timezone.localdate()
        booking = Booking.objects.create(
            user=self.customer,
            car=self.car,
            car_instance=self.instance,
            pickup_date=today,
            return_date=today + timedelta(days=2),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.ONLINE_PAYMENT,
            daily_rate=Decimal("2000.00"),
            number_of_days=2,
            total_price=Decimal("4000.00"),
            grand_total=Decimal("4000.00"),
            status=Booking.Status.PENDING,
        )
        payment = Payment.objects.create(
            booking=booking,
            payment_intent_id=intent_id,
            status=Payment.PaymentStatus.PENDING,
            amount=Decimal("4000.00"),
        )
        return booking, payment

    def _generate_signature(
        self, payload_bytes: bytes, secret: str | None = None
    ) -> str:
        key: str = secret or getattr(settings, "PAYMONGO_WEBHOOK_SECRET", "") or ""
        ts = str(int(time.time()))
        body = f"{ts}.{payload_bytes.decode('utf-8')}"
        sig = hmac.new(
            key.encode("utf-8"), body.encode("utf-8"), hashlib.sha256
        ).hexdigest()
        return f"t={ts},te={sig}"

    def test_payment_paid_event_updates_booking_payment_and_creates_notification(self):
        booking, payment = self._create_booking_with_payment("pi_e2e_paid_123")
        payload_data = {
            "data": {
                "id": "evt_paid_123",
                "attributes": {
                    "type": "payment.paid",
                    "data": {
                        "attributes": {
                            "payment_intent_id": "pi_e2e_paid_123",
                            "status": "paid",
                        }
                    },
                },
            }
        }
        payload_bytes = json.dumps(payload_data).encode("utf-8")
        sig = self._generate_signature(payload_bytes)

        resp = self.client.post(
            reverse("paymongo_webhook"),
            data=payload_bytes,
            content_type="application/json",
            HTTP_PAYMONGO_SIGNATURE=sig,
        )
        self.assertEqual(resp.status_code, 200)

        booking.refresh_from_db()
        payment.refresh_from_db()
        self.assertEqual(booking.status, Booking.Status.PAID)
        self.assertEqual(payment.status, Payment.PaymentStatus.SUCCEEDED)
        self.assertTrue(bool(payment.receipt_number))

        paid_notifs = Notification.objects.filter(
            user=self.staff, notification_type="booking_paid"
        )
        self.assertTrue(paid_notifs.exists())

    def test_payment_failed_event_marks_payment_failed(self):
        booking, payment = self._create_booking_with_payment("pi_e2e_failed_456")
        payload_data = {
            "data": {
                "id": "evt_failed_456",
                "attributes": {
                    "type": "payment.failed",
                    "data": {
                        "attributes": {
                            "payment_intent_id": "pi_e2e_failed_456",
                            "status": "failed",
                        }
                    },
                },
            }
        }
        payload_bytes = json.dumps(payload_data).encode("utf-8")
        sig = self._generate_signature(payload_bytes)

        resp = self.client.post(
            reverse("paymongo_webhook"),
            data=payload_bytes,
            content_type="application/json",
            HTTP_PAYMONGO_SIGNATURE=sig,
        )
        self.assertEqual(resp.status_code, 200)

        payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.PaymentStatus.FAILED)

    def test_invalid_signature_returns_401(self):
        payload_bytes = json.dumps({"data": {"id": "evt_test"}}).encode("utf-8")
        bad_sig = "t=1700000000,te=0000000000000000000000000000000000000000000000000000000000000000"

        resp = self.client.post(
            reverse("paymongo_webhook"),
            data=payload_bytes,
            content_type="application/json",
            HTTP_PAYMONGO_SIGNATURE=bad_sig,
        )
        self.assertEqual(resp.status_code, 401)
