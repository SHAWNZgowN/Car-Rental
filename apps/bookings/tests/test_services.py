from datetime import date, time, timedelta
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone

from apps.bookings.models import Booking, PickupLocation
from apps.rentals.models import Car, CarInstance


class BookingsServicesArchitectureTests(TestCase):
    """Architectural tests enforcing Issue 7 acceptance criteria."""

    def test_no_service_file_exceeds_300_lines(self):
        """Acceptance criterion: No service file exceeds 300 lines."""
        services_dir = Path(__file__).resolve().parent.parent / "services"
        oversized_files = []

        for py_file in services_dir.glob("*.py"):
            with open(py_file, encoding="utf-8") as f:
                lines = f.readlines()
                if len(lines) > 300:
                    oversized_files.append((py_file.name, len(lines)))

        self.assertEqual(
            oversized_files,
            [],
            f"Service files exceeding 300 lines in apps/bookings/services: {oversized_files}",
        )

    def test_domain_services_exported_from_services_package(self):
        """Ensure all required domain services are exported."""
        import apps.bookings.services as services

        required_symbols = [
            "BookingIntakeService",
            "CustomerIntakeService",
            "BookingPricingService",
            "PayMongoGateway",
            "BookingPaymentService",
            "AdvanceBookingService",
            "AdvanceBookingLifecycleService",
        ]
        for symbol in required_symbols:
            self.assertTrue(
                hasattr(services, symbol),
                f"apps.bookings.services is missing exported symbol: {symbol}",
            )


class BookingPricingServiceTests(TestCase):
    """Unit tests for BookingPricingService."""

    def setUp(self):
        self.car = Car.objects.create(
            name="Toyota Vios 2023",
            brand=Car.Brand.TOYOTA,
            category=Car.Category.SEDAN,
            fuel_type=Car.FuelType.GASOLINE,
            transmission=Car.Transmission.AUTOMATIC,
            mileage=15000,
            seats=5,
            price=Decimal("2000.00"),
            driver_price_per_day=Decimal("1500.00"),
            driver_weekend_rate=Decimal("2000.00"),
        )

    def test_calculate_costs_basic_without_driver_counter_payment(self):
        from apps.bookings.services.pricing import BookingPricingService

        pricing = BookingPricingService.calculate_costs(
            self.car,
            {
                "pickup_date": "2026-09-14",  # Monday
                "return_date": "2026-09-17",  # Thursday (3 days)
                "with_driver": False,
                "payment_method": Booking.PaymentMethod.COUNTER_PAYMENT,
            },
        )
        self.assertEqual(pricing["number_of_days"], 3)
        self.assertEqual(pricing["total_price"], Decimal("6000.00"))
        self.assertEqual(pricing["driver_fee"], Decimal("0.00"))
        self.assertEqual(pricing["convenience_fee"], Decimal("0.00"))
        self.assertEqual(pricing["grand_total"], Decimal("6000.00"))

    def test_calculate_costs_with_driver_and_convenience_fee(self):
        from apps.bookings.services.pricing import BookingPricingService

        # Friday (weekday) to Monday (includes Friday, Saturday, Sunday = 1 weekday, 2 weekend days)
        pricing = BookingPricingService.calculate_costs(
            self.car,
            {
                "pickup_date": "2026-09-18",  # Friday
                "return_date": "2026-09-21",  # Monday (3 days)
                "with_driver": True,
                "payment_method": Booking.PaymentMethod.ONLINE_PAYMENT,
            },
        )
        self.assertEqual(pricing["number_of_days"], 3)
        self.assertEqual(pricing["weekday_days"], 1)
        self.assertEqual(pricing["weekend_days"], 2)
        self.assertEqual(pricing["total_price"], Decimal("6000.00"))
        # driver fee = 1 * 1500 + 2 * 2000 = 5500
        self.assertEqual(pricing["driver_fee"], Decimal("5500.00"))
        # base = 6000 + 5500 = 11500; convenience = 11500 * 0.026 = 299.00
        self.assertEqual(pricing["convenience_fee"], Decimal("299.00"))
        self.assertEqual(pricing["grand_total"], Decimal("11799.00"))


