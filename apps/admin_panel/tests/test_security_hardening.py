"""Security tests for Issue #12: staff auth, confirmation modal validation, and XSS safety."""

from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from django.urls import reverse

from apps.bookings.models import Booking
from apps.rentals.models import Car

User = get_user_model()


class AdminSecurityHardeningTests(TestCase):
    def setUp(self):
        self.staff_group, _ = Group.objects.get_or_create(name="Staff")
        self.staff_user = User.objects.create_user(
            username="staff_sec",
            email="staff_sec@example.com",
            password="password123",
        )
        self.staff_user.groups.add(self.staff_group)

        self.customer_user = User.objects.create_user(
            username="cust_sec",
            email="cust_sec@example.com",
            password="password123",
        )

    def test_admin_calendar_and_report_endpoints_require_staff(self):
        protected_names = [
            "calendar_panel",
            "calendar_events",
            "revenue_data",
            "revenue_panel",
            "reports_panel",
        ]
        staff_login_url = reverse("staff_login")

        for name in protected_names:
            url = reverse(name)
            with self.subTest(endpoint=name, actor="anonymous"):
                resp = self.client.get(url)
                self.assertEqual(resp.status_code, 302)
                self.assertTrue(resp["Location"].startswith(staff_login_url))

        self.client.force_login(self.customer_user)
        for name in protected_names:
            url = reverse(name)
            with self.subTest(endpoint=name, actor="non_staff"):
                resp = self.client.get(url)
                self.assertEqual(resp.status_code, 302)
                self.assertTrue(resp["Location"].startswith(staff_login_url))

        self.client.force_login(self.staff_user)
        for name in protected_names:
            url = reverse(name)
            with self.subTest(endpoint=name, actor="staff"):
                resp = self.client.get(url)
                self.assertEqual(resp.status_code, 200)

    def test_confirmation_modal_rejects_external_or_unapproved_urls(self):
        self.client.force_login(self.staff_user)
        modal_url = reverse("confirmation_modal")

        bad_urls = [
            "https://evil.example.com/steal",
            "http://evil.example.com/steal",
            "//evil.example.com/steal",
            "javascript:alert(1)",
            "/definitely-not-a-valid-route/",
        ]
        for bad in bad_urls:
            with self.subTest(confirm_url=bad):
                resp = self.client.get(modal_url, {"confirm_url": bad})
                self.assertEqual(resp.status_code, 400)
                self.assertNotIn(b"hx-post=", resp.content)

    def test_confirmation_modal_allows_valid_same_origin_path_and_allowlisted_icon(self):
        self.client.force_login(self.staff_user)
        modal_url = reverse("confirmation_modal")
        valid_target = reverse("mark_all_notifications_read")

        resp = self.client.get(
            modal_url,
            {
                "confirm_url": valid_target,
                "icon": "fas fa-check-circle",
                "type": "info",
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, f'hx-post="{valid_target}"')
        self.assertContains(resp, "fas fa-check-circle")

        injected_resp = self.client.get(
            modal_url,
            {
                "confirm_url": valid_target,
                "icon": 'fas fa-check" onclick="alert(1)',
            },
        )
        self.assertEqual(injected_resp.status_code, 200)
        self.assertNotIn(b"onclick=\"alert(1)", injected_resp.content)

    def test_counter_payment_error_responses_escape_and_generalize(self):
        car = Car.objects.create(
            name="Test Car",
            brand=Car.Brand.TOYOTA,
            category=Car.Category.SEDAN,
            fuel_type=Car.FuelType.GASOLINE,
            transmission=Car.Transmission.AUTOMATIC,
            mileage=10000,
            seats=5,
            price=1000,
        )
        booking = Booking.objects.create(
            user=self.customer_user,
            car=car,
            pickup_date="2026-12-10",
            return_date="2026-12-12",
            number_of_days=2,
            daily_rate=1000,
            payment_method=Booking.PaymentMethod.COUNTER_PAYMENT,
            status=Booking.Status.APPROVED,
            grand_total=2000,
        )
        self.client.force_login(self.staff_user)
        url = reverse("confirm_counter_payment", args=[booking.pk])

        with patch(
            "apps.admin_panel.views.booking_actions.confirm_counter_payment_workflow",
            side_effect=ValueError("<script>alert(1)</script>"),
        ):
            resp_400 = self.client.post(url)
            self.assertEqual(resp_400.status_code, 400)
            self.assertNotIn(b"<script>alert(1)</script>", resp_400.content)
            self.assertIn(b"&lt;script&gt;alert(1)&lt;/script&gt;", resp_400.content)

        with patch(
            "apps.admin_panel.views.booking_actions.confirm_counter_payment_workflow",
            side_effect=RuntimeError("SECRET_DB_INTERNAL_DETAIL"),
        ):
            resp_500 = self.client.post(url)
            self.assertEqual(resp_500.status_code, 500)
            self.assertNotIn(b"SECRET_DB_INTERNAL_DETAIL", resp_500.content)

    def test_templates_use_textcontent_instead_of_unsafe_innerhtml(self):
        self.client.force_login(self.staff_user)

        cal_resp = self.client.get(reverse("calendar_panel"))
        self.assertEqual(cal_resp.status_code, 200)
        self.assertNotIn(b"html.innerHTML", cal_resp.content)
        self.assertIn(b"carSpan.textContent = carName", cal_resp.content)
        self.assertIn(b"customerDiv.textContent = customerName", cal_resp.content)

        report_resp = self.client.get(reverse("adminReport"))
        self.assertEqual(report_resp.status_code, 200)
        self.assertNotIn(b"toast.innerHTML", report_resp.content)
        self.assertIn(b"msgSpan.textContent", report_resp.content)
