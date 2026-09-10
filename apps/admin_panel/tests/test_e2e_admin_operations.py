from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from apps.admin_panel.models import Notification
from apps.bookings.models import Booking, PickupLocation
from apps.rentals.models import Car, CarInstance

User = get_user_model()


class AdminPanelE2EOperationsTests(TestCase):
    """End-to-end verification of admin panel workflows and operations."""

    def setUp(self):
        self.staff_group = Group.objects.create(name="Staff")
        self.staff_user = User.objects.create_user(
            username="admin_staff_user",
            email="staff_ops@example.com",
            password="staff_secure_password_123",
            is_staff=True,
        )
        self.staff_user.groups.add(self.staff_group)

        self.customer = User.objects.create_user(
            username="ops_customer",
            email="customer_ops@example.com",
            password="customer_password_123",
        )

        self.car = Car.objects.create(
            name="Innova E2E",
            brand=Car.Brand.TOYOTA,
            category=Car.Category.SUV,
            fuel_type=Car.FuelType.DIESEL,
            transmission=Car.Transmission.AUTOMATIC,
            mileage=20000,
            seats=7,
            price=Decimal("3500.00"),
        )
        self.instance = CarInstance.objects.create(
            car=self.car,
            plate_number="OPS-777",
            mileage=20000,
            status=CarInstance.Status.AVAILABLE,
        )
        self.location = PickupLocation.objects.create(
            name="North Hub", latitude=14.65, longitude=121.03
        )
        today = timezone.localdate()
        self.booking = Booking.objects.create(
            user=self.customer,
            car=self.car,
            pickup_date=today + timedelta(days=1),
            return_date=today + timedelta(days=3),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.ONLINE_PAYMENT,
            daily_rate=Decimal("3500.00"),
            number_of_days=2,
            total_price=Decimal("7000.00"),
            grand_total=Decimal("7000.00"),
            status=Booking.Status.PENDING,
        )
        self.client = Client()

    def test_unauthenticated_staff_redirected_to_login(self):
        resp = self.client.get(reverse("adminBookings"))
        self.assertEqual(resp.status_code, 302)
        self.assertIn(reverse("staff_login"), resp.url)

    def test_admin_bookings_dashboard_and_modal_view(self):
        self.client.force_login(self.staff_user)

        resp_dashboard = self.client.get(reverse("adminBookings"))
        self.assertEqual(resp_dashboard.status_code, 200)

        resp_modal = self.client.get(
            reverse("booking_detail_modal", args=[self.booking.id])
        )
        self.assertEqual(resp_modal.status_code, 200)
        self.assertContains(resp_modal, f"Booking ID: {self.booking.id}")

    def test_admin_fleet_views(self):
        self.client.force_login(self.staff_user)

        resp_cars_frame = self.client.get(reverse("adminCars"))
        self.assertEqual(resp_cars_frame.status_code, 200)

        resp_cars = self.client.get(reverse("car_list_partial", args=["available"]))
        self.assertEqual(resp_cars.status_code, 200)
        self.assertContains(resp_cars, "Innova E2E")

        resp_instances = self.client.get(
            reverse("car_instances_list", args=[self.car.id])
        )
        self.assertEqual(resp_instances.status_code, 200)
        self.assertContains(resp_instances, "OPS-777")

    def test_approve_start_and_complete_rental_lifecycle(self):
        self.client.force_login(self.staff_user)

        # 1. Staff approves pending booking
        approve_resp = self.client.post(
            reverse("approve_booking", args=[self.booking.id])
        )
        self.assertEqual(approve_resp.status_code, 204)
        self.booking.refresh_from_db()
        self.instance.refresh_from_db()
        self.assertEqual(self.booking.status, Booking.Status.APPROVED)
        self.assertEqual(self.booking.car_instance, self.instance)
        self.assertEqual(self.instance.status, CarInstance.Status.BOOKED)

        # 2. Transition booking to PAID (simulating payment) and start rental
        self.booking.status = Booking.Status.PAID
        self.booking.save(update_fields=["status"])

        start_resp = self.client.post(reverse("start_rental", args=[self.booking.id]))
        self.assertEqual(start_resp.status_code, 204)
        self.instance.refresh_from_db()
        self.assertEqual(self.instance.status, CarInstance.Status.IN_USE)

        # 3. Complete rental and mark car available
        complete_resp = self.client.post(
            reverse("complete_rental", args=[self.booking.id]),
            {"action": "ok"},
        )
        self.assertEqual(complete_resp.status_code, 204)
        self.booking.refresh_from_db()
        self.instance.refresh_from_db()
        self.assertEqual(self.booking.status, Booking.Status.COMPLETED)
        self.assertEqual(self.instance.status, CarInstance.Status.AVAILABLE)

    def test_decline_booking_releases_state(self):
        self.client.force_login(self.staff_user)

        resp = self.client.post(
            reverse("decline_booking", args=[self.booking.id]),
            {
                "custom_reason": "Vehicle under unexpected recall inspection",
            },
        )
        self.assertEqual(resp.status_code, 204)
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.status, Booking.Status.DECLINED)
        self.assertEqual(
            self.booking.decline_reason,
            "Vehicle under unexpected recall inspection",
        )

    def test_staff_notifications_mark_read(self):
        self.client.force_login(self.staff_user)

        notification = Notification.objects.create(
            user=self.staff_user,
            notification_type=Notification.NotificationType.BOOKING_PAID,
            title="Payment Received",
            message=f"Booking #{self.booking.id} has been paid.",
            link=reverse("adminBookings"),
        )
        self.assertFalse(notification.is_read)

        resp = self.client.post(
            reverse("mark_notification_read", args=[notification.id])
        )
        self.assertEqual(resp.status_code, 200)
        notification.refresh_from_db()
        self.assertTrue(notification.is_read)