class CustomerIntakeServiceTests(TestCase):
    """Unit tests for CustomerIntakeService."""

    def setUp(self):
        self.user = User.objects.create_user(
            username="testcustomer",
            email="cust@example.com",
            password="pass",
            first_name="OldFirst",
            last_name="OldLast",
        )

    def test_update_customer_profile(self):
        from apps.bookings.services.customer_intake import CustomerIntakeService

        personal_info = {
            "first_name": "NewFirst",
            "last_name": "NewLast",
            "fb_username": "newfbuser",
            "phone": "09171234567",
        }
        profile = CustomerIntakeService.update_customer_profile(
            user=self.user,
            personal_info=personal_info,
            files={},
            with_driver=True,
        )

        self.user.refresh_from_db()
        self.assertEqual(self.user.first_name, "NewFirst")
        self.assertEqual(self.user.last_name, "NewLast")
        self.assertEqual(profile.fb_username, "newfbuser")
        self.assertEqual(profile.phone, "09171234567")

    def test_store_and_build_personal_info(self):
        from django.contrib.sessions.middleware import SessionMiddleware
        from django.test import RequestFactory

        from apps.bookings.services.customer_intake import CustomerIntakeService

        factory = RequestFactory()
        request = factory.post("/booking/step-2/")
        middleware = SessionMiddleware(lambda req: None)
        middleware.process_request(request)
        request.session.save()

        cleaned_data = {
            "first_name": "Jane",
            "last_name": "Doe",
            "fb_username": "janedoe",
            "phone": "09181234567",
        }
        stored = CustomerIntakeService.store_personal_info(request, cleaned_data)
        self.assertEqual(stored["first_name"], "Jane")
        self.assertTrue(request.session.modified)

        state = CustomerIntakeService.build_step_two_state(stored)
        self.assertEqual(state["first_name"], "Jane")
        self.assertEqual(state["phone"], "09181234567")


class PayMongoGatewayAndPaymentServiceTests(TestCase):
    """Unit tests for decoupled PayMongo gateway and domain payment service."""

    def setUp(self):
        self.user = User.objects.create_user(
            username="payingcustomer",
            email="pay@example.com",
            password="pass",
        )
        self.car = Car.objects.create(
            name="Toyota Vios 2023",
            brand=Car.Brand.TOYOTA,
            category=Car.Category.SEDAN,
            fuel_type=Car.FuelType.GASOLINE,
            transmission=Car.Transmission.AUTOMATIC,
            mileage=15000,
            seats=5,
            price=Decimal("2000.00"),
        )
        self.location = PickupLocation.objects.create(
            name="HQ Office",
            latitude=14.5,
            longitude=121.0,
        )
        self.booking = Booking.objects.create(
            user=self.user,
            car=self.car,
            pickup_date=date.today() + timedelta(days=2),
            return_date=date.today() + timedelta(days=4),
            pickup_time=time(10, 0),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.ONLINE_PAYMENT,
            daily_rate=Decimal("2000.00"),
            number_of_days=2,
            total_price=Decimal("4000.00"),
            convenience_fee=Decimal("104.00"),
            grand_total=Decimal("4104.00"),
            status=Booking.Status.APPROVED,
        )

    def test_payment_service_creates_intent_and_payment_record(self):
        from unittest.mock import Mock

        from apps.bookings.models import Payment
        from apps.bookings.services.payment_service import BookingPaymentService

        mock_gateway = Mock()
        mock_gateway.create_payment_intent.return_value = {
            "id": "pi_test_12345",
            "client_key": "client_key_xyz",
            "status": "awaiting_payment_method",
            "next_action": None,
        }

        service = BookingPaymentService(gateway=mock_gateway)
        result = service.create_booking_payment_intent(self.booking, self.user)

        self.assertEqual(result["payment_intent_id"], "pi_test_12345")
        mock_gateway.create_payment_intent.assert_called_once_with(
            amount=410400,  # 4104.00 * 100 centavos
            description=f"Rental Booking #{self.booking.id} - {self.booking.car.name}",
            payment_methods=["gcash"],
            statement_descriptor="YourRentalCoName",
            metadata={
                "booking_id": str(self.booking.id),
                "user_id": str(self.user.id),
                "car_id": str(self.booking.car.id),
            },
        )

        payment = Payment.objects.get(booking=self.booking)
        self.assertEqual(payment.payment_intent_id, "pi_test_12345")
        self.assertEqual(payment.amount, Decimal("4104.00"))
        self.assertEqual(payment.status, "awaiting_payment_method")

    def test_payment_service_attaches_payment_method(self):
        from unittest.mock import Mock

        from apps.bookings.models import Payment
        from apps.bookings.services.payment_service import BookingPaymentService

        payment = Payment.objects.create(
            booking=self.booking,
            amount=Decimal("4104.00"),
            payment_intent_id="pi_attach_123",
            status="awaiting_payment_method",
        )

        mock_gateway = Mock()
        mock_gateway.attach_payment_method.return_value = {
            "id": "pi_attach_123",
            "status": "awaiting_next_action",
            "next_action": {"redirect": {"url": "https://paymongo.test/redirect"}},
        }

        service = BookingPaymentService(gateway=mock_gateway)
        result = service.attach_payment_method(
            payment_intent_id="pi_attach_123",
            payment_method_id="pm_gcash_999",
            return_url="http://localhost:8000/success/",
            is_extension=False,
        )

        self.assertEqual(result["status"], "awaiting_next_action")
        payment.refresh_from_db()
        self.assertEqual(payment.payment_method_id, "pm_gcash_999")
        self.assertEqual(payment.status, "awaiting_next_action")


