"""HTTP view and service tests for payment security, CSRF, and receipt centavo accuracy (#15)."""

import json
import uuid
from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import Mock, patch

from django.contrib.auth.models import Group, User
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from apps.bookings.models import Booking, BookingExtension, Payment, PickupLocation
from apps.bookings.services.payment_service import BookingPaymentService
from apps.rentals.models import Car, CarInstance


class PaymentSecurityAndReceiptTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(
            username="owner", email="owner@example.com", password="pass"
        )
        self.other = User.objects.create_user(
            username="other", email="other@example.com", password="pass"
        )
        self.staff_group = Group.objects.create(name="Staff")
        self.staff = User.objects.create_user(
            username="staff",
            email="staff@example.com",
            password="pass",
            is_staff=True,
        )
        self.staff.groups.add(self.staff_group)

        self.car = Car.objects.create(
            name="Vios Test",
            brand=Car.Brand.TOYOTA,
            category=Car.Category.SEDAN,
            fuel_type=Car.FuelType.GASOLINE,
            transmission=Car.Transmission.AUTOMATIC,
            mileage=10000,
            seats=5,
            price=Decimal("1000.00"),
        )
        self.instance = CarInstance.objects.create(
            car=self.car,
            plate_number="PAY-100",
            mileage=10000,
            status=CarInstance.Status.BOOKED,
        )
        self.location = PickupLocation.objects.create(
            name="Office", latitude=14.6, longitude=121.0
        )

        today = date.today()
        self.booking = Booking.objects.create(
            user=self.owner,
            car=self.car,
            car_instance=self.instance,
            pickup_date=today + timedelta(days=1),
            return_date=today + timedelta(days=3),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.ONLINE_PAYMENT,
            daily_rate=Decimal("1000.00"),
            number_of_days=2,
            status=Booking.Status.APPROVED,
        )
        self.payment = Payment.objects.create(
            booking=self.booking,
            amount=self.booking.grand_total,
            payment_intent_id="pi_booking_1",
            status=Payment.PaymentStatus.AWAITING_PAYMENT_METHOD,
        )
        self.extension = BookingExtension.objects.create(
            booking=self.booking,
            previous_return_date=self.booking.return_date,
            new_return_date=self.booking.return_date + timedelta(days=1),
            number_of_days=1,
            subtotal=Decimal("1000.00"),
            driver_fee=Decimal("0.00"),
            convenience_fee=Decimal("26.00"),
            total=Decimal("1026.00"),
            status=BookingExtension.Status.RESERVED,
            reserved_until=timezone.now() + timedelta(minutes=15),
            payment_intent_id="pi_ext_1",
        )

    def test_unauthenticated_users_redirected_on_all_payment_endpoints(self):
        endpoints = [
            ("post", reverse("create_payment_intent", args=[self.booking.id]), {}),
            ("post", reverse("attach_payment_method"), {}),
            ("get", reverse("payment_confirmation") + "?payment_intent_id=pi_booking_1", None),
            ("post", reverse("create_extension_payment_intent", args=[self.extension.id]), {}),
            ("get", reverse("extension_payment_success") + "?payment_intent_id=pi_ext_1", None),
        ]
        for method, url, data in endpoints:
            resp = getattr(self.client, method)(url, data=data)
            self.assertEqual(resp.status_code, 302, f"Expected 302 for {url}")

    def test_non_owner_blocked_with_403_on_all_payment_endpoints(self):
        self.client.force_login(self.other)

        r1 = self.client.post(reverse("create_payment_intent", args=[self.booking.id]))
        self.assertEqual(r1.status_code, 403)

        r2 = self.client.post(
            reverse("attach_payment_method"),
            data=json.dumps(
                {"payment_intent_id": "pi_booking_1", "payment_method_id": "pm_1"}
            ),
            content_type="application/json",
        )
        self.assertEqual(r2.status_code, 403)

        r3 = self.client.get(
            reverse("payment_confirmation") + "?payment_intent_id=pi_booking_1"
        )
        self.assertEqual(r3.status_code, 403)

        r4 = self.client.post(
            reverse("create_extension_payment_intent", args=[self.extension.id])
        )
        self.assertEqual(r4.status_code, 403)

        r5 = self.client.get(
            reverse("extension_payment_success") + "?payment_intent_id=pi_ext_1"
        )
        self.assertEqual(r5.status_code, 403)

    @patch(
        "apps.bookings.views.payments.booking_payment_service.attach_payment_method",
        return_value={"status": "awaiting_next_action", "next_action": None},
    )
    def test_staff_allowed_on_payment_endpoints(self, _mock_attach):
        self.client.force_login(self.staff)
        resp = self.client.post(
            reverse("attach_payment_method"),
            data=json.dumps(
                {"payment_intent_id": "pi_booking_1", "payment_method_id": "pm_1"}
            ),
            content_type="application/json",
        )
        self.assertEqual(resp.status_code, 200)

    def test_csrf_enforced_on_user_payment_posts_but_not_webhook(self):
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.owner)

        r1 = csrf_client.post(reverse("create_payment_intent", args=[self.booking.id]))
        self.assertEqual(r1.status_code, 403)

        r2 = csrf_client.post(
            reverse("attach_payment_method"),
            data=json.dumps(
                {"payment_intent_id": "pi_booking_1", "payment_method_id": "pm_1"}
            ),
            content_type="application/json",
        )
        self.assertEqual(r2.status_code, 403)

        r3 = csrf_client.post(
            reverse("create_extension_payment_intent", args=[self.extension.id])
        )
        self.assertEqual(r3.status_code, 403)

        # PayMongo webhook remains CSRF-exempt (fails signature verification -> 401, not 403)
        r_webhook = csrf_client.post(
            reverse("paymongo_webhook"),
            data=b"{}",
            content_type="application/json",
        )
        self.assertNotEqual(r_webhook.status_code, 403)

    def test_create_payment_intent_rejects_non_approved_and_already_paid(self):
        self.client.force_login(self.owner)

        # Non-approved booking rejected
        self.booking.status = Booking.Status.PENDING
        self.booking.save(update_fields=["status"])
        resp_pending = self.client.post(
            reverse("create_payment_intent", args=[self.booking.id])
        )
        self.assertEqual(resp_pending.status_code, 400)

        # Already-succeeded payment cannot be overwritten
        self.booking.status = Booking.Status.APPROVED
        self.booking.save(update_fields=["status"])
        self.payment.status = Payment.PaymentStatus.SUCCEEDED
        self.payment.save(update_fields=["status"])

        resp_paid = self.client.post(
            reverse("create_payment_intent", args=[self.booking.id])
        )
        self.assertEqual(resp_paid.status_code, 400)
        self.payment.refresh_from_db()
        self.assertEqual(self.payment.payment_intent_id, "pi_booking_1")
        self.assertEqual(self.payment.status, Payment.PaymentStatus.SUCCEEDED)

    def test_unknown_payment_intent_handled_cleanly_without_integrity_error(self):
        self.client.force_login(self.owner)

        resp = self.client.get(
            reverse("payment_confirmation") + "?payment_intent_id=pi_does_not_exist"
        )
        self.assertEqual(resp.status_code, 404)

        mock_gateway = Mock()
        service = BookingPaymentService(gateway=mock_gateway)
        ok, _msg, result = service.confirm_booking_payment("pi_does_not_exist")
        self.assertFalse(ok)
        self.assertEqual(result["status"], "not_found")
        mock_gateway.retrieve_payment_intent.assert_not_called()

    @patch(
        "apps.bookings.views.payments.booking_payment_service.attach_payment_method",
        side_effect=RuntimeError("SECRET_INTERNAL_TRACE"),
    )
    def test_attach_payment_method_500_does_not_leak_exception(self, _mock_attach):
        self.client.force_login(self.owner)
        resp = self.client.post(
            reverse("attach_payment_method"),
            data=json.dumps(
                {"payment_intent_id": "pi_booking_1", "payment_method_id": "pm_1"}
            ),
            content_type="application/json",
        )
        self.assertEqual(resp.status_code, 500)
        self.assertNotIn(b"SECRET_INTERNAL_TRACE", resp.content)

    def test_receipt_displays_exact_centavos_with_penalties(self):
        Booking.objects.filter(pk=self.booking.pk).update(
            grand_total=Decimal("1234.50"),
            penalty_amount=Decimal("100.75"),
            status=Booking.Status.PAID,
        )
        self.payment.status = Payment.PaymentStatus.SUCCEEDED
        self.payment.receipt_number = uuid.uuid4()
        self.payment.save(update_fields=["status", "receipt_number"])

        self.client.force_login(self.owner)
        resp = self.client.get(reverse("view_receipt", args=[self.booking.id]))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "1,335.25")
        self.assertNotContains(resp, "1,334.00")

        self.client.force_login(self.staff)
        admin_resp = self.client.get(
            reverse("booking_receipt_modal", args=[self.booking.id])
        )
        self.assertEqual(admin_resp.status_code, 200)
        self.assertContains(admin_resp, "1,335.25")
        self.assertNotContains(admin_resp, "1,334.00")

    def test_redirect_confirmations_strictly_reject_missing_or_mismatched_amount_and_currency(self):
        expected_booking = int((self.booking.grand_total * 100).to_integral_value())
        bad_cases = [
            {"status": "succeeded", "amount": None, "currency": "PHP"},
            {"status": "succeeded", "amount": 100, "currency": "PHP"},
            {"status": "succeeded", "amount": expected_booking, "currency": None},
            {"status": "succeeded", "amount": expected_booking, "currency": "USD"},
        ]
        for case in bad_cases:
            with self.subTest(target="booking", case=case):
                mock_gw = Mock()
                mock_gw.retrieve_payment_intent.return_value = case
                ok, _msg, _res = BookingPaymentService(gateway=mock_gw).confirm_booking_payment(
                    "pi_booking_1"
                )
                self.assertFalse(ok)
                self.booking.refresh_from_db()
                self.assertEqual(self.booking.status, Booking.Status.APPROVED)

        expected_ext = int((self.extension.total * 100).to_integral_value())
        ext_bad_cases = [
            {"status": "succeeded", "amount": None, "currency": "PHP"},
            {"status": "succeeded", "amount": 100, "currency": "PHP"},
            {"status": "succeeded", "amount": expected_ext, "currency": None},
            {"status": "succeeded", "amount": expected_ext, "currency": "USD"},
        ]
        for case in ext_bad_cases:
            with self.subTest(target="extension", case=case):
                mock_gw = Mock()
                mock_gw.retrieve_payment_intent.return_value = case
                ok, _msg, _ext = BookingPaymentService(gateway=mock_gw).confirm_extension_payment(
                    "pi_ext_1"
                )
                self.assertFalse(ok)
                self.extension.refresh_from_db()
                self.assertEqual(self.extension.status, BookingExtension.Status.RESERVED)

    def test_already_paid_booking_redirect_short_circuits_without_gateway_call(self):
        self.booking.status = Booking.Status.PAID
        self.booking.save(update_fields=["status"])
        self.payment.status = Payment.PaymentStatus.SUCCEEDED
        self.payment.receipt_number = uuid.uuid4()
        self.payment.save(update_fields=["status", "receipt_number"])

        mock_gw = Mock()
        ok, _msg, res = BookingPaymentService(gateway=mock_gw).confirm_booking_payment(
            "pi_booking_1"
        )
        self.assertTrue(ok)
        self.assertEqual(res["booking"].pk, self.booking.pk)
        mock_gw.retrieve_payment_intent.assert_not_called()

    def test_paymongo_gateway_uses_thread_local_sessions_and_tighter_timeouts(self):
        import threading

        from apps.bookings.services.paymongo_gateway import PayMongoGateway

        gw = PayMongoGateway(secret_key="sk_test_123")
        main_session_id = id(gw.session)
        other_ids = []

        def worker():
            other_ids.append(id(gw.session))

        t = threading.Thread(target=worker)
        t.start()
        t.join()
        self.assertEqual(len(other_ids), 1)
        self.assertNotEqual(main_session_id, other_ids[0])

        mock_resp = Mock(ok=True, status_code=200)
        mock_resp.json.return_value = {"data": {"id": "pi_1", "attributes": {}}}
        with patch.object(gw.session, "request", return_value=mock_resp) as mock_req:
            gw._make_request("GET", "/payment_intents/pi_1")
        self.assertEqual(mock_req.call_args.kwargs["timeout"], (5, 15))
