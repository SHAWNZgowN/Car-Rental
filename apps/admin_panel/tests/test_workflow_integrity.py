"""Workflow integrity, rollback atomicity, and walk-in support tests (#16)."""

import json
from datetime import date, time, timedelta
from decimal import Decimal

from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse

from apps.admin_panel.models import Notification
from apps.bookings.models import Booking, Payment, Penalty, PickupLocation
from apps.rentals.models import Car, CarInstance, Driver


class AdminWorkflowIntegrityTests(TestCase):
    def setUp(self):
        self.staff_group = Group.objects.create(name="Staff")
        self.staff = User.objects.create_user(
            username="staff_int",
            email="staff_int@example.com",
            password="pass",
            is_staff=True,
        )
        self.staff.groups.add(self.staff_group)

        self.customer = User.objects.create_user(
            username="cust_int", email="cust_int@example.com", password="pass"
        )
        self.car = Car.objects.create(
            name="Fortuner",
            brand=Car.Brand.TOYOTA,
            category=Car.Category.SUV,
            fuel_type=Car.FuelType.DIESEL,
            transmission=Car.Transmission.AUTOMATIC,
            mileage=12000,
            seats=7,
            price=Decimal("3000.00"),
            driver_available=True,
            driver_price_per_day=Decimal("1500.00"),
            driver_weekend_rate=Decimal("2000.00"),
        )
        self.instance = CarInstance.objects.create(
            car=self.car,
            plate_number="INT-001",
            mileage=12000,
            status=CarInstance.Status.BOOKED,
        )
        self.location = PickupLocation.objects.create(
            name="Main Office", latitude=14.6, longitude=121.0
        )
        self.client.force_login(self.staff)

    def _make_booking(self, **overrides):
        today = date.today()
        defaults = {
            "user": self.customer,
            "car": self.car,
            "car_instance": self.instance,
            "pickup_date": today + timedelta(days=1),
            "return_date": today + timedelta(days=3),
            "pickup_time": time(9, 0),
            "pickup_location": self.location,
            "payment_method": Booking.PaymentMethod.COUNTER_PAYMENT,
            "daily_rate": Decimal("3000.00"),
            "number_of_days": 2,
            "status": Booking.Status.PAID,
        }
        defaults.update(overrides)
        return Booking.objects.create(**defaults)

    def test_invalid_state_transitions_rejected_without_mutation(self):
        completed = self._make_booking(status=Booking.Status.COMPLETED)
        self.instance.status = CarInstance.Status.AVAILABLE
        self.instance.save(update_fields=["status"])

        self.assertEqual(
            self.client.post(reverse("start_rental", args=[completed.pk])).status_code,
            400,
        )
        self.assertEqual(
            self.client.post(
                reverse("complete_rental", args=[completed.pk]), {"action": "ok"}
            ).status_code,
            400,
        )
        self.assertEqual(
            self.client.post(
                reverse("complete_booking_and_maintenance", args=[completed.pk])
            ).status_code,
            400,
        )
        self.assertEqual(
            self.client.post(
                reverse("decline_booking", args=[completed.pk]),
                {"custom_reason": "Too late"},
            ).status_code,
            400,
        )
        self.assertEqual(
            self.client.post(
                reverse("confirm_counter_payment", args=[completed.pk])
            ).status_code,
            400,
        )
        self.assertEqual(
            self.client.post(
                reverse("add_penalty", args=[completed.pk]),
                {"penalty_name[]": ["Scratch"], "penalty_amount[]": ["500.00"]},
            ).status_code,
            400,
        )

        completed.refresh_from_db()
        self.instance.refresh_from_db()
        self.assertEqual(completed.status, Booking.Status.COMPLETED)
        self.assertEqual(self.instance.status, CarInstance.Status.AVAILABLE)

    def test_complete_rental_invalid_action_rolls_back_cleanly(self):
        self.instance.status = CarInstance.Status.IN_USE
        self.instance.save(update_fields=["status"])
        booking = self._make_booking(status=Booking.Status.PAID)

        resp = self.client.post(
            reverse("complete_rental", args=[booking.pk]), {"action": "bogus"}
        )
        self.assertEqual(resp.status_code, 400)
        booking.refresh_from_db()
        self.instance.refresh_from_db()
        self.assertEqual(booking.status, Booking.Status.PAID)
        self.assertEqual(self.instance.status, CarInstance.Status.IN_USE)

    def test_add_penalty_invalid_decimal_preserves_existing_penalties(self):
        self.instance.status = CarInstance.Status.IN_USE
        self.instance.save(update_fields=["status"])
        booking = self._make_booking(
            status=Booking.Status.PENALTY,
            penalty_amount=Decimal("500.00"),
            penalty_status="unpaid",
        )
        existing = Penalty.objects.create(
            booking=booking, name="Existing Scratch", amount=Decimal("500.00")
        )

        resp = self.client.post(
            reverse("add_penalty", args=[booking.pk]),
            {"penalty_name[]": ["Bad Fee"], "penalty_amount[]": ["not-a-decimal"]},
        )
        self.assertEqual(resp.status_code, 400)
        self.assertTrue(Penalty.objects.filter(pk=existing.pk).exists())
        booking.refresh_from_db()
        self.assertEqual(booking.penalty_amount, Decimal("500.00"))

    def test_confirm_counter_payment_rolls_back_receipt_when_assignment_fails(self):
        self.instance.status = CarInstance.Status.MAINTENANCE
        self.instance.save(update_fields=["status"])
        booking = self._make_booking(
            status=Booking.Status.APPROVED, car_instance=None
        )

        resp = self.client.post(reverse("confirm_counter_payment", args=[booking.pk]))
        self.assertEqual(resp.status_code, 500)
        booking.refresh_from_db()
        self.assertEqual(booking.status, Booking.Status.APPROVED)
        self.assertFalse(Payment.objects.filter(booking=booking).exists())

    def test_pos_create_booking_rolls_back_orphan_when_no_vehicle_available(self):
        self.instance.status = CarInstance.Status.MAINTENANCE
        self.instance.save(update_fields=["status"])
        today = date.today()

        resp = self.client.post(
            reverse("pos_create_booking"),
            data=json.dumps(
                {
                    "guest_name": "Walk In",
                    "guest_contact": "09171234567",
                    "car_id": self.car.id,
                    "start_date": (today + timedelta(days=1)).isoformat(),
                    "end_date": (today + timedelta(days=2)).isoformat(),
                    "pickup_time": "09:00",
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(Booking.objects.filter(guest_name="Walk In").count(), 0)

    def test_decline_driver_booking_succeeds_without_available_drivers(self):
        driver = Driver.objects.create(
            first_name="Juan",
            last_name="Dela Cruz",
            phone_number="09170000001",
            status=Driver.Status.AVAILABLE,
        )
        booking = self._make_booking(
            status=Booking.Status.PENDING,
            car_instance=None,
            with_driver=True,
            driver=driver,
        )
        # Mark the only driver unavailable before declining
        driver.status = Driver.Status.UNAVAILABLE
        driver.save(update_fields=["status"])

        resp = self.client.post(
            reverse("decline_booking", args=[booking.pk]),
            {"custom_reason": "Schedule conflict"},
        )
        self.assertEqual(resp.status_code, 204)
        booking.refresh_from_db()
        driver.refresh_from_db()
        self.assertEqual(booking.status, Booking.Status.DECLINED)
        self.assertEqual(driver.status, Driver.Status.AVAILABLE)

    def test_walkin_booking_works_in_calendar_and_mark_delinquent(self):
        today = date.today()
        walkin_pickup = self._make_booking(
            user=None,
            guest_name="Walk In Guest",
            guest_contact="09179999999",
            status=Booking.Status.PAID,
            pickup_date=today + timedelta(days=1),
            return_date=today + timedelta(days=2),
        )
        pickup_resp = self.client.get(reverse("calendar_events"), {"mode": "pickups"})
        self.assertEqual(pickup_resp.status_code, 200)
        pickup_events = pickup_resp.json()["events"]
        self.assertTrue(
            any(
                e["extendedProps"]["customerName"] == "Walk In Guest"
                for e in pickup_events
            )
        )

        # Returns calendar with walk-in IN_USE
        self.instance.status = CarInstance.Status.IN_USE
        self.instance.save(update_fields=["status"])
        return_resp = self.client.get(reverse("calendar_events"), {"mode": "returns"})
        self.assertEqual(return_resp.status_code, 200)
        return_events = return_resp.json()["events"]
        self.assertTrue(
            any(
                e["extendedProps"]["customerName"] == "Walk In Guest"
                for e in return_events
            )
        )

        # Delinquent action on walk-in booking with PENALTY status (vehicle in maintenance)
        walkin_pickup.status = Booking.Status.PENALTY
        walkin_pickup.penalty_amount = Decimal("1000.00")
        walkin_pickup.penalty_status = "unpaid"
        walkin_pickup.save(update_fields=["status", "penalty_amount", "penalty_status"])
        self.instance.status = CarInstance.Status.MAINTENANCE
        self.instance.save(update_fields=["status"])

        delinq_resp = self.client.post(
            reverse("mark_delinquent", args=[walkin_pickup.pk])
        )
        self.assertEqual(delinq_resp.status_code, 204)
        walkin_pickup.refresh_from_db()
        self.instance.refresh_from_db()
        self.assertEqual(walkin_pickup.status, Booking.Status.COMPLETED)
        self.assertEqual(walkin_pickup.penalty_status, "delinquent")
        self.assertEqual(self.instance.status, CarInstance.Status.AVAILABLE)

    def test_delinquent_penalty_excluded_from_dashboard_chart_and_print_report(self):
        from django.utils import timezone

        today = timezone.localdate()
        self.instance.status = CarInstance.Status.IN_USE
        self.instance.save(update_fields=["status"])
        booking = self._make_booking(
            status=Booking.Status.PAID,
            pickup_date=today,
            return_date=today + timedelta(days=1),
            number_of_days=1,
            daily_rate=Decimal("3000.00"),
        )
        # Producer: add_penalty -> mark_delinquent
        add_resp = self.client.post(
            reverse("add_penalty", args=[booking.pk]),
            {"penalty_name[]": ["Damage"], "penalty_amount[]": ["1500.00"]},
        )
        self.assertEqual(add_resp.status_code, 204)
        delinq_resp = self.client.post(reverse("mark_delinquent", args=[booking.pk]))
        self.assertEqual(delinq_resp.status_code, 204)

        booking.refresh_from_db()
        self.assertEqual(booking.penalty_status, "delinquent")

        # Dashboard KPIs must count only grand_total (3000), NOT unpaid 1500 penalty
        dash_resp = self.client.get(reverse("adminReport"))
        self.assertEqual(dash_resp.status_code, 200)
        self.assertEqual(dash_resp.context["total_sales_year"], Decimal("3000.00"))
        self.assertEqual(dash_resp.context["total_sales_month"], Decimal("3000.00"))

        # Revenue chart API must exclude unpaid delinquent penalty
        chart_resp = self.client.get(
            reverse("revenue_data"), {"year": str(today.year)}
        )
        self.assertEqual(chart_resp.status_code, 200)
        self.assertEqual(chart_resp.json()["monthly"][today.month - 1], 3000.0)

        # Printed report must exclude unpaid delinquent penalty from totals
        print_resp = self.client.get(reverse("print_report"))
        self.assertEqual(print_resp.status_code, 200)
        self.assertEqual(print_resp.context["total_penalties"], Decimal("0.00"))
        self.assertEqual(print_resp.context["combined_total"], Decimal("3000.00"))

    def test_mark_delinquent_does_not_overwrite_active_or_reassigned_vehicle(self):
        # Case 1: Vehicle already left MAINTENANCE (e.g., IN_USE)
        self.instance.status = CarInstance.Status.IN_USE
        self.instance.save(update_fields=["status"])
        b1 = self._make_booking(
            status=Booking.Status.PENALTY,
            penalty_amount=Decimal("500.00"),
            penalty_status="unpaid",
        )
        resp = self.client.post(reverse("mark_delinquent", args=[b1.pk]))
        self.assertEqual(resp.status_code, 204)
        self.instance.refresh_from_db()
        self.assertEqual(self.instance.status, CarInstance.Status.IN_USE)

        # Case 2: Vehicle in MAINTENANCE but shadow-locked by another live booking
        self.instance.status = CarInstance.Status.MAINTENANCE
        self.instance.save(update_fields=["status"])
        other_user = User.objects.create_user(
            username="other_delinq", email="other_delinq@example.com", password="pass"
        )
        b2 = self._make_booking(
            status=Booking.Status.PENALTY,
            penalty_amount=Decimal("500.00"),
            penalty_status="unpaid",
        )
        self._make_booking(
            user=other_user,
            status=Booking.Status.PENDING_CONFIRMATION,
            car_instance=None,
            blocks_car_instance=self.instance,
        )
        resp2 = self.client.post(reverse("mark_delinquent", args=[b2.pk]))
        self.assertEqual(resp2.status_code, 204)
        self.instance.refresh_from_db()
        self.assertEqual(self.instance.status, CarInstance.Status.MAINTENANCE)

    def test_penalty_400_returns_text_plain_and_zero_penalty_clears_penalty_status(self):
        booking = self._make_booking(
            status=Booking.Status.PENALTY,
            penalty_amount=Decimal("500.00"),
            penalty_status="unpaid",
        )
        Penalty.objects.create(booking=booking, name="Scratch", amount=Decimal("500.00"))

        bad_resp = self.client.post(
            reverse("add_penalty", args=[booking.pk]),
            {"penalty_name[]": ["<script>alert(1)</script>"], "penalty_amount[]": ["-5"]},
        )
        self.assertEqual(bad_resp.status_code, 400)
        self.assertTrue(bad_resp["Content-Type"].startswith("text/plain"))

        zero_resp = self.client.post(
            reverse("add_penalty", args=[booking.pk]),
            {"penalty_name[]": [], "penalty_amount[]": []},
        )
        self.assertEqual(zero_resp.status_code, 204)
        booking.refresh_from_db()
        self.assertEqual(booking.status, Booking.Status.PAID)
        self.assertEqual(booking.penalty_amount, Decimal("0.00"))
        self.assertEqual(booking.penalty_status, "none")

    def test_savepoints_prevent_poisoned_transactions_on_best_effort_failures(self):
        from unittest.mock import patch

        from django.db import DatabaseError

        from apps.admin_panel.services.booking_actions import (
            approve_booking_workflow,
            assign_driver_workflow,
        )

        self.instance.status = CarInstance.Status.AVAILABLE
        self.instance.save(update_fields=["status"])
        booking = self._make_booking(status=Booking.Status.PENDING, car_instance=None)

        with patch(
            "apps.admin_panel.services.notifications.Notification.objects.create",
            side_effect=DatabaseError("simulated notification failure"),
        ):
            approve_booking_workflow(booking)

        booking.refresh_from_db()
        self.assertEqual(booking.status, Booking.Status.APPROVED)

        d1 = Driver.objects.create(
            first_name="A", last_name="One", phone_number="09170000011"
        )
        d2 = Driver.objects.create(
            first_name="B", last_name="Two", phone_number="09170000012"
        )
        booking.driver = d2
        booking.save(update_fields=["driver"])

        with patch.object(Driver, "save", side_effect=DatabaseError("driver save err")):
            assign_driver_workflow(booking, d1.pk)

        booking.refresh_from_db()
        self.assertEqual(booking.driver_id, d1.pk)

    def test_smart_handoff_handles_walkin_booking_without_user(self):
        self.instance.status = CarInstance.Status.MAINTENANCE
        self.instance.save(update_fields=["status"])
        walkin_waiting = self._make_booking(
            user=None,
            guest_name="Walk In Waiting",
            guest_contact="09178888888",
            status=Booking.Status.PENDING,
            car_instance=None,
            blocks_car_instance=self.instance,
        )
        resp = self.client.post(
            reverse("change_instance_status", args=[self.car.pk]),
            {"instance_id": str(self.instance.pk), "new_status": "available"},
        )
        self.assertEqual(resp.status_code, 200)
        walkin_waiting.refresh_from_db()
        self.instance.refresh_from_db()
        self.assertEqual(walkin_waiting.car_instance_id, self.instance.pk)
        self.assertEqual(self.instance.status, CarInstance.Status.BOOKED)

    def test_admin_booking_list_non_integer_page_never_500s(self):
        resp = self.client.get(
            reverse("booking_list_partial", args=["bookings"]), {"page": "abc"}
        )
        self.assertEqual(resp.status_code, 200)

    def test_unified_staff_authorization_across_admin_and_bookings(self):
        from apps.bookings.permissions import can_view_booking

        group_only_staff = User.objects.create_user(
            username="group_staff",
            email="group_staff@example.com",
            password="pass",
            is_staff=False,
        )
        group_only_staff.groups.add(self.staff_group)

        flag_only_staff = User.objects.create_user(
            username="flag_staff",
            email="flag_staff@example.com",
            password="pass",
            is_staff=True,
        )
        booking = self._make_booking(status=Booking.Status.PAID)

        for staff_actor in (group_only_staff, flag_only_staff):
            self.assertTrue(can_view_booking(staff_actor, booking))
            self.client.force_login(staff_actor)
            resp = self.client.get(reverse("adminReport"))
            self.assertEqual(resp.status_code, 200)

    def _make_active_and_queued_advance(self):
        today = date.today()
        self.instance.status = CarInstance.Status.IN_USE
        self.instance.save(update_fields=["status"])
        active = self._make_booking(
            status=Booking.Status.PAID,
            pickup_date=today - timedelta(days=1),
            return_date=today,
        )
        waiting_user = User.objects.create_user(
            username=f"adv_wait_{Booking.objects.count()}",
            email=f"adv_wait_{Booking.objects.count()}@example.com",
            password="pass",
        )
        advance = self._make_booking(
            user=waiting_user,
            car_instance=None,
            blocks_car_instance=self.instance,
            conflicting_with_active_booking=active,
            status=Booking.Status.PENDING_CONFIRMATION,
            is_advance_booking=True,
            pickup_date=today + timedelta(days=2),
            return_date=today + timedelta(days=4),
        )
        return active, advance

    def test_complete_rental_ok_wakes_queued_advance_booking(self):
        active, advance = self._make_active_and_queued_advance()

        resp = self.client.post(
            reverse("complete_rental", args=[active.pk]), {"action": "ok"}
        )
        self.assertEqual(resp.status_code, 204)
        active.refresh_from_db()
        self.instance.refresh_from_db()
        advance.refresh_from_db()
        self.assertEqual(active.status, Booking.Status.COMPLETED)
        self.assertEqual(self.instance.status, CarInstance.Status.AVAILABLE)
        self.assertEqual(advance.status, Booking.Status.PENDING)
        self.assertTrue(
            Notification.objects.filter(
                user=advance.user,
                related_booking_id=advance.pk,
                title="Your Reserved Car Has Returned!",
            ).exists()
        )

    def test_complete_rental_maintenance_guards_queued_advance_booking(self):
        for url_name, payload in (
            ("complete_rental", {"action": "maintenance"}),
            ("complete_booking_and_maintenance", {}),
        ):
            with self.subTest(endpoint=url_name):
                active, advance = self._make_active_and_queued_advance()
                resp = self.client.post(reverse(url_name, args=[active.pk]), payload)
                self.assertEqual(resp.status_code, 204)
                active.refresh_from_db()
                self.instance.refresh_from_db()
                advance.refresh_from_db()
                self.assertEqual(active.status, Booking.Status.COMPLETED)
                self.assertEqual(self.instance.status, CarInstance.Status.MAINTENANCE)
                self.assertEqual(advance.status, Booking.Status.PENDING_CONFIRMATION)
                self.assertFalse(
                    Notification.objects.filter(
                        user=advance.user,
                        related_booking_id=advance.pk,
                        title="Your Reserved Car Has Returned!",
                    ).exists()
                )

    def test_add_penalty_guards_queued_advance_booking(self):
        active, advance = self._make_active_and_queued_advance()

        resp = self.client.post(
            reverse("add_penalty", args=[active.pk]),
            {"penalty_name[]": ["Bumper Damage"], "penalty_amount[]": ["1500.00"]},
        )
        self.assertEqual(resp.status_code, 204)
        active.refresh_from_db()
        self.instance.refresh_from_db()
        advance.refresh_from_db()
        self.assertEqual(active.status, Booking.Status.PENALTY)
        self.assertEqual(self.instance.status, CarInstance.Status.MAINTENANCE)
        self.assertEqual(advance.status, Booking.Status.PENDING_CONFIRMATION)
        self.assertFalse(
            Notification.objects.filter(
                user=advance.user,
                related_booking_id=advance.pk,
                title="Your Reserved Car Has Returned!",
            ).exists()
        )