class AdvanceBookingLifecycleServiceTests(TestCase):
    """Unit tests for AdvanceBookingLifecycleService."""

    def setUp(self):
        self.user = User.objects.create_user(
            username="advcustomer",
            email="adv@example.com",
            password="pass",
        )
        self.car = Car.objects.create(
            name="Honda City 2023",
            brand=Car.Brand.HONDA,
            category=Car.Category.SEDAN,
            fuel_type=Car.FuelType.GASOLINE,
            transmission=Car.Transmission.AUTOMATIC,
            mileage=10000,
            seats=5,
            price=Decimal("2200.00"),
        )
        self.location = PickupLocation.objects.create(name="Airport")
        self.instance = CarInstance.objects.create(
            car=self.car,
            plate_number="ADV-1234",
            mileage=10000,
            status=CarInstance.Status.IN_USE,
        )
        self.active_rental = Booking.objects.create(
            user=self.user,
            car=self.car,
            car_instance=self.instance,
            pickup_date=date.today() - timedelta(days=2),
            return_date=date.today(),
            pickup_time=time(10, 0),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.ONLINE_PAYMENT,
            daily_rate=Decimal("2200.00"),
            number_of_days=2,
            total_price=Decimal("4400.00"),
            grand_total=Decimal("4400.00"),
            status=Booking.Status.PAID,
        )
        self.advance_booking = Booking.objects.create(
            user=self.user,
            car=self.car,
            blocks_car_instance=self.instance,
            conflicting_with_active_booking=self.active_rental,
            pickup_date=date.today() + timedelta(days=2),
            return_date=date.today() + timedelta(days=4),
            pickup_time=time(10, 0),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.ONLINE_PAYMENT,
            daily_rate=Decimal("2200.00"),
            number_of_days=2,
            total_price=Decimal("4400.00"),
            grand_total=Decimal("4400.00"),
            status=Booking.Status.PENDING_CONFIRMATION,
            is_advance_booking=True,
            grace_period_expires=timezone.now() - timedelta(hours=1),
        )

    def test_confirm_advance_booking(self):
        from apps.bookings.services.advance_lifecycle import (
            AdvanceBookingLifecycleService,
        )

        success, booking = AdvanceBookingLifecycleService.confirm_advance_booking(
            self.advance_booking
        )
        self.assertTrue(success)
        self.advance_booking.refresh_from_db()
        self.assertEqual(self.advance_booking.status, Booking.Status.PENDING)

    def test_wake_up_advance_booking(self):
        from apps.bookings.services.advance_lifecycle import (
            AdvanceBookingLifecycleService,
        )

        woken = AdvanceBookingLifecycleService.wake_up_advance_booking(
            self.active_rental
        )
        self.assertEqual(len(woken), 1)
        self.assertEqual(woken[0].id, self.advance_booking.id)
        self.advance_booking.refresh_from_db()
        self.assertEqual(self.advance_booking.status, Booking.Status.PENDING)

    def test_wake_up_advance_booking_skips_maintenance_and_penalty(self):
        from apps.bookings.services.advance_lifecycle import (
            AdvanceBookingLifecycleService,
        )

        self.instance.status = CarInstance.Status.MAINTENANCE
        self.instance.save(update_fields=["status"])
        self.assertEqual(
            AdvanceBookingLifecycleService.wake_up_advance_booking(self.active_rental),
            [],
        )
        self.advance_booking.refresh_from_db()
        self.assertEqual(
            self.advance_booking.status, Booking.Status.PENDING_CONFIRMATION
        )

        self.instance.status = CarInstance.Status.AVAILABLE
        self.instance.save(update_fields=["status"])
        self.active_rental.status = Booking.Status.PENALTY
        self.active_rental.save(update_fields=["status"])
        self.assertEqual(
            AdvanceBookingLifecycleService.wake_up_advance_booking(self.active_rental),
            [],
        )
        self.advance_booking.refresh_from_db()
        self.assertEqual(
            self.advance_booking.status, Booking.Status.PENDING_CONFIRMATION
        )

    def test_process_expired_grace_periods(self):
        from apps.bookings.services.advance_lifecycle import (
            AdvanceBookingLifecycleService,
        )

        result = AdvanceBookingLifecycleService.process_expired_grace_periods()
        self.assertEqual(result["confirmed"], 1)
        self.advance_booking.refresh_from_db()
        self.assertEqual(self.advance_booking.status, Booking.Status.PENDING)


