import json
from datetime import time, timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.bookings.models import Booking, BookingExtension, PickupLocation
from apps.bookings.services.assignment import assign_car_instance_to_booking
from apps.bookings.services.cancellations import cancel_booking_logic
from apps.bookings.services.extensions import finalize_extension
from apps.rentals.models import Car, CarInstance, Driver

S = Booking.Status


class AvailabilityFixture(TestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.user = User.objects.create_user("cust", password="x")
        self.other = User.objects.create_user("other", password="x")
        self.car = Car.objects.create(
            name="Vios",
            brand=Car.Brand.TOYOTA,
            category=Car.Category.SEDAN,
            fuel_type=Car.FuelType.GASOLINE,
            transmission=Car.Transmission.AUTOMATIC,
            mileage=0,
            seats=5,
            price=Decimal("1000.00"),
        )
        self.inst = CarInstance.objects.create(
            car=self.car, plate_number="AAA111", mileage=1, status=CarInstance.Status.AVAILABLE
        )
        self.loc = PickupLocation.objects.create(name="HQ")

    def book(self, status, start, end, user=None, **kw):
        kw.setdefault("payment_method", Booking.PaymentMethod.COUNTER_PAYMENT)
        return Booking.objects.create(
            user=user or self.user,
            car=self.car,
            pickup_date=self.today + timedelta(days=start),
            return_date=self.today + timedelta(days=end),
            pickup_time=time(9, 0),
            pickup_location=self.loc,
            daily_rate=self.car.price,
            number_of_days=max(end - start, 1),
            status=status,
            **kw,
        )

    def count(self, start, end, **kw):
        return self.car.get_available_count_for_dates(
            self.today + timedelta(days=start), self.today + timedelta(days=end), **kw
        )


class CarAvailabilityTests(AvailabilityFixture):
    def test_overdue_penalty_rental_blocks_any_dates(self):
        self.book(S.PENALTY, -10, -5, car_instance=self.inst)
        self.assertEqual(self.count(20, 22), 0)

    def test_pending_confirmation_shadow_lock_blocks(self):
        self.book(S.PENDING_CONFIRMATION, 10, 12, blocks_car_instance=self.inst)
        self.assertEqual(self.count(10, 12), 0)

    def test_future_assigned_booking_blocks(self):
        self.book(S.PAID, 10, 12, car_instance=self.inst)
        self.assertEqual(self.count(11, 13), 0)
        self.assertEqual(self.count(11, 13, exclude_booking_pk=Booking.objects.get().pk), 1)

    @override_settings(ADVANCE_BOOKING_TURNAROUND_HOURS=12)
    def test_sub_day_turnaround_rounds_up_to_one_day(self):
        self.book(S.PAID, 1, 5)
        self.assertEqual(self.count(5, 7), 0)  # same-day turnover blocked
        self.assertEqual(self.count(6, 8), 1)

    @override_settings(ADVANCE_BOOKING_TURNAROUND_HOURS=36)
    def test_36h_turnaround_is_two_days_not_one(self):
        self.book(S.PAID, 1, 5)
        self.assertEqual(self.count(6, 8), 0)
        self.assertEqual(self.count(7, 9), 1)

    def test_will_be_available_by_blocked_by_penalty_and_future_booking(self):
        penalty = self.book(S.PENALTY, -10, -5, car_instance=self.inst)
        self.assertEqual(self.inst.will_be_available_by(self.today + timedelta(days=30)), (False, penalty))
        penalty.delete()
        future = self.book(S.PAID, 10, 12, car_instance=self.inst)
        ok, found = self.inst.will_be_available_by(self.today + timedelta(days=11))
        self.assertFalse(ok)
        self.assertEqual(found, future)


class DriverAvailabilityTests(AvailabilityFixture):
    def setUp(self):
        super().setUp()
        self.driver = Driver.objects.create(first_name="D", last_name="One", phone_number="1")

    def free(self, start, end):
        return self.driver.is_available_for_dates(
            self.today + timedelta(days=start), self.today + timedelta(days=end)
        )

    def test_driver_overlap_prevented_for_pending_confirmation(self):
        self.book(S.PENDING_CONFIRMATION, 10, 12, driver=self.driver)
        self.assertFalse(self.free(11, 13))
        self.assertEqual(
            Driver.get_available_drivers(
                self.today + timedelta(days=11), self.today + timedelta(days=13)
            ).count(),
            0,
        )

    def test_overdue_penalty_blocks_driver(self):
        self.book(S.PENALTY, -10, -5, driver=self.driver)
        self.assertFalse(self.free(20, 22))

    @override_settings(ADVANCE_BOOKING_TURNAROUND_HOURS=24)
    def test_turnaround_buffer_applies_to_driver(self):
        self.book(S.PAID, 1, 5, driver=self.driver)
        self.assertFalse(self.free(5, 7))
        self.assertTrue(self.free(6, 8))


class CustomerEligibilityTests(AvailabilityFixture):
    def test_pending_confirmation_blocks_new_booking(self):
        self.book(S.PENDING_CONFIRMATION, 10, 12)
        self.assertFalse(self.user.profile.can_book())

    def test_unassigned_paid_booking_blocks_new_booking(self):
        self.book(S.PAID, 1, 3, car_instance=None)
        self.assertFalse(self.user.profile.can_book())


class ShadowLockTests(AvailabilityFixture):
    def setUp(self):
        super().setUp()
        self.inst2 = CarInstance.objects.create(
            car=self.car, plate_number="BBB222", mileage=999, status=CarInstance.Status.AVAILABLE
        )

    def test_shadow_lock_held_across_pending_and_approved(self):
        adv = self.book(S.PENDING_CONFIRMATION, 10, 12, user=self.other, blocks_car_instance=self.inst)
        start, end = adv.pickup_date, adv.return_date
        for status in (S.PENDING_CONFIRMATION, S.PENDING, S.APPROVED):
            Booking.objects.filter(pk=adv.pk).update(status=status)
            found = Booking.objects.find_available_instance(
                self.car, pickup_date=start, return_date=end
            )
            self.assertEqual(found, self.inst2, status)

    def test_assignment_skips_other_bookings_shadow_lock(self):
        self.book(S.PENDING, 10, 12, user=self.other, blocks_car_instance=self.inst)
        mine = self.book(S.PENDING, 10, 12)
        ok, _ = assign_car_instance_to_booking(mine)
        self.assertTrue(ok)
        self.assertEqual(mine.car_instance, self.inst2)

    def test_assignment_uses_own_shadow_lock_and_converts_it(self):
        mine = self.book(S.PENDING, 10, 12, blocks_car_instance=self.inst2)
        ok, _ = assign_car_instance_to_booking(mine)
        self.assertTrue(ok)
        mine.refresh_from_db()
        self.assertEqual(mine.car_instance, self.inst2)
        self.assertIsNone(mine.blocks_car_instance)

    def test_auto_cancellation_clears_shadow_lock(self):
        adv = self.book(S.APPROVED, 10, 12, blocks_car_instance=self.inst)
        self.assertTrue(cancel_booking_logic(adv))
        adv.refresh_from_db()
        self.assertEqual(adv.status, S.CANCELED)
        self.assertIsNone(adv.blocks_car_instance)


class ExtensionTests(AvailabilityFixture):
    def setUp(self):
        super().setUp()
        self.inst.status = CarInstance.Status.IN_USE
        self.inst.save()
        self.active = self.book(S.PAID, -2, 2, car_instance=self.inst)
        self.client = Client()
        self.client.force_login(self.user)

    def request(self, days):
        new = (self.active.return_date + timedelta(days=days)).isoformat()
        return self.client.post(
            reverse("request_extension", args=[self.active.pk]),
            data=json.dumps({"new_return_date": new}),
            content_type="application/json",
        )

    def extension(self, **kw):
        kw.setdefault("status", BookingExtension.Status.RESERVED)
        kw.setdefault("reserved_until", timezone.now() + timedelta(minutes=15))
        return BookingExtension.objects.create(
            booking=self.active,
            previous_return_date=self.active.return_date,
            new_return_date=self.active.return_date + timedelta(days=2),
            number_of_days=2,
            subtotal=Decimal("2000"),
            total=Decimal("2000"),
            **kw,
        )

    def test_request_rejects_beyond_max_extension_days(self):
        self.assertEqual(self.request(2).status_code, 200)
        with override_settings(MAX_EXTENSION_DAYS=3):
            r = self.request(4)
        self.assertEqual(r.status_code, 400)
        self.assertIn("cannot exceed", r.json()["error"])

    def test_request_rejects_turnaround_buffer_conflict(self):
        self.book(S.PENDING_CONFIRMATION, 5, 7, user=self.other, blocks_car_instance=self.inst)
        # 3 days out would end the day before the next pickup: inside the 1-day buffer
        self.assertEqual(self.request(3).status_code, 400)

    def test_request_rejects_user_future_booking(self):
        self.book(S.PENDING, 20, 22)
        r = self.request(2)
        self.assertEqual(r.status_code, 400)
        self.assertIn("another booking", r.json()["error"])

    def test_finalize_rejects_cancelled_extension(self):
        ext = self.extension(status=BookingExtension.Status.CANCELLED)
        with self.assertRaises(ValueError):
            finalize_extension(ext.pk, "pi_1")

    def test_finalize_expired_reservation_is_cancelled_and_persisted(self):
        ext = self.extension(reserved_until=timezone.now() - timedelta(minutes=1))
        with self.assertRaises(ValueError):
            finalize_extension(ext.pk, "pi_1")
        ext.refresh_from_db()
        self.assertEqual(ext.status, BookingExtension.Status.CANCELLED)

    def test_finalize_conflict_persists_failed_status(self):
        ext = self.extension()
        self.book(S.PENDING_CONFIRMATION, 3, 6, user=self.other, blocks_car_instance=self.inst)
        with self.assertRaises(ValueError):
            finalize_extension(ext.pk, "pi_1")
        ext.refresh_from_db()
        self.assertEqual(ext.status, BookingExtension.Status.FAILED)
        self.active.refresh_from_db()
        self.assertEqual(self.active.return_date, self.today + timedelta(days=2))

    def test_finalize_success_extends_booking(self):
        ext = self.extension()
        finalize_extension(ext.pk, "pi_1")
        ext.refresh_from_db()
        self.active.refresh_from_db()
        self.assertEqual(ext.status, BookingExtension.Status.PAID)
        self.assertEqual(self.active.return_date, ext.new_return_date)
