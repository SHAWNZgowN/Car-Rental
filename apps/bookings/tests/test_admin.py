from datetime import datetime
from unittest.mock import Mock

from django.contrib.admin.sites import AdminSite
from django.test import RequestFactory, SimpleTestCase
from django.utils.safestring import SafeString

from apps.bookings.admin import actions
from apps.bookings.admin.booking import BookingAdmin
from apps.bookings.models import Booking


class BookingAdminSecurityAndQualityTests(SimpleTestCase):
    """
    Tests verifying XSS protections in decline_info_display,
    admin action permissions, and query optimization configurations.
    """

    def setUp(self):
        self.site = AdminSite()
        self.admin = BookingAdmin(Booking, self.site)
        self.factory = RequestFactory()

    # -------------------------------------------------------------------------
    # 1. XSS Security Verification for decline_info_display
    # -------------------------------------------------------------------------

    def test_decline_info_display_non_declined(self):
        booking = Mock(status="pending")
        html = self.admin.decline_info_display(booking)
        self.assertIn("N/A", html)
        self.assertIsInstance(html, SafeString)

    def test_decline_info_display_escapes_single_decline_reason_xss(self):
        xss_payload = '<script>alert("xss")</script><img src=x onerror=alert(1)>'
        booking = Mock(
            status="declined",
            decline_reasons=None,
            decline_reason=xss_payload,
            declined_by=Mock(username="staff_user"),
            declined_at=datetime(2026, 9, 7, 12, 0),
        )
        html = str(self.admin.decline_info_display(booking))

        # Must not contain raw executable markup
        self.assertNotIn("<script>", html)
        self.assertNotIn("</script>", html)
        self.assertNotIn("<img", html)

        # Must contain escaped entities
        self.assertIn("&lt;script&gt;alert(&quot;xss&quot;)&lt;/script&gt;", html)
        self.assertIn("&lt;img src=x onerror=alert(1)&gt;", html)
        self.assertIn("<strong>Reason:</strong>", html)

    def test_decline_info_display_escapes_multiple_decline_reasons_xss(self):
        xss_reasons = [
            '<script>alert("payload1")</script>',
            '<svg onload=alert("payload2")>',
            '"><b onmouseover="alert(3)">hover me</b>',
        ]
        booking = Mock(
            status="declined",
            decline_reasons=xss_reasons,
            decline_reason="",
            declined_by=Mock(username="staff_user"),
            declined_at=datetime(2026, 9, 7, 12, 0),
        )
        html = str(self.admin.decline_info_display(booking))

        # Must not contain unescaped tags
        self.assertNotIn("<script>", html)
        self.assertNotIn("<svg", html)
        self.assertNotIn("<b onmouseover", html)

        # Must contain safely escaped tags inside list items
        self.assertIn(
            "<li>&lt;script&gt;alert(&quot;payload1&quot;)&lt;/script&gt;</li>", html
        )
        self.assertIn("<li>&lt;svg onload=alert(&quot;payload2&quot;)&gt;</li>", html)
        self.assertIn(
            "&lt;b onmouseover=&quot;alert(3)&quot;&gt;hover me&lt;/b&gt;", html
        )
        self.assertIn("<p><strong>Reasons:</strong></p>", html)

    def test_decline_info_display_escapes_declined_by_username_xss(self):
        booking = Mock(
            status="declined",
            decline_reasons=None,
            decline_reason="Valid legitimate reason.",
            declined_by=Mock(username='<script>alert("admin_xss")</script>'),
            declined_at=datetime(2026, 9, 7, 12, 0),
        )
        html = str(self.admin.decline_info_display(booking))

        self.assertNotIn("<script>", html)
        self.assertIn("&lt;script&gt;alert(&quot;admin_xss&quot;)&lt;/script&gt;", html)

    def test_decline_info_display_handles_none_and_empty_gracefully(self):
        booking = Mock(
            status="declined",
            decline_reasons=None,
            decline_reason=None,
            declined_by=None,
            declined_at=None,
        )
        html = str(self.admin.decline_info_display(booking))
        self.assertIn("Declined by:</strong> N/A", html)
        self.assertIn("Date:</strong> N/A", html)

    def test_car_display_escapes_html_and_braces_in_plate_number(self):
        booking = Mock(
            car=Mock(id=7, brand="toyota", name="Vios"),
            car_instance=Mock(plate_number='<img src=x onerror=alert(1)>{0}'),
        )
        html = str(self.admin.car_display(booking))
        self.assertNotIn("<img", html)
        self.assertIn("&lt;img src=x onerror=alert(1)&gt;{0}", html)

    def test_customer_display_and_user_booking_stats_render_safely(self):
        from django.contrib.auth.models import User

        from apps.users.admin import UserAdmin

        booking = Mock(
            user=Mock(
                id=3,
                username="cust",
                email="cust@example.com",
                get_full_name=Mock(return_value="<b>Cust</b>"),
                profile=Mock(status="Verified"),
            )
        )
        html = str(self.admin.customer_display(booking))
        self.assertNotIn("<b>Cust</b>", html)
        self.assertIn("&lt;b&gt;Cust&lt;/b&gt;", html)

        user_admin = UserAdmin(User, self.site)
        stats_html = str(
            user_admin.booking_stats(
                Mock(total_bookings=5, completed_bookings=3, active_bookings=2)
            )
        )
        self.assertIn("2 Active", stats_html)
        self.assertIn("3/5 completed", stats_html)

    # -------------------------------------------------------------------------
    # 2. Admin Action Permissions Verification
    # -------------------------------------------------------------------------

    def test_admin_actions_have_change_permission(self):
        self.assertEqual(actions.approve_bookings.allowed_permissions, ["change"])
        self.assertEqual(actions.mark_as_completed.allowed_permissions, ["change"])
        self.assertEqual(actions.cancel_bookings.allowed_permissions, ["change"])

    def test_admin_action_list_includes_all_expected_actions(self):
        expected_actions = [
            "approve_bookings",
            "mark_as_completed",
            "cancel_bookings",
            "export_selected",
        ]
        self.assertEqual(self.admin.actions, expected_actions)

    # -------------------------------------------------------------------------
    # 3. Queryset Prefetching and Optimization
    # -------------------------------------------------------------------------

    def test_get_queryset_includes_penalties_prefetch(self):
        request = self.factory.get("/admin/bookings/booking/")
        qs = self.admin.get_queryset(request)

        # Verify select_related relations
        select_related_fields = qs.query.select_related
        for rel in (
            "user",
            "car",
            "car_instance",
            "driver",
            "pickup_location",
            "payment",
        ):
            self.assertIn(rel, select_related_fields)
        self.assertIn("profile", select_related_fields["user"])

        # Verify prefetch_related includes penalties
        self.assertIn("penalties", qs._prefetch_related_lookups)

    def test_export_selected_csv_generation(self):
        booking = Mock(
            id=101,
            customer_display_name="Jane Doe",
            car="Toyota Vios",
            pickup_date="2026-09-01",
            return_date="2026-09-05",
            status="paid",
            grand_total=5000.0,
        )
        mock_qs = Mock()
        mock_qs.select_related.return_value = [booking]

        request = self.factory.get("/admin/bookings/booking/")
        response = actions.export_selected(self.admin, request, mock_qs)

        mock_qs.select_related.assert_called_once_with("car", "user")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "text/csv")
        self.assertIn(
            'attachment; filename="bookings.csv"', response["Content-Disposition"]
        )

        content = response.content.decode("utf-8")
        self.assertIn(
            "ID,Customer,Car,Pickup Date,Return Date,Status,Grand Total", content
        )
        self.assertIn(
            "101,Jane Doe,Toyota Vios,2026-09-01,2026-09-05,paid,5000.0", content
        )


