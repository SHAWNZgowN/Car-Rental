import hashlib
import hmac
import json
import time
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import connection
from django.test import Client, TestCase, TransactionTestCase, override_settings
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

    def test_assignment_failure_does_not_issue_receipt_or_leave_auto_cancellable_and_never_falsely_confirms(
        self,
    ):
        from apps.bookings.services.cancellations import (
            check_and_cancel_expired_bookings,
        )
        from apps.bookings.services.paymongo_service import booking_payment_service

        # Make the only instance unavailable so assignment fails
        self.instance.status = CarInstance.Status.MAINTENANCE
        self.instance.save(update_fields=["status"])

        booking, payment = self._create_booking_with_payment("pi_no_car_1")
        expected_centavos = int((booking.grand_total * 100).to_integral_value())
        payload = self._paid_payload("evt_no_car_1", "pi_no_car_1", amount=expected_centavos)
        sig = self._generate_signature(json.dumps(payload).encode("utf-8"))

        resp = self._post_webhook(payload, sig)
        self.assertEqual(resp.status_code, 200)

        booking.refresh_from_db()
        payment.refresh_from_db()
        self.assertEqual(booking.status, Booking.Status.PAID)
        self.assertIsNone(booking.car_instance_id)
        self.assertIsNone(payment.receipt_number)
        self.assertTrue(
            Notification.objects.filter(
                user=self.staff,
                notification_type=Notification.NotificationType.PAYMENT_FAILED,
                related_booking_id=booking.id,
            ).exists()
        )

        # Must NOT be auto-cancelled as an expired APPROVED booking
        with patch(
            "django.utils.timezone.now",
            return_value=timezone.now() + timedelta(days=2),
        ):
            self.assertEqual(check_and_cancel_expired_bookings(), 0)
        booking.refresh_from_db()
        self.assertEqual(booking.status, Booking.Status.PAID)

        # Subsequent fulfillment call must NEVER falsely confirm while car_instance is unassigned
        ok, _msg, result = booking_payment_service.fulfill_booking_payment(
            "pi_no_car_1",
            status="succeeded",
            amount=expected_centavos,
            currency="PHP",
            verify_amount=True,
        )
        self.assertFalse(ok)
        self.assertTrue(result.get("assignment_failed"))

    def test_webhook_expired_and_conflicting_extensions_persist_status_dedup_and_return_200(
        self,
    ):
        self.instance.status = CarInstance.Status.IN_USE
        self.instance.save(update_fields=["status"])
        booking, _ = self._create_booking_with_payment(
            "pi_ext_base", status=Booking.Status.PAID, assign_instance=True
        )
        original_return = booking.return_date

        # 1. Expired extension reservation -> persists CANCELLED + dedup + alerts staff + HTTP 200
        expired_ext = BookingExtension.objects.create(
            booking=booking,
            previous_return_date=booking.return_date,
            new_return_date=booking.return_date + timedelta(days=2),
            number_of_days=2,
            subtotal=Decimal("4000.00"),
            convenience_fee=Decimal("104.00"),
            total=Decimal("4104.00"),
            status=BookingExtension.Status.RESERVED,
            reserved_until=timezone.now() - timedelta(minutes=5),
            payment_intent_id="pi_ext_expired",
        )
        p_exp = self._paid_payload("evt_ext_expired", "pi_ext_expired", amount=410400)
        sig_exp = self._generate_signature(json.dumps(p_exp).encode("utf-8"))
        self.assertEqual(self._post_webhook(p_exp, sig_exp).status_code, 200)

        expired_ext.refresh_from_db()
        self.assertEqual(expired_ext.status, BookingExtension.Status.CANCELLED)
        self.assertTrue(PayMongoWebhookEvent.objects.filter(event_id="evt_ext_expired").exists())
        self.assertTrue(
            Notification.objects.filter(
                user=self.staff,
                notification_type=Notification.NotificationType.PAYMENT_FAILED,
                related_booking_id=booking.id,
            ).exists()
        )

        # 2. Conflicting extension -> persists FAILED + dedup + alerts staff + HTTP 200
        other_user = User.objects.create_user(username="other_ext_wh", password="pass")
        Booking.objects.create(
            user=other_user,
            car=self.car,
            blocks_car_instance=self.instance,
            pickup_date=booking.return_date + timedelta(days=1),
            return_date=booking.return_date + timedelta(days=4),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.ONLINE_PAYMENT,
            daily_rate=Decimal("2000.00"),
            number_of_days=3,
            status=Booking.Status.PENDING_CONFIRMATION,
        )
        conflict_ext = BookingExtension.objects.create(
            booking=booking,
            previous_return_date=booking.return_date,
            new_return_date=booking.return_date + timedelta(days=2),
            number_of_days=2,
            subtotal=Decimal("4000.00"),
            convenience_fee=Decimal("104.00"),
            total=Decimal("4104.00"),
            status=BookingExtension.Status.RESERVED,
            reserved_until=timezone.now() + timedelta(minutes=15),
            payment_intent_id="pi_ext_conflict",
        )
        p_conf = self._paid_payload("evt_ext_conflict", "pi_ext_conflict", amount=410400)
        sig_conf = self._generate_signature(json.dumps(p_conf).encode("utf-8"))
        self.assertEqual(self._post_webhook(p_conf, sig_conf).status_code, 200)

        conflict_ext.refresh_from_db()
        booking.refresh_from_db()
        self.assertEqual(conflict_ext.status, BookingExtension.Status.FAILED)
        self.assertEqual(booking.return_date, original_return)
        self.assertTrue(PayMongoWebhookEvent.objects.filter(event_id="evt_ext_conflict").exists())

    @patch("apps.bookings.services.paymongo_service.paymongo.retrieve_payment_intent")
    @patch("apps.bookings.services.paymongo_service.paymongo.create_payment_intent")
    def test_intent_reuse_prevents_orphaned_webhooks_for_booking_and_extension(
        self, mock_create, mock_retrieve
    ):
        self.client.force_login(self.customer)
        booking = Booking.objects.create(
            user=self.customer,
            car=self.car,
            pickup_date=timezone.localdate() + timedelta(days=1),
            return_date=timezone.localdate() + timedelta(days=3),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.ONLINE_PAYMENT,
            daily_rate=Decimal("2000.00"),
            number_of_days=2,
            status=Booking.Status.APPROVED,
        )
        expected_centavos = int((booking.grand_total * 100).to_integral_value())
        mock_create.return_value = {
            "id": "pi_reuse_booking_1",
            "client_key": "ck_reuse_1",
            "status": "awaiting_payment_method",
            "amount": expected_centavos,
            "currency": "PHP",
            "next_action": None,
        }
        mock_retrieve.return_value = {
            "id": "pi_reuse_booking_1",
            "client_key": "ck_reuse_1",
            "status": "awaiting_payment_method",
            "amount": expected_centavos,
            "currency": "PHP",
            "next_action": None,
        }

        r1 = self.client.post(reverse("create_payment_intent", args=[booking.id]))
        r2 = self.client.post(reverse("create_payment_intent", args=[booking.id]))
        self.assertEqual(r1.status_code, 200)
        self.assertEqual(r2.status_code, 200)
        self.assertEqual(r1.json()["payment_intent_id"], "pi_reuse_booking_1")
        self.assertEqual(r2.json()["payment_intent_id"], "pi_reuse_booking_1")
        self.assertEqual(mock_create.call_count, 1)

        # Webhook for the original intent still matches and fulfills the booking
        payload = self._paid_payload("evt_reuse_b1", "pi_reuse_booking_1", amount=expected_centavos)
        sig = self._generate_signature(json.dumps(payload).encode("utf-8"))
        self.assertEqual(self._post_webhook(payload, sig).status_code, 200)
        booking.refresh_from_db()
        self.assertEqual(booking.status, Booking.Status.PAID)

        # Extension intent reuse
        self.instance.status = CarInstance.Status.IN_USE
        self.instance.save(update_fields=["status"])
        ext = BookingExtension.objects.create(
            booking=booking,
            previous_return_date=booking.return_date,
            new_return_date=booking.return_date + timedelta(days=1),
            number_of_days=1,
            subtotal=Decimal("2000.00"),
            convenience_fee=Decimal("52.00"),
            total=Decimal("2052.00"),
            status=BookingExtension.Status.RESERVED,
            reserved_until=timezone.now() + timedelta(minutes=15),
        )
        mock_create.reset_mock()
        mock_create.return_value = {
            "id": "pi_reuse_ext_1",
            "client_key": "ck_ext_1",
            "status": "awaiting_payment_method",
            "amount": 205200,
            "currency": "PHP",
            "next_action": None,
        }
        mock_retrieve.return_value = mock_create.return_value

        re1 = self.client.post(reverse("create_extension_payment_intent", args=[ext.id]))
        re2 = self.client.post(reverse("create_extension_payment_intent", args=[ext.id]))
        self.assertEqual(re1.status_code, 200)
        self.assertEqual(re2.status_code, 200)
        self.assertEqual(re2.json()["payment_intent_id"], "pi_reuse_ext_1")
        self.assertEqual(mock_create.call_count, 1)

        ext_payload = self._paid_payload("evt_reuse_ext_1", "pi_reuse_ext_1", amount=205200)
        ext_sig = self._generate_signature(json.dumps(ext_payload).encode("utf-8"))
        self.assertEqual(self._post_webhook(ext_payload, ext_sig).status_code, 200)
        ext.refresh_from_db()
        self.assertEqual(ext.status, BookingExtension.Status.PAID)


