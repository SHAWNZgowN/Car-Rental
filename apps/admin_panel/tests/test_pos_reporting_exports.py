import csv
import json
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from io import BytesIO, StringIO
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.contrib.auth.models import Group, User
from django.test import Client, RequestFactory, TestCase
from django.urls import reverse
from openpyxl import load_workbook

from apps.bookings.admin.actions import export_selected
from apps.bookings.models import Booking, PickupLocation
from apps.bookings.services.pricing import BookingPricingService
from apps.rentals.models import Car, CarInstance, Driver

MANILA = ZoneInfo("Asia/Manila")


def _next_weekday(target_weekday):
    """Return the next future date with the given weekday (0=Mon..6=Sun)."""
    today = date.today()
    days_ahead = (target_weekday - today.weekday()) % 7
    if days_ahead == 0:
        days_ahead = 7
    return today + timedelta(days=days_ahead)


class PosReportingExportTests(TestCase):
    def setUp(self):
        self.staff_group = Group.objects.create(name="Staff")
        self.staff_user = User.objects.create_user(
            username="staff_pos", password="password123", is_staff=True
        )
        self.staff_user.groups.add(self.staff_group)

        self.customer = User.objects.create_user(
            username="cust1",
            password="password123",
            first_name="=CMD|'/C calc'!A0",
            last_name="User",
        )

        self.car = Car.objects.create(
            name="Toyota Vios",
            brand=Car.Brand.TOYOTA,
            category=Car.Category.SEDAN,
            fuel_type=Car.FuelType.GASOLINE,
            transmission=Car.Transmission.AUTOMATIC,
            mileage=10000,
            seats=5,
            price=Decimal("2000.00"),
            driver_available=True,
            driver_price_per_day=Decimal("1500.00"),
            driver_weekend_rate=Decimal("2000.00"),
        )
        self.instance = CarInstance.objects.create(
            car=self.car,
            plate_number="POS-100",
            mileage=10000,
            status=CarInstance.Status.AVAILABLE,
        )
        self.driver = Driver.objects.create(
            first_name="Juan",
            last_name="Dela Cruz",
            status=Driver.Status.AVAILABLE,
        )
        self.location = PickupLocation.objects.create(
            name="Rental Office", latitude=14.5995, longitude=120.9842
        )

        self.client = Client()
        self.client.login(username="staff_pos", password="password123")

    def test_pos_quote_matches_saved_booking_for_weekend_driver_and_same_day(self):
        saturday = _next_weekday(5)
        monday = saturday + timedelta(days=2)  # Sat + Sun (2 weekend days)

        quote_resp = self.client.get(
            reverse("pos_calculate_price"),
            {
                "car_id": self.car.id,
                "start_date": saturday.isoformat(),
                "end_date": monday.isoformat(),
                "with_driver": "true",
            },
        )
        self.assertEqual(quote_resp.status_code, 200)
        # 2 * 2000 car + 2 * 2000 weekend driver = 8000.00
        self.assertContains(quote_resp, "8000.00")

        create_resp = self.client.post(
            reverse("pos_create_booking"),
            data=json.dumps(
                {
                    "guest_name": "Walk In",
                    "guest_contact": "09170000000",
                    "car_id": self.car.id,
                    "start_date": saturday.isoformat(),
                    "end_date": monday.isoformat(),
                    "with_driver": True,
                    "driver_id": self.driver.id,
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(create_resp.status_code, 200)
        booking = Booking.objects.get(pk=create_resp.json()["booking_id"])
        self.assertEqual(booking.driver_fee, Decimal("4000.00"))
        self.assertEqual(booking.grand_total, Decimal("8000.00"))

        # Same-day rental (1-day minimum) on a Saturday with driver
        same_day_resp = self.client.get(
            reverse("pos_calculate_price"),
            {
                "car_id": self.car.id,
                "start_date": saturday.isoformat(),
                "end_date": saturday.isoformat(),
                "with_driver": "true",
            },
        )
        self.assertEqual(same_day_resp.status_code, 200)
        # 1 * 2000 car + 1 * 2000 weekend driver = 4000.00
        self.assertContains(same_day_resp, "4000.00")

    def test_convenience_fee_uses_half_up_rounding(self):
        # 0.026 * 25 = 0.65; 0.026 * 125 = 3.25; test exact half-cent: 0.026 * 100.1923...
        # 2000.25 * 0.026 = 52.0065 -> 52.01; 2000.192... -> use 1000.50 * 0.026 = 26.013
        # Better: 100.50 * 0.026 = 2.613; 25.00 -> 0.65; 10.192...
        # Exact .xx5: 0.026 * 250 = 6.50; 0.026 * 1.25 = 0.0325; 0.026 * 0.50 = 0.013
        # 0.026 * 0.75 = 0.0195; 0.026 * 1.75 = 0.0455; 0.026 * 0.25 = 0.0065
        # Use price = 19.25 -> 19.25 * 0.026 = 0.5005 -> 0.50; price = 0.25 -> 0.0065 -> 0.01
        # Half-even vs half-up differs on .xx5 where second decimal is even: e.g. 0.025!
        # 0.026 * x = 0.025 -> not integer cents; 0.026 * 0.25 = 0.0065; 0.026 * 10.25 = 0.2665
        # 0.026 * 2.50 = 0.065 -> HALF_EVEN gives 0.06, HALF_UP gives 0.07!
        self.car.price = Decimal("2.50")
        self.car.save(update_fields=["price"])
        tomorrow = date.today() + timedelta(days=1)
        pricing = BookingPricingService.calculate_costs(
            self.car,
            {
                "pickup_date": tomorrow.isoformat(),
                "return_date": (tomorrow + timedelta(days=1)).isoformat(),
                "with_driver": False,
                "payment_method": Booking.PaymentMethod.ONLINE_PAYMENT,
            },
        )
        self.assertEqual(pricing["convenience_fee"], Decimal("0.07"))

    def test_pos_rejects_past_pickup_date_and_unavailable_driver(self):
        yesterday = date.today() - timedelta(days=1)
        tomorrow = date.today() + timedelta(days=1)

        past_resp = self.client.post(
            reverse("pos_create_booking"),
            data=json.dumps(
                {
                    "guest_name": "Past Guest",
                    "guest_contact": "09170000001",
                    "car_id": self.car.id,
                    "start_date": yesterday.isoformat(),
                    "end_date": tomorrow.isoformat(),
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(past_resp.status_code, 400)

        self.driver.status = Driver.Status.UNAVAILABLE
        self.driver.save(update_fields=["status"])
        driver_resp = self.client.post(
            reverse("pos_create_booking"),
            data=json.dumps(
                {
                    "guest_name": "Driver Guest",
                    "guest_contact": "09170000002",
                    "car_id": self.car.id,
                    "start_date": tomorrow.isoformat(),
                    "end_date": (tomorrow + timedelta(days=1)).isoformat(),
                    "with_driver": True,
                    "driver_id": self.driver.id,
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(driver_resp.status_code, 400)

    def test_revenue_data_scopes_monthly_to_single_year_and_excludes_unpaid_penalties(self):
        pickup = date.today() + timedelta(days=2)
        b_2025 = Booking.objects.create(
            user=self.customer,
            car=self.car,
            pickup_date=pickup,
            return_date=pickup + timedelta(days=1),
            pickup_time=time(9, 0),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.COUNTER_PAYMENT,
            daily_rate=Decimal("2000.00"),
            number_of_days=1,
            status=Booking.Status.PAID,
        )
        Booking.objects.filter(pk=b_2025.pk).update(
            created_at=datetime(2025, 3, 10, 10, 0, tzinfo=MANILA)
        )

        b_2026_unpaid_pen = Booking.objects.create(
            user=self.customer,
            car=self.car,
            pickup_date=pickup,
            return_date=pickup + timedelta(days=1),
            pickup_time=time(9, 0),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.COUNTER_PAYMENT,
            daily_rate=Decimal("3000.00"),
            number_of_days=1,
            status=Booking.Status.COMPLETED,
            penalty_amount=Decimal("500.00"),
            penalty_status="unpaid",
        )
        Booking.objects.filter(pk=b_2026_unpaid_pen.pk).update(
            created_at=datetime(2026, 3, 15, 10, 0, tzinfo=MANILA)
        )

        resp = self.client.get(reverse("revenue_data"), {"year": "2026"})
        self.assertEqual(resp.status_code, 200)
        payload = resp.json()
        # March 2026 should ONLY include 3000.00 (not 2025's 2000.00, and not unpaid 500.00 penalty)
        self.assertEqual(payload["monthly"][2], 3000.0)

    def test_reports_unknown_status_fallback_and_manila_week_boundary(self):
        pickup = date.today() + timedelta(days=2)
        paid_b = Booking.objects.create(
            user=self.customer,
            car=self.car,
            pickup_date=pickup,
            return_date=pickup + timedelta(days=1),
            pickup_time=time(9, 0),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.COUNTER_PAYMENT,
            daily_rate=Decimal("2000.00"),
            number_of_days=1,
            status=Booking.Status.PAID,
        )
        pending_b = Booking.objects.create(
            user=self.customer,
            car=self.car,
            pickup_date=pickup,
            return_date=pickup + timedelta(days=1),
            pickup_time=time(9, 0),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.COUNTER_PAYMENT,
            daily_rate=Decimal("2000.00"),
            number_of_days=1,
            status=Booking.Status.PENDING,
        )

        # Unknown status must not leak pending booking
        resp = self.client.get(reverse("reports_panel"), {"status": "pending"})
        self.assertEqual(resp.status_code, 200)
        booking_ids = [b.id for b in resp.context["page_obj"]]
        self.assertIn(paid_b.id, booking_ids)
        self.assertNotIn(pending_b.id, booking_ids)

        # Monday 00:30 Manila time must be included when querying date_range=week on Wednesday 15:00 Manila
        monday_early = datetime(2026, 3, 9, 0, 30, tzinfo=MANILA)
        wednesday_afternoon = datetime(2026, 3, 11, 15, 0, tzinfo=MANILA)
        Booking.objects.filter(pk=paid_b.pk).update(created_at=monday_early)

        with patch("apps.admin_panel.filters.timezone.now", return_value=wednesday_afternoon):
            week_resp = self.client.get(reverse("reports_panel"), {"date_range": "week"})
        self.assertIn(paid_b.id, [b.id for b in week_resp.context["page_obj"]])

    def test_xlsx_and_csv_exports_neutralize_formula_injection(self):
        evil_car = Car.objects.create(
            name="@SUM(1+1)",
            brand="@TOYOTA",
            category=Car.Category.SEDAN,
            fuel_type=Car.FuelType.GASOLINE,
            transmission=Car.Transmission.AUTOMATIC,
            mileage=5000,
            seats=5,
            price=Decimal("2000.00"),
        )
        pickup = date.today() + timedelta(days=2)
        b_guest = Booking.objects.create(
            user=None,
            guest_name="+1+2",
            guest_contact="09171111111",
            car=evil_car,
            pickup_date=pickup,
            return_date=pickup + timedelta(days=1),
            pickup_time=time(9, 0),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.COUNTER_PAYMENT,
            daily_rate=Decimal("2000.00"),
            number_of_days=1,
            status=Booking.Status.PAID,
        )
        b_user = Booking.objects.create(
            user=self.customer,
            car=evil_car,
            pickup_date=pickup,
            return_date=pickup + timedelta(days=1),
            pickup_time=time(9, 0),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.COUNTER_PAYMENT,
            daily_rate=Decimal("2000.00"),
            number_of_days=1,
            status=Booking.Status.PAID,
        )

        # Excel export
        xlsx_resp = self.client.get(reverse("export_bookings_xlsx"))
        self.assertEqual(xlsx_resp.status_code, 200)
        wb = load_workbook(BytesIO(xlsx_resp.content))
        ws = wb.active
        rows = list(ws.iter_rows(min_row=2, values_only=True))
        customer_cells = {r[0] for r in rows}
        car_cells = {r[1] for r in rows}
        self.assertIn("'+1+2", customer_cells)
        self.assertIn("'=CMD|'/C calc'!A0 User", customer_cells)
        self.assertEqual(car_cells, {"'@SUM(1+1)"})

        # CSV admin action export
        req = RequestFactory().get("/")
        csv_resp = export_selected(None, req, Booking.objects.filter(pk__in=[b_guest.pk, b_user.pk]))
        parsed = list(csv.reader(StringIO(csv_resp.content.decode("utf-8"))))
        csv_customers = {row[1] for row in parsed[1:]}
        csv_cars = {row[2] for row in parsed[1:]}
        self.assertIn("'+1+2", csv_customers)
        self.assertIn("'=CMD|'/C calc'!A0 User", csv_customers)
        self.assertTrue(all(c.startswith("'") for c in csv_cars))

    def test_xlsx_and_csv_exports_neutralize_leading_whitespace_and_newlines(self):
        from pathlib import Path

        from config.utils.sanitizers import sanitize_spreadsheet_cell

        for raw in (
            " =1+1",
            "   +CMD|' /C calc'!A0",
            " -2+3",
            " @SUM(1,2)",
            "\n=1+1",
            "\r\n+1+1",
            "\nHello",
        ):
            with self.subTest(raw=raw):
                self.assertEqual(sanitize_spreadsheet_cell(raw), f"'{raw}")
        self.assertEqual(sanitize_spreadsheet_cell("Toyota Vios"), "Toyota Vios")

        pickup = date.today() + timedelta(days=2)
        ws_booking = Booking.objects.create(
            user=None,
            guest_name=" =1+1",
            guest_contact="09172222222",
            car=self.car,
            pickup_date=pickup,
            return_date=pickup + timedelta(days=1),
            pickup_time=time(9, 0),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.COUNTER_PAYMENT,
            daily_rate=Decimal("2000.00"),
            number_of_days=1,
            status=Booking.Status.PAID,
        )
        nl_booking = Booking.objects.create(
            user=None,
            guest_name="\n+2+2",
            guest_contact="09173333333",
            car=self.car,
            pickup_date=pickup,
            return_date=pickup + timedelta(days=1),
            pickup_time=time(9, 0),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.COUNTER_PAYMENT,
            daily_rate=Decimal("2000.00"),
            number_of_days=1,
            status=Booking.Status.PAID,
        )

        xlsx_resp = self.client.get(reverse("export_bookings_xlsx"))
        self.assertEqual(xlsx_resp.status_code, 200)
        wb = load_workbook(BytesIO(xlsx_resp.content))
        rows = list(wb.active.iter_rows(min_row=2, values_only=True))
        customer_cells = {r[0] for r in rows}
        self.assertIn("' =1+1", customer_cells)
        self.assertIn("'\n+2+2", customer_cells)

        req = RequestFactory().get("/")
        csv_resp = export_selected(
            None, req, Booking.objects.filter(pk__in=[ws_booking.pk, nl_booking.pk])
        )
        parsed = list(csv.reader(StringIO(csv_resp.content.decode("utf-8"))))
        csv_customers = {row[1] for row in parsed[1:]}
        self.assertEqual(csv_customers, {"' =1+1", "'\n+2+2"})

        actions_src = (
            Path(__file__).resolve().parents[2] / "bookings" / "admin" / "actions.py"
        ).read_text(encoding="utf-8")
        self.assertNotIn("apps.admin_panel", actions_src)

    def test_pos_available_cars_excludes_penalty_pending_shadow_locks_and_buffers(self):
        from apps.admin_panel.services.pos import get_available_cars_for_range

        today = date.today()
        start = today + timedelta(days=10)
        end = today + timedelta(days=12)

        # Baseline: car is available
        self.assertEqual([c["id"] for c in get_available_cars_for_range(start, end)], [self.car.id])

        # 1. Overdue PENALTY blocks any future range
        pen = Booking.objects.create(
            user=self.customer,
            car=self.car,
            car_instance=self.instance,
            pickup_date=today - timedelta(days=5),
            return_date=today - timedelta(days=3),
            pickup_time=time(9, 0),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.COUNTER_PAYMENT,
            daily_rate=Decimal("2000.00"),
            number_of_days=2,
            status=Booking.Status.PENALTY,
        )
        self.assertEqual(get_available_cars_for_range(start, end), [])
        pen.delete()

        # 2. PENDING_CONFIRMATION shadow lock blocks overlapping range
        shadow = Booking.objects.create(
            user=self.customer,
            car=self.car,
            blocks_car_instance=self.instance,
            pickup_date=start,
            return_date=end,
            pickup_time=time(9, 0),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.COUNTER_PAYMENT,
            daily_rate=Decimal("2000.00"),
            number_of_days=2,
            status=Booking.Status.PENDING_CONFIRMATION,
        )
        self.assertEqual(get_available_cars_for_range(start, end), [])
        shadow.delete()

        # 3. PENDING booking + turnaround buffer blocks adjacent range
        pending = Booking.objects.create(
            user=self.customer,
            car=self.car,
            car_instance=self.instance,
            pickup_date=today + timedelta(days=7),
            return_date=today + timedelta(days=9),
            pickup_time=time(9, 0),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.COUNTER_PAYMENT,
            daily_rate=Decimal("2000.00"),
            number_of_days=2,
            status=Booking.Status.PENDING,
        )
        # 1 day after return_date=day 9 is inside 48h (2-day) turnaround buffer
        self.assertEqual(get_available_cars_for_range(start, end), [])
        pending.delete()