class BookingIntakeServiceTests(TestCase):
    """Unit tests for BookingIntakeService."""

    def setUp(self):
        self.user = User.objects.create_user(
            username="intakeuser",
            email="intake@example.com",
            password="pass",
            first_name="Intake",
            last_name="User",
        )
        self.admin = User.objects.create_user(
            username="adminuser",
            email="admin@example.com",
            password="pass",
            is_staff=True,
        )
        self.car = Car.objects.create(
            name="Toyota Camry 2024",
            brand=Car.Brand.TOYOTA,
            category=Car.Category.SEDAN,
            fuel_type=Car.FuelType.GASOLINE,
            transmission=Car.Transmission.AUTOMATIC,
            mileage=5000,
            seats=5,
            price=Decimal("3000.00"),
        )
        self.location = PickupLocation.objects.create(name="City Office")
        self.instance = CarInstance.objects.create(
            car=self.car,
            plate_number="INTAKE-999",
            mileage=5000,
            status=CarInstance.Status.AVAILABLE,
        )

    def test_session_lifecycle(self):
        from django.contrib.sessions.middleware import SessionMiddleware
        from django.test import RequestFactory

        from apps.bookings.services.intake_service import BookingIntakeService

        factory = RequestFactory()
        request = factory.get("/booking/")
        middleware = SessionMiddleware(lambda req: None)
        middleware.process_request(request)
        request.session.save()

        BookingIntakeService.initialize_session(request, self.car)
        self.assertEqual(BookingIntakeService.get_selected_car_id(request), self.car.id)

        BookingIntakeService.clear_session(request, clear_selected_car=True)
        self.assertIsNone(BookingIntakeService.get_selected_car_id(request))

    def test_create_booking_from_submission_atomic_success(self):
        from django.contrib.sessions.middleware import SessionMiddleware
        from django.test import RequestFactory

        from apps.admin_panel.models import Notification
        from apps.bookings.services.intake_service import (
            BookingIntakeService,
            BookingSubmission,
        )

        factory = RequestFactory()
        request = factory.post("/booking/submit/")
        middleware = SessionMiddleware(lambda req: None)
        middleware.process_request(request)
        request.user = self.user
        request.session.save()
        request._files = {}

        submission = BookingSubmission(
            booking_details={
                "pickup_date": (date.today() + timedelta(days=2)).isoformat(),
                "return_date": (date.today() + timedelta(days=5)).isoformat(),
                "pickup_time": "10:00 AM",
                "pickup_location": self.location.name,
                "payment_method": Booking.PaymentMethod.COUNTER_PAYMENT,
                "with_driver": False,
                "is_advance_booking": False,
            },
            personal_info={
                "first_name": "UpdatedFirst",
                "last_name": "UpdatedLast",
                "fb_username": "updatedfb",
                "phone": "09170001111",
            },
            pickup_date=date.today() + timedelta(days=2),
            return_date=date.today() + timedelta(days=5),
            pickup_time=time(10, 0),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.COUNTER_PAYMENT,
            with_driver=False,
            is_advance_booking=False,
        )

        booking = BookingIntakeService.create_booking_from_submission(
            request, self.car, submission
        )

        self.assertIsNotNone(booking.id)
        self.assertEqual(booking.status, Booking.Status.PENDING)
        self.assertEqual(booking.car_instance, self.instance)

        self.instance.refresh_from_db()
        self.assertEqual(self.instance.status, CarInstance.Status.BOOKED)

        self.user.refresh_from_db()
        self.assertEqual(self.user.first_name, "UpdatedFirst")
        self.assertEqual(self.user.profile.fb_username, "updatedfb")

        self.assertTrue(
            Notification.objects.filter(
                user=self.admin,
                message__contains=f"New booking #{booking.id}",
            ).exists()
        )

    def test_create_booking_from_submission_rolls_back_on_failure(self):
        from unittest.mock import patch

        from django.contrib.sessions.middleware import SessionMiddleware
        from django.test import RequestFactory

        from apps.bookings.services.intake_service import (
            BookingIntakeError,
            BookingIntakeService,
            BookingSubmission,
        )

        factory = RequestFactory()
        request = factory.post("/booking/submit/")
        middleware = SessionMiddleware(lambda req: None)
        middleware.process_request(request)
        request.user = self.user
        request.session.save()
        request._files = {}

        submission = BookingSubmission(
            booking_details={},
            personal_info={
                "first_name": "ShouldRollback",
                "last_name": "RollbackLast",
                "fb_username": "rollbackfb",
                "phone": "09999999999",
            },
            pickup_date=date.today() + timedelta(days=2),
            return_date=date.today() + timedelta(days=5),
            pickup_time=time(10, 0),
            pickup_location=self.location,
            payment_method=Booking.PaymentMethod.COUNTER_PAYMENT,
            with_driver=False,
            is_advance_booking=False,
        )

        initial_booking_count = Booking.objects.count()

        with patch.object(
            BookingIntakeService,
            "_reserve_standard_instance",
            side_effect=BookingIntakeError("Simulated reservation failure"),
        ):
            with self.assertRaises(BookingIntakeError):
                BookingIntakeService.create_booking_from_submission(
                    request, self.car, submission
                )

        self.assertEqual(Booking.objects.count(), initial_booking_count)
        self.user.refresh_from_db()
        self.assertNotEqual(self.user.first_name, "ShouldRollback")