@override_settings(
    PAYMONGO_WEBHOOK_SECRET="whsec_attach_race_secret",
    PAYMONGO_SECRET_KEY="sk_test_attach_race_key",
)
class PaymentMethodAttachmentRaceTests(TransactionTestCase):
    """End-to-end PostgreSQL HTTP tests for payment-method attach vs payment.paid race."""

    def setUp(self):
        self.customer = User.objects.create_user(
            username="attach_race_customer",
            email="attach_race@example.com",
            password="pass",
        )
        self.location = PickupLocation.objects.create(
            name="Race Hub", latitude=14.5, longitude=121.0
        )
        self.car = Car.objects.create(
            name="Vios Race",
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
            plate_number="RACE-1001",
            mileage=10000,
            status=CarInstance.Status.AVAILABLE,
        )
        self.client = Client()
        self.client.force_login(self.customer)

    def _create_booking_and_payment(
        self,
        intent_id: str,
        *,
        booking_status: str = Booking.Status.APPROVED,
        payment_status: str = Payment.PaymentStatus.AWAITING_PAYMENT_METHOD,
        payment_method_id: str | None = None,
    ) -> tuple[Booking, Payment]:
        today = timezone.localdate()
        booking = Booking.objects.create(
            user=self.customer,
            car=self.car,
            pickup_date=today + timedelta(days=1),
            return_date=today + timedelta(days=3),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.ONLINE_PAYMENT,
            daily_rate=Decimal("2000.00"),
            number_of_days=2,
            total_price=Decimal("4000.00"),
            grand_total=Decimal("4000.00"),
            status=booking_status,
        )
        payment = Payment.objects.create(
            booking=booking,
            payment_intent_id=intent_id,
            payment_method_id=payment_method_id,
            status=payment_status,
            amount=booking.grand_total,
        )
        return booking, payment

    def _sign_webhook(self, payload_bytes: bytes) -> str:
        ts = str(int(time.time()))
        body = f"{ts}.{payload_bytes.decode('utf-8')}"
        sig = hmac.new(
            settings.PAYMONGO_WEBHOOK_SECRET.encode("utf-8"),
            body.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        return f"t={ts},te={sig}"

    @patch("apps.bookings.services.paymongo_service.paymongo.attach_payment_method")
    def test_in_flight_attach_does_not_regress_webhook_paid_status(self, mock_attach):
        from django.test.utils import CaptureQueriesContext

        for idx, gateway_status in enumerate(("processing", "awaiting_next_action"), start=1):
            with self.subTest(gateway_status=gateway_status):
                CarInstance.objects.get_or_create(
                    car=self.car,
                    plate_number=f"RACE-100{idx}",
                    defaults={"mileage": 10000, "status": CarInstance.Status.AVAILABLE},
                )
                pi_id = f"pi_attach_race_{idx}"
                pm_id = f"pm_attach_race_{idx}"
                booking, payment = self._create_booking_and_payment(pi_id)
                expected_centavos = int((booking.grand_total * 100).to_integral_value())

                def _gateway_attach_with_concurrent_webhook(
                    *,
                    payment_intent_id,
                    payment_method_id,
                    return_url=None,
                    _idx=idx,
                    _pi_id=pi_id,
                    _status=gateway_status,
                    _amount=expected_centavos,
                ):
                    self.assertFalse(connection.in_atomic_block)
                    payload = {
                        "data": {
                            "id": f"evt_attach_race_{_idx}",
                            "attributes": {
                                "type": "payment.paid",
                                "data": {
                                    "attributes": {
                                        "payment_intent_id": _pi_id,
                                        "status": "paid",
                                        "amount": _amount,
                                        "currency": "PHP",
                                    }
                                },
                            },
                        }
                    }
                    payload_bytes = json.dumps(payload).encode("utf-8")
                    wh_resp = Client().post(
                        reverse("paymongo_webhook"),
                        data=payload_bytes,
                        content_type="application/json",
                        HTTP_PAYMONGO_SIGNATURE=self._sign_webhook(payload_bytes),
                    )
                    self.assertEqual(wh_resp.status_code, 200)
                    return {
                        "id": payment_intent_id,
                        "status": _status,
                        "next_action": {"redirect": {"url": "https://paymongo.test/next"}},
                    }

                mock_attach.side_effect = _gateway_attach_with_concurrent_webhook

                with CaptureQueriesContext(connection) as queries:
                    response = self.client.post(
                        reverse("attach_payment_method"),
                        data=json.dumps({"payment_intent_id": pi_id, "payment_method_id": pm_id}),
                        content_type="application/json",
                    )

                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["status"], gateway_status)
                self.assertEqual(
                    response.json()["next_action"],
                    {"redirect": {"url": "https://paymongo.test/next"}},
                )

                payment.refresh_from_db()
                booking.refresh_from_db()
                self.assertEqual(payment.status, Payment.PaymentStatus.SUCCEEDED)
                self.assertEqual(payment.payment_method_id, pm_id)
                self.assertEqual(booking.status, Booking.Status.PAID)

                # Verify canonical Booking -> Payment lock order in the attach transaction
                for_update_sqls = [q["sql"] for q in queries if "FOR UPDATE" in q["sql"]]
                # Last two FOR UPDATE locks belong to attach_payment_method's atomic block
                self.assertGreaterEqual(len(for_update_sqls), 2)
                self.assertIn("bookings_booking", for_update_sqls[-2])
                self.assertIn("bookings_payment", for_update_sqls[-1])

    @patch("apps.bookings.services.paymongo_service.paymongo.attach_payment_method")
    def test_non_terminal_attach_updates_payment_and_completed_booking_preserves_status(
        self, mock_attach
    ):
        # 1. Normal non-terminal attach updates Payment status and method ID
        booking, payment = self._create_booking_and_payment("pi_attach_normal_1")

        def _normal_attach(*, payment_intent_id, payment_method_id, return_url=None):
            self.assertFalse(connection.in_atomic_block)
            return {
                "id": payment_intent_id,
                "status": "awaiting_next_action",
                "next_action": {"redirect": {"url": "https://paymongo.test/auth"}},
            }

        mock_attach.side_effect = _normal_attach
        response = self.client.post(
            reverse("attach_payment_method"),
            data=json.dumps(
                {"payment_intent_id": "pi_attach_normal_1", "payment_method_id": "pm_normal_1"}
            ),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "awaiting_next_action")
        payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.PaymentStatus.AWAITING_NEXT_ACTION)
        self.assertEqual(payment.payment_method_id, "pm_normal_1")

        # 2. Completed booking preserves Payment.status and existing payment_method_id
        completed_booking, completed_payment = self._create_booking_and_payment(
            "pi_attach_completed_1",
            booking_status=Booking.Status.COMPLETED,
            payment_status=Payment.PaymentStatus.PENDING,
            payment_method_id="pm_existing_1",
        )
        mock_attach.side_effect = lambda **kw: {
            "id": kw["payment_intent_id"],
            "status": "processing",
            "next_action": None,
        }
        response2 = self.client.post(
            reverse("attach_payment_method"),
            data=json.dumps(
                {
                    "payment_intent_id": "pi_attach_completed_1",
                    "payment_method_id": "pm_new_ignored",
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(response2.status_code, 200)
        self.assertEqual(response2.json()["status"], "processing")
        completed_payment.refresh_from_db()
        self.assertEqual(completed_payment.status, Payment.PaymentStatus.PENDING)
        self.assertEqual(completed_payment.payment_method_id, "pm_existing_1")


@override_settings(
    PAYMONGO_WEBHOOK_SECRET="whsec_redirect_alert_secret",
    PAYMONGO_SECRET_KEY="sk_test_redirect_alert_key",
)
class RedirectPaymentRefundAlertTests(TransactionTestCase):
    """End-to-end PostgreSQL HTTP tests for redirect rejection refund alerts and deduplication."""

    def setUp(self):
        self.staff = User.objects.create_user(
            username="staff_redirect_alert",
            email="staff_ra@example.com",
            password="pass",
            is_staff=True,
        )
        self.staff_two = User.objects.create_user(
            username="staff_redirect_alert_2",
            email="staff_ra2@example.com",
            password="pass",
            is_staff=True,
        )
        self.customer = User.objects.create_user(
            username="cust_redirect_alert",
            email="cust_ra@example.com",
            password="pass",
        )
        self.location = PickupLocation.objects.create(
            name="Alert Hub", latitude=14.5, longitude=121.0
        )
        self.car = Car.objects.create(
            name="Vios Alert",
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
            plate_number="ALRT-1001",
            mileage=10000,
            status=CarInstance.Status.AVAILABLE,
        )
        self.client = Client()
        self.client.force_login(self.customer)

    def _create_booking_with_payment(
        self,
        intent_id: str,
        *,
        booking_status: str,
        payment_status: str = Payment.PaymentStatus.PENDING,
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
            status=booking_status,
        )
        payment = Payment.objects.create(
            booking=booking,
            payment_intent_id=intent_id,
            status=payment_status,
            amount=booking.grand_total,
        )
        return booking, payment

    def _post_paid_webhook(self, event_id: str, intent_id: str, amount: int):
        payload = {
            "data": {
                "id": event_id,
                "attributes": {
                    "type": "payment.paid",
                    "data": {
                        "attributes": {
                            "payment_intent_id": intent_id,
                            "status": "paid",
                            "amount": amount,
                            "currency": "PHP",
                        }
                    },
                },
            }
        }
        payload_bytes = json.dumps(payload).encode("utf-8")
        ts = str(int(time.time()))
        sig = hmac.new(
            settings.PAYMONGO_WEBHOOK_SECRET.encode("utf-8"),
            f"{ts}.{payload_bytes.decode('utf-8')}".encode(),
            hashlib.sha256,
        ).hexdigest()
        return Client().post(
            reverse("paymongo_webhook"),
            data=payload_bytes,
            content_type="application/json",
            HTTP_PAYMONGO_SIGNATURE=f"t={ts},te={sig}",
        )

    @patch("apps.bookings.services.paymongo_service.paymongo.retrieve_payment_intent")
    def test_redirect_rejection_alerts_staff_and_deduplicates_with_webhook(
        self, mock_retrieve
    ):
        for booking_status, pi_id, evt_id in [
            (Booking.Status.DECLINED, "pi_redir_declined", "evt_redir_declined"),
            (Booking.Status.CANCELED, "pi_redir_canceled", "evt_redir_canceled"),
        ]:
            with self.subTest(booking_status=booking_status):
                booking, _payment = self._create_booking_with_payment(
                    pi_id, booking_status=booking_status
                )
                expected_centavos = int((booking.grand_total * 100).to_integral_value())
                mock_retrieve.return_value = {
                    "id": pi_id,
                    "status": "succeeded",
                    "amount": expected_centavos,
                    "currency": "PHP",
                }

                # 1. Redirect confirmation rejects fulfillment and alerts staff once per staff user
                resp = self.client.get(
                    f"{reverse('payment_confirmation')}?payment_intent_id={pi_id}"
                )
                self.assertEqual(resp.status_code, 200)
                self.assertTemplateUsed(resp, "bookings/partials/payment_failed.html")
                self.assertContains(resp, "Booking is not in a payable state.")

                booking.refresh_from_db()
                self.assertEqual(booking.status, booking_status)
                self.assertIsNone(booking.car_instance_id)

                alerts = Notification.objects.filter(
                    audience=Notification.Audience.STAFF,
                    notification_type=Notification.NotificationType.PAYMENT_FAILED,
                    related_booking_id=booking.id,
                    priority=2,
                )
                self.assertEqual(alerts.count(), 2)
                self.assertEqual(alerts.filter(user=self.staff).count(), 1)
                self.assertEqual(alerts.filter(user=self.staff_two).count(), 1)

                # 2. Subsequent payment.paid webhook and repeat redirect do not create duplicate alerts
                wh_resp = self._post_paid_webhook(evt_id, pi_id, expected_centavos)
                self.assertEqual(wh_resp.status_code, 200)
                resp2 = self.client.get(
                    f"{reverse('payment_confirmation')}?payment_intent_id={pi_id}"
                )
                self.assertEqual(resp2.status_code, 200)
                self.assertEqual(alerts.count(), 2)

    @patch("apps.bookings.services.paymongo_service.paymongo.retrieve_payment_intent")
    def test_webhook_then_redirect_produces_single_staff_refund_alert(
        self, mock_retrieve
    ):
        booking, _payment = self._create_booking_with_payment(
            "pi_wh_then_redir", booking_status=Booking.Status.DECLINED
        )
        expected_centavos = int((booking.grand_total * 100).to_integral_value())
        mock_retrieve.return_value = {
            "id": "pi_wh_then_redir",
            "status": "succeeded",
            "amount": expected_centavos,
            "currency": "PHP",
        }

        wh_resp = self._post_paid_webhook(
            "evt_wh_then_redir", "pi_wh_then_redir", expected_centavos
        )
        self.assertEqual(wh_resp.status_code, 200)

        redir_resp = self.client.get(
            f"{reverse('payment_confirmation')}?payment_intent_id=pi_wh_then_redir"
        )
        self.assertEqual(redir_resp.status_code, 200)
        self.assertContains(redir_resp, "Booking is not in a payable state.")

        booking.refresh_from_db()
        self.assertEqual(booking.status, Booking.Status.DECLINED)
        alerts = Notification.objects.filter(
            audience=Notification.Audience.STAFF,
            notification_type=Notification.NotificationType.PAYMENT_FAILED,
            related_booking_id=booking.id,
        )
        self.assertEqual(alerts.filter(user=self.staff).count(), 1)
        self.assertEqual(alerts.filter(user=self.staff_two).count(), 1)

    @patch("apps.bookings.services.paymongo_service.paymongo.retrieve_payment_intent")
    def test_already_paid_assigned_booking_succeeds_idempotently_without_refund_alerts(
        self, mock_retrieve
    ):
        booking, payment = self._create_booking_with_payment(
            "pi_already_paid_idemp",
            booking_status=Booking.Status.PAID,
            payment_status=Payment.PaymentStatus.SUCCEEDED,
            assign_instance=True,
        )
        expected_centavos = int((booking.grand_total * 100).to_integral_value())

        for _ in range(2):
            resp = self.client.get(
                f"{reverse('payment_confirmation')}?payment_intent_id=pi_already_paid_idemp"
            )
            self.assertEqual(resp.status_code, 200)
            self.assertTemplateUsed(resp, "bookings/partials/payment_success.html")
        mock_retrieve.assert_not_called()

        # Duplicate payment.paid webhook with a new event_id also succeeds without false refund alerts
        wh_resp = self._post_paid_webhook(
            "evt_already_paid_dup", "pi_already_paid_idemp", expected_centavos
        )
        self.assertEqual(wh_resp.status_code, 200)

        booking.refresh_from_db()
        payment.refresh_from_db()
        self.assertEqual(booking.status, Booking.Status.PAID)
        self.assertEqual(booking.car_instance_id, self.instance.id)
        self.assertEqual(payment.status, Payment.PaymentStatus.SUCCEEDED)
        self.assertEqual(
            Notification.objects.filter(
                notification_type=Notification.NotificationType.PAYMENT_FAILED,
                related_booking_id=booking.id,
            ).count(),
            0,
        )
