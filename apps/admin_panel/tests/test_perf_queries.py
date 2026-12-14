"""Regression tests locking in O(1) query ceilings and performance invariants (Issue #28)."""

from datetime import date, datetime, time, timedelta
from decimal import Decimal
from io import BytesIO
from unittest.mock import patch

from django.contrib.auth.models import Group, User
from django.db import connection
from django.test import Client, RequestFactory, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook

from apps.admin_panel.filters import (
    apply_created_period_filter,
    apply_report_filters,
    apply_scheduled_period_filter,
)
from apps.admin_panel.models import Notification
from apps.admin_panel.services.pos import get_available_cars_for_range
from apps.admin_panel.views.bookings import BookingListPartialView
from apps.bookings.models import Booking, Penalty, PickupLocation
from apps.bookings.services.advance_booking_service import AdvanceBookingService
from apps.rentals.models import Car, CarInstance, Driver


@override_settings(
    CACHES={"default": {"BACKEND": "django.core.cache.backends.dummy.DummyCache"}}
)
class PerformanceQueryRegressionTests(TestCase):
    """Lock in strict query-count ceilings and O(1) scaling across core views and APIs."""

    def setUp(self):
        self.staff_group = Group.objects.create(name="Staff")
        self.staff = User.objects.create_user(
            username="perf_staff", password="password123", is_staff=True
        )
        self.staff.groups.add(self.staff_group)
        self.staff2 = User.objects.create_user(
            username="perf_staff_2", password="password123", is_staff=True
        )
        self.staff2.groups.add(self.staff_group)

        self.customer = User.objects.create_user(
            username="perf_customer", password="password123"
        )
        self.customer.profile.status = "Verified"
        self.customer.profile.save(update_fields=["status"])

        self.location = PickupLocation.objects.create(
            name="HQ", latitude=14.5995, longitude=120.9842
        )
        self.driver = Driver.objects.create(
            first_name="Juan",
            last_name="Dela Cruz",
            phone_number="09171234567",
            status=Driver.Status.AVAILABLE,
        )

        self.client = Client()
        self.staff_client = Client()
        self.client.force_login(self.customer)
        self.staff_client.force_login(self.staff)

    def _create_car_with_instances(self, idx, *, instance_count=2, status=CarInstance.Status.AVAILABLE):
        car = Car.objects.create(
            name=f"Perf Car {idx}",
            brand=Car.Brand.TOYOTA,
            category=Car.Category.SEDAN,
            fuel_type=Car.FuelType.GASOLINE,
            transmission=Car.Transmission.AUTOMATIC,
            mileage=10000,
            seats=5,
            price=Decimal("2000.00"),
        )
        instances = [
            CarInstance.objects.create(
                car=car,
                plate_number=f"PRF-{idx}-{j}",
                mileage=5000 + j * 100,
                status=status,
            )
            for j in range(instance_count)
        ]
        return car, instances

    def _create_booking(
        self,
        car,
        *,
        user=None,
        car_instance=None,
        status=Booking.Status.PENDING,
        pickup_date=None,
        return_date=None,
        driver=None,
    ):
        pickup = pickup_date or date(2026, 12, 20)
        ret = return_date or (pickup + timedelta(days=2))
        return Booking.objects.create(
            user=user,
            guest_name=None if user else "Walk In Guest",
            guest_contact=None if user else "09170000000",
            car=car,
            car_instance=car_instance,
            driver=driver,
            pickup_date=pickup,
            return_date=ret,
            pickup_time=time(9, 0),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.COUNTER_PAYMENT,
            daily_rate=car.price,
            number_of_days=max(1, (ret - pickup).days),
            status=status,
        )

    def test_public_catalog_filter_and_search_constant_queries(self):
        for i in range(2):
            self._create_car_with_instances(i)

        with CaptureQueriesContext(connection) as q_home_2:
            resp = self.client.get(reverse("home"))
            self.assertEqual(resp.status_code, 200)
        with CaptureQueriesContext(connection) as q_filter_2:
            resp = self.client.get(reverse("filter_cars"), {"brand": Car.Brand.TOYOTA})
            self.assertEqual(resp.status_code, 200)
        with CaptureQueriesContext(connection) as q_search_2:
            resp = self.client.get(reverse("search_cars"), {"search": "Perf"})
            self.assertEqual(resp.status_code, 200)

        for i in range(2, 6):
            self._create_car_with_instances(i)

        with self.assertNumQueries(len(q_home_2)):
            resp = self.client.get(reverse("home"))
            self.assertEqual(resp.status_code, 200)
        with self.assertNumQueries(len(q_filter_2)):
            resp = self.client.get(reverse("filter_cars"), {"brand": Car.Brand.TOYOTA})
            self.assertEqual(resp.status_code, 200)
        with self.assertNumQueries(len(q_search_2)):
            resp = self.client.get(reverse("search_cars"), {"search": "Perf"})
            self.assertEqual(resp.status_code, 200)

    def test_admin_fleet_management_constant_queries(self):
        for i in range(2):
            self._create_car_with_instances(i, instance_count=2)

        with CaptureQueriesContext(connection) as q_small:
            resp = self.staff_client.get(reverse("car_list_partial", args=["available"]))
            self.assertEqual(resp.status_code, 200)

        for i in range(2, 6):
            self._create_car_with_instances(i, instance_count=3)

        with self.assertNumQueries(len(q_small)):
            resp = self.staff_client.get(reverse("car_list_partial", args=["available"]))
            self.assertEqual(resp.status_code, 200)

    def test_customer_booking_list_constant_queries(self):
        # Warm up throttled auto-cancel check so both measurements hit the same steady state
        self.client.get(reverse("booking_list"))

        for i in range(2):
            car, instances = self._create_car_with_instances(
                i, instance_count=1, status=CarInstance.Status.IN_USE
            )
            self._create_booking(
                car,
                user=self.customer,
                car_instance=instances[0],
                status=Booking.Status.PAID,
                driver=self.driver,
            )

        with CaptureQueriesContext(connection) as q_small:
            resp = self.client.get(reverse("booking_list"))
            self.assertEqual(resp.status_code, 200)

        for i in range(2, 5):
            car, instances = self._create_car_with_instances(
                i, instance_count=1, status=CarInstance.Status.IN_USE
            )
            self._create_booking(
                car,
                user=self.customer,
                car_instance=instances[0],
                status=Booking.Status.PAID,
                driver=self.driver,
            )

        with self.assertNumQueries(len(q_small)):
            resp = self.client.get(reverse("booking_list"))
            self.assertEqual(resp.status_code, 200)

    def test_admin_booking_list_constant_queries_and_accounts_paginated(self):
        for i in range(2):
            car, instances = self._create_car_with_instances(
                i, instance_count=1, status=CarInstance.Status.BOOKED
            )
            self._create_booking(
                car,
                user=self.customer,
                car_instance=instances[0],
                status=Booking.Status.PAID,
                driver=self.driver,
            )

        with CaptureQueriesContext(connection) as q_small:
            resp = self.staff_client.get(reverse("booking_list_partial", args=["pickups"]))
            self.assertEqual(resp.status_code, 200)

        for i in range(2, 6):
            car, instances = self._create_car_with_instances(
                i, instance_count=1, status=CarInstance.Status.BOOKED
            )
            self._create_booking(
                car,
                user=self.customer,
                car_instance=instances[0],
                status=Booking.Status.PAID,
                driver=self.driver,
            )

        with self.assertNumQueries(len(q_small)):
            resp = self.staff_client.get(reverse("booking_list_partial", args=["pickups"]))
            self.assertEqual(resp.status_code, 200)

        # Accounts tab returns a paginated Page object (page size 25)
        for idx in range(30):
            User.objects.create_user(username=f"acct_user_{idx}", password="pw")
        req = RequestFactory().get("/admin_panel/adminBookings/list/accounts/?page=2")
        req.user = self.staff
        with patch("apps.admin_panel.views.bookings.render") as mock_render:
            mock_render.return_value = None
            BookingListPartialView().get(req, tab="accounts")
            context = mock_render.call_args.args[2]
            self.assertEqual(context["users"].number, 2)
            self.assertEqual(context["users"].paginator.per_page, 25)

    def test_pos_available_cars_and_advance_eligibility_batched_queries(self):
        for i in range(5):
            self._create_car_with_instances(i, instance_count=3)

        start = date(2026, 12, 20)
        end = date(2026, 12, 22)
        with self.assertNumQueries(2):
            cars = get_available_cars_for_range(start, end)
            self.assertEqual(len(cars), 5)

        car, _ = self._create_car_with_instances(99, instance_count=6)
        with self.assertNumQueries(2):
            result = AdvanceBookingService.check_advance_eligibility(car, start, end)
            self.assertTrue(result["is_eligible"])
            self.assertEqual(len(result["eligible_instances"]), 6)

    def test_reports_panel_and_excel_export_constant_queries_with_penalties(self):
        for i in range(2):
            car, instances = self._create_car_with_instances(i, instance_count=1)
            b = self._create_booking(
                car,
                user=self.customer,
                car_instance=instances[0],
                status=Booking.Status.PENALTY,
            )
            Penalty.objects.create(booking=b, amount=Decimal("500.00"), name="Late")

        with CaptureQueriesContext(connection) as q_panel_2:
            resp = self.staff_client.get(reverse("reports_panel"))
            self.assertEqual(resp.status_code, 200)
        with CaptureQueriesContext(connection) as q_export_2:
            resp = self.staff_client.get(reverse("export_bookings_xlsx"))
            self.assertEqual(resp.status_code, 200)

        for i in range(2, 6):
            car, instances = self._create_car_with_instances(i, instance_count=1)
            b = self._create_booking(
                car,
                user=self.customer,
                car_instance=instances[0],
                status=Booking.Status.PENALTY,
            )
            Penalty.objects.create(booking=b, amount=Decimal("500.00"), name="Late")

        with self.assertNumQueries(len(q_panel_2)):
            resp = self.staff_client.get(reverse("reports_panel"))
            self.assertEqual(resp.status_code, 200)
        with self.assertNumQueries(len(q_export_2)):
            resp = self.staff_client.get(reverse("export_bookings_xlsx"))
            self.assertEqual(resp.status_code, 200)
            wb = load_workbook(BytesIO(resp.content))
            rows = list(wb.active.iter_rows(min_row=2, values_only=True))
            self.assertEqual(len(rows), 6)

    def test_admin_dashboard_single_kpi_aggregate_query(self):
        car, instances = self._create_car_with_instances(1, instance_count=1)
        self._create_booking(
            car, user=self.customer, car_instance=instances[0], status=Booking.Status.PAID
        )
        with CaptureQueriesContext(connection) as ctx:
            resp = self.staff_client.get(reverse("adminReport"))
            self.assertEqual(resp.status_code, 200)
        kpi_queries = [
            q["sql"]
            for q in ctx.captured_queries
            if "bookings_booking" in q["sql"] and "SUM(" in q["sql"]
        ]
        # Exactly 1 conditional aggregate query for all 6 KPIs
        self.assertEqual(len(kpi_queries), 1)

    def test_signals_and_bulk_staff_notifications(self):
        car, instances = self._create_car_with_instances(1, instance_count=1)
        booking = self._create_booking(
            car,
            user=self.customer,
            car_instance=instances[0],
            status=Booking.Status.PENDING_CONFIRMATION,
        )

        # Booking pre_save skips SELECT when status is not in update_fields
        booking.penalty_status = "unpaid"
        with self.assertNumQueries(1):
            booking.save(update_fields=["penalty_status"])

        # User post_save skips Profile save on login (update_fields=["last_login"])
        self.customer.last_login = timezone.now()
        with self.assertNumQueries(1):
            self.customer.save(update_fields=["last_login"])

        # cancel_advance_booking uses bulk_create for staff notifications
        with CaptureQueriesContext(connection) as ctx:
            ok = AdvanceBookingService.cancel_advance_booking(booking, reason="Test")
            self.assertTrue(ok)
        notif_inserts = [
            q["sql"]
            for q in ctx.captured_queries
            if "INSERT INTO" in q["sql"] and "admin_panel_notification" in q["sql"]
        ]
        self.assertEqual(len(notif_inserts), 1)
        self.assertEqual(Notification.objects.filter(user__is_staff=True).count(), 2)

    def test_extension_limit_and_occupied_dates_api_query_ceilings(self):
        car, instances = self._create_car_with_instances(
            1, instance_count=1, status=CarInstance.Status.IN_USE
        )
        booking = self._create_booking(
            car,
            user=self.customer,
            car_instance=instances[0],
            status=Booking.Status.PAID,
            pickup_date=date(2026, 12, 15),
            return_date=date(2026, 12, 18),
        )

        # Session + User + Booking + single combined earliest_blocking query = 4 queries
        with self.assertNumQueries(4):
            resp = self.client.get(reverse("get_extension_limit", args=[booking.pk]))
            self.assertEqual(resp.status_code, 200)
            self.assertTrue(resp.json()["can_extend"])

        # Car + inventory count + active_bookings + global_pickup_dates + is_in_use exists (+ auth/session)
        with CaptureQueriesContext(connection) as q_occ:
            resp = self.client.get(reverse("get_occupied_dates", args=[car.pk]))
            self.assertEqual(resp.status_code, 200)
            self.assertTrue(resp.json()["success"])
        self.assertLessEqual(len(q_occ), 8)

    def test_sargable_date_filters_on_fixed_dates(self):
        car, _ = self._create_car_with_instances(1, instance_count=1)
        b_dec = self._create_booking(
            car,
            user=self.customer,
            status=Booking.Status.COMPLETED,
            pickup_date=date(2026, 12, 14),
            return_date=date(2026, 12, 16),
        )
        b_nov = self._create_booking(
            car,
            user=self.customer,
            status=Booking.Status.COMPLETED,
            pickup_date=date(2026, 11, 10),
            return_date=date(2026, 11, 12),
        )
        tz = timezone.get_current_timezone()
        Booking.objects.filter(pk=b_dec.pk).update(
            created_at=timezone.make_aware(datetime(2026, 12, 14, 10, 0), tz)
        )
        Booking.objects.filter(pk=b_nov.pk).update(
            created_at=timezone.make_aware(datetime(2026, 11, 10, 10, 0), tz)
        )

        fixed_today = date(2026, 12, 14)
        self.assertEqual(
            list(apply_created_period_filter(Booking.objects.all(), "today", fixed_today)),
            [b_dec],
        )
        self.assertEqual(
            list(apply_created_period_filter(Booking.objects.all(), "month", fixed_today)),
            [b_dec],
        )
        self.assertEqual(
            list(
                apply_scheduled_period_filter(
                    Booking.objects.all(), "month", fixed_today, "pickup_date"
                )
            ),
            [b_dec],
        )
        self.assertEqual(
            list(
                apply_report_filters(
                    Booking.objects.all(),
                    {"start_date": date(2026, 12, 1), "end_date": date(2026, 12, 31)},
                )
            ),
            [b_dec],
        )