class PayMongoWebhookIntegrationTests(TestCase):
    """Integration tests for webhook verification and event dispatching."""

    @patch("apps.bookings.views.payments.handle_payment_paid")
    @patch(
        "apps.bookings.views.payments.booking_payment_service.verify_and_parse_webhook"
    )
    def test_webhook_payment_paid_dispatches_correctly(
        self, mock_verify, mock_handle_paid
    ):
        import json

        from django.test import RequestFactory

        from apps.bookings.views.payments import paymongo_webhook

        mock_verify.return_value = {
            "data": {
                "id": "evt_test123",
                "attributes": {
                    "type": "payment.paid",
                    "data": {
                        "attributes": {
                            "payment_intent_id": "pi_123456",
                            "status": "paid",
                        }
                    },
                },
            }
        }

        factory = RequestFactory()
        payload = json.dumps({"test": "data"}).encode("utf-8")
        request = factory.post(
            "/bookings/webhook/paymongo/",
            data=payload,
            content_type="application/json",
            HTTP_PAYMONGO_SIGNATURE="valid_sig",
        )

        response = paymongo_webhook(request)
        self.assertEqual(response.status_code, 200)
        mock_handle_paid.assert_called_once_with(
            "pi_123456", {"payment_intent_id": "pi_123456", "status": "paid"}
        )

    @patch("apps.bookings.views.payments.handle_payment_failed")
    @patch(
        "apps.bookings.views.payments.booking_payment_service.verify_and_parse_webhook"
    )
    def test_webhook_payment_failed_dispatches_correctly(
        self, mock_verify, mock_handle_failed
    ):
        import json

        from django.test import RequestFactory

        from apps.bookings.views.payments import paymongo_webhook

        mock_verify.return_value = {
            "data": {
                "id": "evt_fail123",
                "attributes": {
                    "type": "payment.failed",
                    "data": {
                        "attributes": {
                            "payment_intent_id": "pi_fail999",
                            "status": "failed",
                        }
                    },
                },
            }
        }

        factory = RequestFactory()
        payload = json.dumps({"test": "data"}).encode("utf-8")
        request = factory.post(
            "/bookings/webhook/paymongo/",
            data=payload,
            content_type="application/json",
            HTTP_PAYMONGO_SIGNATURE="valid_sig",
        )

        response = paymongo_webhook(request)
        self.assertEqual(response.status_code, 200)
        mock_handle_failed.assert_called_once_with(
            "pi_fail999", {"payment_intent_id": "pi_fail999", "status": "failed"}
        )
