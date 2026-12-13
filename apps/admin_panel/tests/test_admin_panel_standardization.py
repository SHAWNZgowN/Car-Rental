from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from apps.admin_panel.filters import (
    AdminBookingFilter,
    apply_admin_car_filters,
    apply_created_period_filter,
    apply_report_filters,
    apply_scheduled_period_filter,
)
from apps.admin_panel.models import Notification, NotificationQuerySet
from apps.admin_panel.views import (
    AdminBookingsView,
    ApproveBookingView,
    ApproveBookingWithDriverView,
    AssignDriverModalView,
    AssignDriverView,
    BookingDetailModalView,
    BookingListPartialView,
    ConfirmCounterPaymentView,
    DeclineBookingView,
    DeclineReasonModalView,
)
from apps.bookings.models import Booking, PickupLocation
from apps.rentals.models import Car, CarInstance

User = get_user_model()


class AdminPanelStandardizationTests(TestCase):
    """Test suite driving the refactor and standardization of the admin_panel app (Issue #9)."""

    def setUp(self):
        self.staff_group = Group.objects.create(name="Staff")
        self.staff_user = User.objects.create_user(
            username="staff_standard_user",
            email="staff@example.com",
            password="staffpassword123",
            is_staff=True,
        )
        self.staff_user.groups.add(self.staff_group)

        self.customer = User.objects.create_user(
            username="customer_user",
            email="customer@example.com",
            password="customerpassword123",
            first_name="Customer",
            last_name="One",
        )

        self.car = Car.objects.create(
            name="Innova 2024",
            brand=Car.Brand.TOYOTA,
            category=Car.Category.VAN,
            fuel_type=Car.FuelType.DIESEL,
            transmission=Car.Transmission.AUTOMATIC,
            mileage=20000,
            seats=8,
            price=Decimal("3500.00"),
        )
        self.instance = CarInstance.objects.create(
            car=self.car,
            plate_number="XYZ9999",
            mileage=20000,
            status=CarInstance.Status.AVAILABLE,
        )

        self.pickup_location = PickupLocation.objects.create(
            name="Main Hub",
            latitude=14.5995,
            longitude=120.9842,
        )

        self.booking = Booking.objects.create(
            user=self.customer,
            car=self.car,
            pickup_date=date.today() + timedelta(days=2),
            return_date=date.today() + timedelta(days=4),
            pickup_location=self.pickup_location,
            payment_method=Booking.PaymentMethod.COUNTER_PAYMENT,
            daily_rate=Decimal("3500.00"),
            number_of_days=2,
            total_price=Decimal("7000.00"),
            grand_total=Decimal("7000.00"),
            status=Booking.Status.PENDING,
        )

        self.client = Client()

    def test_bookings_view_file_under_250_lines(self):
        """Enforce acceptance criterion: admin_panel/views/bookings.py decomposed to under 250 lines."""
        admin_panel_dir = Path(__file__).resolve().parent.parent
        bookings_file = admin_panel_dir / "views" / "bookings.py"

        self.assertTrue(
            bookings_file.is_file(), "admin_panel/views/bookings.py should exist"
        )
        with open(bookings_file, encoding="utf-8") as f:
            lines = f.readlines()
            line_count = len(lines)

        self.assertLess(
            line_count,
            250,
            f"admin_panel/views/bookings.py is {line_count} lines, should be under 250 lines",
        )

    def test_queries_directory_removed(self):
        """Enforce acceptance criterion: admin_panel/queries/ directory deleted."""
        admin_panel_dir = Path(__file__).resolve().parent.parent
        queries_dir = admin_panel_dir / "queries"
        self.assertFalse(
            queries_dir.exists(), "admin_panel/queries directory should be deleted"
        )

    def test_dedicated_action_view_classes_exist(self):
        """Verify dedicated CBVs for booking action handlers."""
        self.assertTrue(issubclass(ApproveBookingView, object))
        self.assertTrue(issubclass(AssignDriverModalView, object))
        self.assertTrue(issubclass(AssignDriverView, object))
        self.assertTrue(issubclass(ApproveBookingWithDriverView, object))
        self.assertTrue(issubclass(DeclineBookingView, object))
        self.assertTrue(issubclass(DeclineReasonModalView, object))
        self.assertTrue(issubclass(ConfirmCounterPaymentView, object))
        self.assertTrue(issubclass(AdminBookingsView, object))
        self.assertTrue(issubclass(BookingListPartialView, object))
        self.assertTrue(issubclass(BookingDetailModalView, object))

    def test_admin_panel_filters_module(self):
        """Verify filtering functions in admin_panel/filters.py."""
        today = timezone.localdate()
        base_qs = Booking.objects.for_admin()

        # AdminBookingFilter.filter_tab for 'bookings'
        qs, available_filters, selected_filters, order_by = (
            AdminBookingFilter.filter_tab(
                base_qs, "bookings", {"search": "Innova"}, today
            )
        )
        self.assertIn("status", available_filters)
        self.assertIn("date_range", available_filters)
        self.assertIn(self.booking, qs)

        # Date period filtering
        created_today_qs = apply_created_period_filter(base_qs, "today", today)
        self.assertIn(self.booking, created_today_qs)

        # Scheduled period filtering (deterministic across all weekdays including Sat/Sun)
        friday = date(2026, 6, 12)
        next_monday = date(2026, 6, 15)
        self.booking.pickup_date = friday
        self.booking.return_date = date(2026, 6, 14)
        self.booking.save(update_fields=["pickup_date", "return_date"])
        next_week_booking = Booking.objects.create(
            user=self.customer,
            car=self.car,
            pickup_date=next_monday,
            return_date=date(2026, 6, 17),
            pickup_location=self.pickup_location,
            payment_method=Booking.PaymentMethod.COUNTER_PAYMENT,
            daily_rate=Decimal("3500.00"),
            number_of_days=2,
            total_price=Decimal("7000.00"),
            grand_total=Decimal("7000.00"),
            status=Booking.Status.PENDING,
        )
        for ref_day in (date(2026, 6, 10), date(2026, 6, 13), date(2026, 6, 14)):
            with self.subTest(ref_day=ref_day):
                scheduled_qs = apply_scheduled_period_filter(
                    base_qs, "week", ref_day, "pickup_date"
                )
                self.assertIn(self.booking, scheduled_qs)
                self.assertNotIn(next_week_booking, scheduled_qs)

        # Car filters
        car_qs = apply_admin_car_filters(
            Car.objects.all(), CarInstance.Status.AVAILABLE, brand=Car.Brand.TOYOTA
        )
        self.assertIn(self.car, car_qs)

        # Report filters
        report_qs = apply_report_filters(
            Booking.objects.all(),
            {"status_filter": "all", "search_query": "Customer"},
        )
        # self.booking is PENDING, report 'all' includes PAID, COMPLETED, PENALTY
        self.assertNotIn(self.booking, report_qs)

    def test_notification_queryset_and_manager_methods(self):
        """Verify Notification model QuerySet methods."""
        self.assertIsInstance(Notification.objects.all(), NotificationQuerySet)

        staff_notif = Notification.objects.create(
            user=self.staff_user,
            message="Staff alert",
            audience=Notification.Audience.STAFF,
            is_read=False,
        )
        customer_notif = Notification.objects.create(
            user=self.customer,
            message="Customer booking confirmed",
            audience=Notification.Audience.CUSTOMER,
            is_read=False,
        )

        customer_qs = Notification.objects.for_customer(self.customer)
        self.assertIn(customer_notif, customer_qs)
        self.assertNotIn(staff_notif, customer_qs)

        staff_qs = Notification.objects.for_staff(self.staff_user)
        self.assertIn(staff_notif, staff_qs)
        self.assertNotIn(customer_notif, staff_qs)

        unread_customer = Notification.objects.unread_for_customer(self.customer)
        self.assertIn(customer_notif, unread_customer)

        recent = Notification.objects.recent(limit=10)
        self.assertIn(customer_notif, recent)
        self.assertIn(staff_notif, recent)

        count = Notification.objects.customer_notification_count(self.customer)
        self.assertEqual(count, 1)

    def test_booking_queryset_admin_methods(self):
        """Verify domain-specific admin QuerySet methods on Booking.objects."""
        admin_qs = Booking.objects.for_admin()
        self.assertIn(self.booking, admin_qs)

        detail_qs = Booking.objects.for_admin_detail()
        self.assertIn(self.booking, detail_qs)

        # Scheduled pickups/returns
        today = date.today()
        pickups_today = Booking.objects.scheduled_pickups(today + timedelta(days=2))
        self.assertEqual(
            pickups_today.count(), 0
        )  # self.booking is PENDING, scheduled_pickups checks APPROVED/PAID

        # Reports queryset
        reports_qs = Booking.objects.for_reports({"status_filter": "all"})
        self.assertIsInstance(reports_qs, Booking.objects.all().__class__)

    def test_admin_dashboard_views(self):
        """Verify admin panel views render correctly for staff users."""
        self.client.force_login(self.staff_user)

        # Admin bookings shell
        response = self.client.get(reverse("adminBookings"))
        self.assertEqual(response.status_code, 200)

        # Booking list partial
        response = self.client.get(reverse("booking_list_partial", args=["bookings"]))
        self.assertEqual(response.status_code, 200)

        # Booking detail modal
        response = self.client.get(
            reverse("booking_detail_modal", args=[self.booking.pk])
        )
        self.assertEqual(response.status_code, 200)