class BookingExtensionMixinOptimizationTests(SimpleTestCase):
    """
    Tests verifying that BookingExtensionMixin uses direct .first()
    rather than redundant .exists() + .first() queries.
    """

    def test_get_extension_info_uses_first_without_redundant_exists(self):
        from datetime import date

        from apps.bookings.models.extensions_mixin import BookingExtensionMixin

        class DummyBooking(BookingExtensionMixin):
            class Status:
                PAID = "paid"
                PENDING = "pending"
                APPROVED = "approved"
                PENDING_CONFIRMATION = "pending_confirmation"

            status = "paid"
            return_date = date(2026, 9, 10)
            pk = 1

            def __init__(self, car_instance):
                self.car_instance = car_instance
                self.user = Mock()

        dummy_car_instance = Mock(status="in_use")
        dummy_booking = DummyBooking(car_instance=dummy_car_instance)

        # Mock the manager/queryset calls on DummyBooking
        mock_qs_future_user = Mock()
        mock_qs_future_user.exists.return_value = False

        mock_qs_blocking = Mock()
        mock_blocking_item = Mock(pickup_date=date(2026, 9, 15))
        mock_qs_blocking.first.return_value = mock_blocking_item
        # Exists should NOT be called on blocking_bookings!
        mock_qs_blocking.exists.side_effect = AssertionError(
            "Redundant .exists() was called on blocking_bookings!"
        )

        mock_qs_regular = Mock()
        mock_qs_regular.first.return_value = None

        def mock_filter(*args, **kwargs):
            if "user" in kwargs:
                return mock_qs_future_user
            elif "blocks_car_instance" in kwargs:
                mock_chain = Mock()
                mock_chain.exclude.return_value.order_by.return_value = mock_qs_blocking
                return mock_chain
            elif "car_instance" in kwargs:
                mock_chain = Mock()
                mock_chain.exclude.return_value.order_by.return_value = mock_qs_regular
                return mock_chain
            return Mock()

        DummyBooking.objects = Mock()
        DummyBooking.objects.filter = mock_filter

        info = dummy_booking.get_extension_info()
        self.assertTrue(info["can_extend"])
        self.assertTrue(info["is_limited"])
        self.assertEqual(info["next_booking_start"], date(2026, 9, 15))
        # Ensure .first() was called on mock_qs_blocking
        mock_qs_blocking.first.assert_called_once()
        # Ensure .exists() was never called on mock_qs_blocking
        mock_qs_blocking.exists.assert_not_called()
