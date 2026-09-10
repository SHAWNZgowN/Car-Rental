import uuid
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from apps.bookings.models import Booking, Payment, PickupLocation
from apps.rentals.models import Car, CarInstance

User = get_user_model()


class CustomerDashboardFlowTests(TestCase):
    """End-to-end verification of customer dashboard views and modals."""

    def setUp(self):
        self.customer = User.objects.create_user(
            username="customer1@example.com",
            email="customer1@example.com",
            password="pass",
            first_name="Juan",
            last_name="Dela Cruz",
        )
        self.other_customer = User.objects.create_user(
            username="customer2@example.com",
            email="customer2@example.com",
            password="pass",
        )
        self.car = Car.objects.create(
            name="Vios Test",
            brand=Car.Brand.TOYOTA,
            category=Car.Category.SEDAN,
            fuel_type=Car.FuelType.GASOLINE,
            transmission=Car.Transmission.AUTOMATIC,
            mileage=12000,
            seats=5,
            price=Decimal("2000.00"),
        )
        self.instance = CarInstance.objects.create(
            car=self.car,
            plate_number="DASH-123",
            mileage=12000,
            status=CarInstance.Status.BOOKED,
        )
        self.location = PickupLocation.objects.create(
            name="Manila Hub", latitude=14.59, longitude=120.98
        )
        today = timezone.localdate()
        self.booking = Booking.objects.create(
            user=self.customer,
            car=self.car,
            car_instance=self.instance,
            pickup_date=today,
            return_date=today + timedelta(days=2),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.ONLINE_PAYMENT,
            daily_rate=Decimal("2000.00"),
            number_of_days=2,
            total_price=Decimal("4000.00"),
            grand_total=Decimal("4000.00"),
            status=Booking.Status.PAID,
        )
        self.client = Client()

    def test_customer_booking_list_view(self):
        self.client.force_login(self.customer)
        resp = self.client.get(reverse("booking_list"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Vios Test")

    def test_customer_booking_detail_modal(self):
        self.client.force_login(self.customer)
        resp = self.client.get(
            reverse("user_booking_detail_modal", args=[self.booking.id])
        )
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, f"Booking ID: {self.booking.id}")

    def test_customer_cannot_view_other_user_booking_detail_modal(self):
        self.client.force_login(self.other_customer)
        resp = self.client.get(
            reverse("user_booking_detail_modal", args=[self.booking.id])
        )
        self.assertEqual(resp.status_code, 404)

    def test_customer_view_receipt(self):
        payment = Payment.objects.create(
            booking=self.booking,
            amount=Decimal("4000.00"),
            status=Payment.PaymentStatus.SUCCEEDED,
            payment_intent_id="pi_receipt_test_123",
            receipt_number=uuid.uuid4(),
        )
        self.client.force_login(self.customer)
        resp = self.client.get(reverse("view_receipt", args=[self.booking.id]))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Payment Receipt")
        self.assertContains(resp, str(payment.receipt_number))

    def test_customer_booking_list_history_tab(self):
        self.client.force_login(self.customer)
        resp = self.client.get(f"{reverse('booking_list')}?tab=history")
        self.assertEqual(resp.status_code, 200)
