"""Workflow integrity, rollback atomicity, and walk-in support tests (#16)."""

import json
from datetime import date, time, timedelta
from decimal import Decimal

from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse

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

        # Delinquent action on walk-in booking with PENALTY status
        walkin_pickup.status = Booking.Status.PENALTY
        walkin_pickup.penalty_amount = Decimal("1000.00")
        walkin_pickup.penalty_status = "unpaid"
        walkin_pickup.save(update_fields=["status", "penalty_amount", "penalty_status"])

        delinq_resp = self.client.post(
            reverse("mark_delinquent", args=[walkin_pickup.pk])
        )
        self.assertEqual(delinq_resp.status_code, 204)
        walkin_pickup.refresh_from_db()
        self.instance.refresh_from_db()
        self.assertEqual(walkin_pickup.status, Booking.Status.COMPLETED)
        self.assertEqual(self.instance.status, CarInstance.Status.AVAILABLE)
