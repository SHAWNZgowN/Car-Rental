from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse
from rest_framework.test import APIRequestFactory

from apps.bookings.filters import BookingFilter
from apps.bookings.models import Booking, Payment, PickupLocation
from apps.bookings.permissions import (
    CanCancelBooking,
    CanModifyBooking,
    IsBookingOwner,
    can_access_receipt,
    can_cancel_booking,
    can_view_booking,
    check_rebook_eligibility,
)
from apps.bookings.serializers import (
    AttachPaymentMethodSerializer,
    BookingFilterSerializer,
    BookingSerializer,
    PaymentIntentRequestSerializer,
)
from apps.rentals.models import Car, CarInstance, Driver

User = get_user_model()


class BookingsStandardizationTests(TestCase):
    """Test suite driving the modularization and standardization of the bookings app (Issue #8)."""

    def setUp(self):
        self.user = User.objects.create_user(
            username="customer_tester",
            email="customer@example.com",
            password="password123",
            first_name="Customer",
            last_name="Tester",
        )
        self.other_user = User.objects.create_user(
            username="other_tester",
            email="other@example.com",
            password="password123",
        )
        self.admin_user = User.objects.create_superuser(
            username="admin_tester",
            email="admin@example.com",
            password="password123",
        )
        self.client = Client()
        self.client.force_login(self.user)

        self.car = Car.objects.create(
            name="Vios Test",
            brand=Car.Brand.TOYOTA,
            category=Car.Category.SEDAN,
            fuel_type=Car.FuelType.GASOLINE,
            transmission=Car.Transmission.AUTOMATIC,
            mileage=12000,
            seats=5,
            price=Decimal("2000.00"),
            status=Car.Status.AVAILABLE,
            driver_available=True,
            driver_price_per_day=Decimal("1000.00"),
            driver_weekend_rate=Decimal("1200.00"),
        )
        self.instance = CarInstance.objects.create(
            car=self.car,
            plate_number="STD-001",
            mileage=12000,
            status=CarInstance.Status.AVAILABLE,
        )
        self.driver = Driver.objects.create(
            first_name="Test",
            last_name="Driver",
            phone_number="09123456789",
            status=Driver.Status.AVAILABLE,
        )

        self.pickup_location = PickupLocation.objects.create(
            name="Main Hub",
            is_rental_office=True,
            google_maps_link="https://maps.google.com/test",
        )

        today = date.today()
        self.booking_pending = Booking.objects.create(
            user=self.user,
            car=self.car,
            car_instance=self.instance,
            pickup_date=today + timedelta(days=2),
            return_date=today + timedelta(days=5),
            pickup_location=self.pickup_location,
            payment_method=Booking.PaymentMethod.ONLINE_PAYMENT,
            daily_rate=Decimal("2000.00"),
            number_of_days=3,
            status=Booking.Status.PENDING,
        )

        self.booking_history = Booking.objects.create(
            user=self.user,
            car=self.car,
            pickup_date=today - timedelta(days=10),
            return_date=today - timedelta(days=7),
            payment_method=Booking.PaymentMethod.COUNTER_PAYMENT,
            daily_rate=Decimal("2000.00"),
            number_of_days=3,
            status=Booking.Status.COMPLETED,
        )

        self.booking_advance = Booking.objects.create(
            user=self.user,
            car=self.car,
            pickup_date=today + timedelta(days=20),
            return_date=today + timedelta(days=25),
            payment_method=Booking.PaymentMethod.ONLINE_PAYMENT,
            daily_rate=Decimal("2000.00"),
            number_of_days=5,
            status=Booking.Status.PENDING_CONFIRMATION,
        )

    def test_booking_filters_tab_filtering(self):
        """Booking filters should correctly partition bookings by tab."""
        canceled_booking = Booking.objects.create(
            user=self.user,
            car=self.car,
            pickup_date=date.today() - timedelta(days=5),
            return_date=date.today() - timedelta(days=2),
            payment_method=Booking.PaymentMethod.COUNTER_PAYMENT,
            daily_rate=Decimal("2000.00"),
            number_of_days=3,
            status=Booking.Status.CANCELED,
        )
        qs = Booking.objects.filter(user=self.user)

        recent_qs = BookingFilter.filter_by_tab(qs, "recent")
        self.assertIn(self.booking_pending, recent_qs)
        self.assertNotIn(self.booking_history, recent_qs)
        self.assertNotIn(self.booking_advance, recent_qs)
        self.assertNotIn(canceled_booking, recent_qs)

        history_qs = BookingFilter.filter_by_tab(qs, "history")
        self.assertIn(self.booking_history, history_qs)
        self.assertIn(canceled_booking, history_qs)
        self.assertNotIn(self.booking_pending, history_qs)

        advance_qs = BookingFilter.filter_by_tab(qs, "advance")
        self.assertIn(self.booking_advance, advance_qs)
        self.assertNotIn(self.booking_pending, advance_qs)
        self.assertNotIn(canceled_booking, advance_qs)

    def test_booking_filters_search_query(self):
        """BookingFilter search query should match customer names, emails, car info, and IDs."""
        qs = Booking.objects.all()

        search_by_id = BookingFilter.filter_by_search(qs, str(self.booking_pending.id))
        self.assertIn(self.booking_pending, search_by_id)

        search_by_user = BookingFilter.filter_by_search(qs, "Customer")
        self.assertIn(self.booking_pending, search_by_user)

        search_by_car = BookingFilter.filter_by_search(qs, "Toyota")
        self.assertIn(self.booking_pending, search_by_car)

        search_by_plate = BookingFilter.filter_by_search(qs, "STD-001")
        self.assertIn(self.booking_pending, search_by_plate)

    def test_booking_filters_date_range(self):
        """BookingFilter should filter correctly on pickup and return date boundaries."""
        qs = Booking.objects.all()
        today = date.today()

        filtered = BookingFilter.filter_by_date_range(
            qs,
            pickup_date_from=today,
            pickup_date_to=today + timedelta(days=10),
        )
        self.assertIn(self.booking_pending, filtered)
        self.assertNotIn(self.booking_history, filtered)
        self.assertNotIn(self.booking_advance, filtered)

    def test_drf_permissions(self):
        """Test DRF permission classes IsBookingOwner, CanModifyBooking, and CanCancelBooking."""
        rf = APIRequestFactory()
        req = rf.get("/dummy/")
        req.user = self.user

        owner_perm = IsBookingOwner()
        self.assertTrue(owner_perm.has_permission(req, None))
        self.assertTrue(
            owner_perm.has_object_permission(req, None, self.booking_pending)
        )

        other_req = rf.get("/dummy/")
        other_req.user = self.other_user
        self.assertFalse(
            owner_perm.has_object_permission(other_req, None, self.booking_pending)
        )

        admin_req = rf.get("/dummy/")
        admin_req.user = self.admin_user
        self.assertTrue(
            owner_perm.has_object_permission(admin_req, None, self.booking_pending)
        )

        modify_perm = CanModifyBooking()
        self.assertTrue(
            modify_perm.has_object_permission(req, None, self.booking_pending)
        )
        self.assertFalse(
            modify_perm.has_object_permission(req, None, self.booking_history)
        )

        cancel_perm = CanCancelBooking()
        self.assertTrue(
            cancel_perm.has_object_permission(req, None, self.booking_pending)
        )
        self.assertFalse(
            cancel_perm.has_object_permission(req, None, self.booking_history)
        )

    def test_permission_policy_functions(self):
        """Test policy helpers can_view_booking, can_cancel_booking, and can_access_receipt."""
        self.assertTrue(can_view_booking(self.user, self.booking_pending))
        self.assertFalse(can_view_booking(self.other_user, self.booking_pending))
        self.assertTrue(can_view_booking(self.admin_user, self.booking_pending))

        can_cancel, _ = can_cancel_booking(self.user, self.booking_pending)
        self.assertTrue(can_cancel)

        can_cancel_hist, msg = can_cancel_booking(self.user, self.booking_history)
        self.assertFalse(can_cancel_hist)
        self.assertIn("cannot be cancelled", msg)

        can_view_rcpt, _ = can_access_receipt(self.user, self.booking_pending)
        self.assertFalse(can_view_rcpt)  # Pending booking has no payment/receipt yet

        # Create payment with receipt for booking_pending
        payment = Payment.objects.create(
            booking=self.booking_pending,
            amount=Decimal("6000.00"),
            status=Payment.PaymentStatus.SUCCEEDED,
            payment_intent_id="pi_test_receipt",
            receipt_number="12345678-1234-5678-1234-567812345678",
        )
        self.booking_pending.payment = payment
        can_view_rcpt_ok, _ = can_access_receipt(self.user, self.booking_pending)
        self.assertTrue(can_view_rcpt_ok)

    def test_check_rebook_eligibility(self):
        """Test check_rebook_eligibility calculates constraints accurately."""
        declined_booking = Booking.objects.create(
            user=self.user,
            car=self.car,
            pickup_date=date.today() + timedelta(days=1),
            return_date=date.today() + timedelta(days=3),
            payment_method=Booking.PaymentMethod.ONLINE_PAYMENT,
            daily_rate=Decimal("2000.00"),
            number_of_days=2,
            status=Booking.Status.DECLINED,
            decline_reasons=["Invalid driver license"],
        )

        eligibility = check_rebook_eligibility(self.user, declined_booking)
        self.assertTrue(eligibility["car_available"])
        self.assertTrue(eligibility["has_active_booking"])
        self.assertTrue(eligibility["button_disabled"])
        self.assertEqual(eligibility["disable_reason"], "You have an active booking")
        self.assertEqual(eligibility["decline_reasons"], ["Invalid driver license"])

    def test_serializers_validation_and_formatting(self):
        """Test serializers for Booking, Payment, and Request Payloads."""
        serializer = BookingSerializer(self.booking_pending)
        self.assertEqual(serializer.data["id"], self.booking_pending.id)
        self.assertEqual(serializer.data["status"], Booking.Status.PENDING)

        pi_req = PaymentIntentRequestSerializer(
            data={"booking_id": self.booking_pending.id}
        )
        self.assertTrue(pi_req.is_valid())

        pi_req_invalid = PaymentIntentRequestSerializer(data={"booking_id": -1})
        self.assertFalse(pi_req_invalid.is_valid())

        attach_req = AttachPaymentMethodSerializer(
            data={"payment_intent_id": "pi_123", "payment_method_id": "pm_123"}
        )
        self.assertTrue(attach_req.is_valid())

        filter_req = BookingFilterSerializer(data={"tab": "recent", "page": 1})
        self.assertTrue(filter_req.is_valid())

    def test_all_booking_view_files_under_250_lines(self):
        """Enforce acceptance criterion: All booking view files reduced to under 250 lines."""
        views_dir = Path(__file__).resolve().parent.parent / "views"
        oversized = []

        for py_file in views_dir.glob("*.py"):
            with open(py_file, encoding="utf-8") as f:
                lines = f.readlines()
                if len(lines) > 250:
                    oversized.append((py_file.name, len(lines)))

        self.assertEqual(
            oversized,
            [],
            f"View files exceeding 250 lines in bookings/views: {oversized}",
        )

    def test_booking_list_view(self):
        """Customer booking portal list endpoint renders with expected context."""
        response = self.client.get(reverse("booking_list"))
        self.assertEqual(response.status_code, 200)
        self.assertIn("bookings", response.context)
        self.assertIn("current_tab", response.context)
        self.assertEqual(response.context["current_tab"], "recent")

    def test_checkout_view(self):
        """Checkout view operates identically and includes driver rate breakdown when requested."""
        booking_driver = Booking.objects.create(
            user=self.user,
            car=self.car,
            pickup_date=date.today() + timedelta(days=1),
            return_date=date.today() + timedelta(days=4),
            payment_method=Booking.PaymentMethod.ONLINE_PAYMENT,
            daily_rate=Decimal("2000.00"),
            number_of_days=3,
            with_driver=True,
            status=Booking.Status.APPROVED,
        )

        response = self.client.get(
            reverse("checkout", kwargs={"booking_id": booking_driver.id})
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("booking", response.context)
        self.assertIn("driver_weekday_rate", response.context)
        self.assertIn("weekday_days", response.context)

    def test_cancel_booking_view_workflow(self):
        """Cancel booking releases resources and updates status."""
        instance = self.instance
        instance.status = CarInstance.Status.BOOKED
        instance.save(update_fields=["status"])

        response = self.client.post(
            reverse("cancel_booking", kwargs={"booking_id": self.booking_pending.id})
        )
        self.assertRedirects(response, reverse("booking_list"))

        self.booking_pending.refresh_from_db()
        self.assertEqual(self.booking_pending.status, Booking.Status.CANCELED)

        instance.refresh_from_db()
        self.assertEqual(instance.status, CarInstance.Status.AVAILABLE)

    def test_cancel_booking_ui_wires_confirmation_modal_and_htmx_redirect(self):
        """My Bookings Cancel buttons pass confirmUrl to confirmation_modal and HTMX POST returns HX-Redirect."""
        for status in (
            Booking.Status.PENDING,
            Booking.Status.APPROVED,
            Booking.Status.PENDING_CONFIRMATION,
        ):
            booking = Booking.objects.create(
                user=self.user,
                car=self.car,
                pickup_date=self.booking_pending.pickup_date,
                return_date=self.booking_pending.return_date,
                pickup_location=self.pickup_location,
                payment_method=Booking.PaymentMethod.COUNTER_PAYMENT,
                daily_rate=Decimal("2000.00"),
                number_of_days=2,
                total_price=Decimal("4000.00"),
                grand_total=Decimal("4000.00"),
                status=status,
            )
            cancel_url = reverse("cancel_booking", kwargs={"booking_id": booking.id})
            tab = (
                "advance"
                if status == Booking.Status.PENDING_CONFIRMATION
                else "recent"
            )
            with self.subTest(status=status):
                list_resp = self.client.get(reverse("booking_list"), {"tab": tab})
                self.assertEqual(list_resp.status_code, 200)
                self.assertContains(list_resp, f'confirmUrl: "{cancel_url}"')
                self.assertNotContains(list_resp, "onConfirm:")

                modal_resp = self.client.get(
                    reverse("confirmation_modal"), {"confirm_url": cancel_url}
                )
                self.assertEqual(modal_resp.status_code, 200)
                self.assertContains(modal_resp, f'hx-post="{cancel_url}"')

                cancel_resp = self.client.post(cancel_url, HTTP_HX_REQUEST="true")
                self.assertEqual(cancel_resp.status_code, 200)
                self.assertEqual(cancel_resp["HX-Redirect"], reverse("booking_list"))
                booking.refresh_from_db()
                self.assertEqual(booking.status, Booking.Status.CANCELED)

    def test_view_booking_receipt(self):
        """Receipt view renders receipt template when payment receipt exists."""
        payment = Payment.objects.create(
            booking=self.booking_pending,
            amount=Decimal("6000.00"),
            status=Payment.PaymentStatus.SUCCEEDED,
            payment_intent_id="pi_receipt_test",
            receipt_number="87654321-4321-8765-4321-876543210987",
        )
        self.booking_pending.payment = payment

        response = self.client.get(
            reverse("view_receipt", kwargs={"booking_id": self.booking_pending.id})
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("booking", response.context)
        self.assertIn("payment", response.context)
        self.assertIn("total_extension_cost", response.context)

    def test_locate_return_redirect(self):
        """locate_return redirects to google maps link."""
        response = self.client.get(
            reverse("locate_return", kwargs={"booking_id": self.booking_pending.id})
        )
        self.assertRedirects(
            response,
            str(self.pickup_location.google_maps_link),
            fetch_redirect_response=False,
        )

    def test_staff_can_view_receipt(self):
        """Staff user can access receipt for customer booking."""
        payment = Payment.objects.create(
            booking=self.booking_pending,
            amount=Decimal("6000.00"),
            status=Payment.PaymentStatus.SUCCEEDED,
            payment_intent_id="pi_receipt_staff_test",
            receipt_number="11112222-3333-4444-5555-666677778888",
        )
        self.booking_pending.payment = payment

        self.client.force_login(self.admin_user)
        response = self.client.get(
            reverse("view_receipt", kwargs={"booking_id": self.booking_pending.id})
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("booking", response.context)

    def test_create_payment_intent_404_for_missing_booking(self):
        """create_payment_intent returns 404 for non-existent booking ID."""
        response = self.client.post(
            reverse("create_payment_intent", kwargs={"booking_id": 999999})
        )
        self.assertEqual(response.status_code, 404)

    @patch(
        "apps.bookings.views.payments.booking_payment_service.confirm_booking_payment"
    )
    def test_payment_success_redirect_flow(self, mock_confirm):
        """payment_success view properly confirms and renders success."""
        payment = Payment.objects.create(
            booking=self.booking_pending,
            amount=self.booking_pending.grand_total,
            payment_intent_id="pi_test_123",
            status="awaiting_payment_method",
        )
        mock_confirm.return_value = (
            True,
            "Payment successful!",
            {
                "payment": payment,
                "booking": self.booking_pending,
            },
        )
        response = self.client.get(
            reverse("payment_confirmation") + "?payment_intent_id=pi_test_123"
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("booking", response.context)
        self.assertIn("payment", response.context)
