import hashlib
import hmac
import json
import time
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.admin_panel.models import Notification
from apps.bookings.models import (
    Booking,
    BookingExtension,
    Payment,
    PayMongoWebhookEvent,
    PickupLocation,
)
from apps.rentals.models import Car, CarInstance

User = get_user_model()


@override_settings(
    PAYMONGO_WEBHOOK_SECRET="whsec_e2e_test_secret_xyz",
    PAYMONGO_SECRET_KEY="sk_test_e2e_key",
)
class PayMongoWebhookSimulationTests(TestCase):
    """End-to-end verification of PayMongo webhook hardening, replay protection, and fulfillment."""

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
            status=CarInstance.Status.AVAILABLE,
        )
        self.client = Client()

    def _create_booking_with_payment(
        self,
        intent_id: str,
        *,
        status: str = Booking.Status.APPROVED,
        assign_instance: bool = False,
    ) -> tuple[Booking, Payment]:
        today = timezone.localdate()
        booking = Booking.objects.create(
            user=self.customer,
            car=self.car,
            car_instance=self.instance if assign_instance else None,
            pickup_date=today + timedelta(days=1),
            return_date=today + timedelta(days=3),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.ONLINE_PAYMENT,
            daily_rate=Decimal("2000.00"),
            number_of_days=2,
            total_price=Decimal("4000.00"),
            grand_total=Decimal("4000.00"),
            status=status,
        )
        payment = Payment.objects.create(
            booking=booking,
            payment_intent_id=intent_id,
            status=Payment.PaymentStatus.PENDING,
            amount=booking.grand_total,
        )
        return booking, payment

    def _generate_signature(
        self,
        payload_bytes: bytes,
        secret: str | None = None,
        *,
        timestamp: int | None = None,
        mode: str = "te",
    ) -> str:
        key: str = (
            secret
            if secret is not None
            else (getattr(settings, "PAYMONGO_WEBHOOK_SECRET", "") or "")
        )
        ts = str(timestamp if timestamp is not None else int(time.time()))
        body = f"{ts}.{payload_bytes.decode('utf-8')}"
        sig = hmac.new(
            key.encode("utf-8"), body.encode("utf-8"), hashlib.sha256
        ).hexdigest()
        return f"t={ts},{mode}={sig}"

    def _post_webhook(self, payload_data: dict, signature: str):
        payload_bytes = json.dumps(payload_data).encode("utf-8")
        return self.client.post(
            reverse("paymongo_webhook"),
            data=payload_bytes,
            content_type="application/json",
            HTTP_PAYMONGO_SIGNATURE=signature,
        )

    def _paid_payload(
        self,
        event_id: str,
        intent_id: str,
        *,
        amount: int,
        currency: str = "PHP",
    ) -> dict:
        return {
            "data": {
                "id": event_id,
                "attributes": {
                    "type": "payment.paid",
                    "data": {
                        "attributes": {
                            "payment_intent_id": intent_id,
                            "status": "paid",
                            "amount": amount,
                            "currency": currency,
                        }
                    },
                },
            }
        }

    def test_payment_paid_event_updates_booking_assigns_vehicle_and_notifies(self):
        booking, payment = self._create_booking_with_payment(
            "pi_e2e_paid_123", assign_instance=False
        )
        expected_centavos = int((booking.grand_total * 100).to_integral_value())
        payload = self._paid_payload(
            "evt_paid_123", "pi_e2e_paid_123", amount=expected_centavos
        )
        sig = self._generate_signature(json.dumps(payload).encode("utf-8"))

        resp = self._post_webhook(payload, sig)
        self.assertEqual(resp.status_code, 200)

        booking.refresh_from_db()
        payment.refresh_from_db()
        self.assertEqual(booking.status, Booking.Status.PAID)
        self.assertEqual(booking.car_instance_id, self.instance.id)
        self.assertEqual(payment.status, Payment.PaymentStatus.SUCCEEDED)
        self.assertTrue(bool(payment.receipt_number))
        self.assertEqual(
            Notification.objects.filter(
                user=self.staff, notification_type="booking_paid"
            ).count(),
            1,
        )

    def test_duplicate_event_id_is_ignored_idempotently(self):
        booking, payment = self._create_booking_with_payment("pi_e2e_dup_1")
        expected_centavos = int((booking.grand_total * 100).to_integral_value())
        payload = self._paid_payload(
            "evt_dup_1", "pi_e2e_dup_1", amount=expected_centavos
        )
        sig = self._generate_signature(json.dumps(payload).encode("utf-8"))

        resp1 = self._post_webhook(payload, sig)
        resp2 = self._post_webhook(payload, sig)
        self.assertEqual(resp1.status_code, 200)
        self.assertEqual(resp2.status_code, 200)
        self.assertEqual(
            PayMongoWebhookEvent.objects.filter(event_id="evt_dup_1").count(), 1
        )
        self.assertEqual(
            Notification.objects.filter(
                user=self.staff, notification_type="booking_paid"
            ).count(),
            1,
        )

    def test_paid_webhook_rejects_amount_currency_and_status_mismatch(self):
        # Amount mismatch
        b1, p1 = self._create_booking_with_payment("pi_bad_amt")
        payload_amt = self._paid_payload("evt_bad_amt", "pi_bad_amt", amount=100)
        sig_amt = self._generate_signature(json.dumps(payload_amt).encode("utf-8"))
        self.assertEqual(self._post_webhook(payload_amt, sig_amt).status_code, 200)
        b1.refresh_from_db()
        p1.refresh_from_db()
        self.assertEqual(b1.status, Booking.Status.APPROVED)
        self.assertEqual(p1.status, Payment.PaymentStatus.PENDING)

        # Currency mismatch
        b2, p2 = self._create_booking_with_payment("pi_bad_curr")
        expected = int((b2.grand_total * 100).to_integral_value())
        payload_curr = self._paid_payload(
            "evt_bad_curr", "pi_bad_curr", amount=expected, currency="USD"
        )
        sig_curr = self._generate_signature(json.dumps(payload_curr).encode("utf-8"))
        self.assertEqual(self._post_webhook(payload_curr, sig_curr).status_code, 200)
        b2.refresh_from_db()
        self.assertEqual(b2.status, Booking.Status.APPROVED)

        # Non-payable booking status (PENDING)
        b3, p3 = self._create_booking_with_payment(
            "pi_bad_status", status=Booking.Status.PENDING
        )
        expected3 = int((b3.grand_total * 100).to_integral_value())
        payload_st = self._paid_payload("evt_bad_status", "pi_bad_status", amount=expected3)
        sig_st = self._generate_signature(json.dumps(payload_st).encode("utf-8"))
        self.assertEqual(self._post_webhook(payload_st, sig_st).status_code, 200)
        b3.refresh_from_db()
        self.assertEqual(b3.status, Booking.Status.PENDING)

    def test_payment_failed_event_marks_payment_failed(self):
        booking, payment = self._create_booking_with_payment("pi_e2e_failed_456")
        payload = {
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
        sig = self._generate_signature(json.dumps(payload).encode("utf-8"))

        resp = self._post_webhook(payload, sig)
        self.assertEqual(resp.status_code, 200)

        payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.PaymentStatus.FAILED)

    def test_delayed_failed_webhook_never_downgrades_succeeded_payment_or_paid_extension(
        self,
    ):
        booking, payment = self._create_booking_with_payment(
            "pi_already_paid", status=Booking.Status.PAID, assign_instance=True
        )
        payment.status = Payment.PaymentStatus.SUCCEEDED
        payment.save(update_fields=["status"])

        extension = BookingExtension.objects.create(
            booking=booking,
            previous_return_date=booking.return_date,
            new_return_date=booking.return_date + timedelta(days=1),
            number_of_days=1,
            subtotal=Decimal("2000.00"),
            driver_fee=Decimal("0.00"),
            convenience_fee=Decimal("52.00"),
            total=Decimal("2052.00"),
            status=BookingExtension.Status.PAID,
            reserved_until=timezone.now() + timedelta(minutes=15),
            payment_intent_id="pi_ext_paid",
        )

        for evt_id, pi_id in [("evt_late_fail_1", "pi_already_paid"), ("evt_late_fail_2", "pi_ext_paid")]:
            payload = {
                "data": {
                    "id": evt_id,
                    "attributes": {
                        "type": "payment.failed",
                        "data": {
                            "attributes": {
                                "payment_intent_id": pi_id,
                                "status": "failed",
                            }
                        },
                    },
                }
            }
            sig = self._generate_signature(json.dumps(payload).encode("utf-8"))
            self.assertEqual(self._post_webhook(payload, sig).status_code, 200)

        payment.refresh_from_db()
        extension.refresh_from_db()
        self.assertEqual(payment.status, Payment.PaymentStatus.SUCCEEDED)
        self.assertEqual(extension.status, BookingExtension.Status.PAID)

    def test_signature_rejection_missing_secret_stale_timestamp_and_live_mode(self):
        payload = {"data": {"id": "evt_sig_test", "attributes": {"type": "payment.paid"}}}
        payload_bytes = json.dumps(payload).encode("utf-8")

        # Invalid signature -> 401
        bad_sig = f"t={int(time.time())},te={'0' * 64}"
        self.assertEqual(self._post_webhook(payload, bad_sig).status_code, 401)

        # Stale timestamp (>5 min old) -> 401
        stale_sig = self._generate_signature(
            payload_bytes, timestamp=int(time.time()) - 600
        )
        self.assertEqual(self._post_webhook(payload, stale_sig).status_code, 401)

        # Missing/empty webhook secret -> 401 (fail closed)
        valid_sig = self._generate_signature(payload_bytes)
        with override_settings(PAYMONGO_WEBHOOK_SECRET=""):
            self.assertEqual(self._post_webhook(payload, valid_sig).status_code, 401)

        # Test-mode signature in live mode -> 401; live signature -> 200
        with override_settings(PAYMONGO_SECRET_KEY="sk_live_prod_key"):
            te_sig = self._generate_signature(payload_bytes, mode="te")
            self.assertEqual(self._post_webhook(payload, te_sig).status_code, 401)

            li_sig = self._generate_signature(payload_bytes, mode="li")
            self.assertEqual(self._post_webhook(payload, li_sig).status_code, 200)

    @patch(
        "apps.bookings.views.payments.handle_payment_paid",
        side_effect=RuntimeError("transient db error"),
    )
    def test_unexpected_error_returns_500_and_rolls_back_event_dedup(self, _mock_paid):
        payload = self._paid_payload("evt_err_500", "pi_err_500", amount=400000)
        sig = self._generate_signature(json.dumps(payload).encode("utf-8"))

        resp = self._post_webhook(payload, sig)
        self.assertEqual(resp.status_code, 500)
        self.assertFalse(
            PayMongoWebhookEvent.objects.filter(event_id="evt_err_500").exists()
        )
