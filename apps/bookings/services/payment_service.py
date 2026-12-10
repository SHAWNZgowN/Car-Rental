"""Domain payment service for booking and extension payment workflows."""

from __future__ import annotations

import json
import logging
from typing import Any

from django.contrib.auth.models import User
from django.db import transaction

from apps.bookings.models import Booking, BookingExtension, Payment
from apps.bookings.services.paymongo_gateway import PayMongoGateway

logger = logging.getLogger(__name__)


class BookingPaymentService:
    """Domain service orchestrating booking payments, extensions, and gateway actions."""

    def __init__(self, gateway: PayMongoGateway | None = None):
        self.gateway = gateway or PayMongoGateway()

    def create_booking_payment_intent(
        self, booking: Booking, user: User
    ) -> dict[str, Any]:
        """Create a payment intent for a Booking and record the Payment model."""
        if booking.payment_method != Booking.PaymentMethod.ONLINE_PAYMENT:
            raise ValueError("Booking is not configured for online payment.")
        if booking.status != Booking.Status.APPROVED:
            raise ValueError("Only approved bookings can initiate online payment.")
        if Payment.objects.filter(
            booking=booking, status=Payment.PaymentStatus.SUCCEEDED
        ).exists():
            raise ValueError("This booking has already been paid.")

        amount = int(booking.grand_total * 100)
        if amount <= 0:
            raise ValueError("Invalid booking payment amount.")

        intent_result = self.gateway.create_payment_intent(
            amount=amount,
            description=f"Rental Booking #{booking.id} - {booking.car.name}",
            payment_methods=["gcash"],
            statement_descriptor="YourRentalCoName",
            metadata={
                "booking_id": str(booking.id),
                "user_id": str(user.id),
                "car_id": str(booking.car.id),
            },
        )

        with transaction.atomic():
            locked_booking = Booking.objects.select_for_update().get(pk=booking.pk)
            if locked_booking.status != Booking.Status.APPROVED:
                raise ValueError("Only approved bookings can initiate online payment.")
            if (
                Payment.objects.select_for_update()
                .filter(booking=locked_booking, status=Payment.PaymentStatus.SUCCEEDED)
                .exists()
            ):
                raise ValueError("This booking has already been paid.")

            Payment.objects.update_or_create(
                booking=locked_booking,
                defaults={
                    "amount": locked_booking.grand_total,
                    "status": intent_result.get("status", "unknown"),
                    "payment_intent_id": intent_result["id"],
                    "raw_response": None,
                },
            )

        return {
            "payment_intent_id": intent_result["id"],
            "client_key": intent_result["client_key"],
            "next_action": intent_result.get("next_action"),
        }

    def create_extension_payment_intent(
        self, extension: BookingExtension, user: User
    ) -> dict[str, Any]:
        """Create a payment intent for a BookingExtension and store payment_intent_id."""
        amount = int(extension.total * 100)
        if amount <= 0:
            raise ValueError("Invalid extension payment amount.")

        intent_result = self.gateway.create_payment_intent(
            amount=amount,
            description=f"Rental Extension #{extension.id} - {extension.booking.car.name}",
            payment_methods=["gcash"],
            statement_descriptor="YourRentalCoName",
            metadata={
                "extension_id": str(extension.id),
                "booking_id": str(extension.booking.id),
                "user_id": str(user.id),
            },
        )

        extension.payment_intent_id = intent_result["id"]
        extension.save(update_fields=["payment_intent_id", "updated_at"])

        return {
            "payment_intent_id": intent_result["id"],
            "client_key": intent_result["client_key"],
            "next_action": intent_result.get("next_action"),
        }

    def attach_payment_method(
        self,
        payment_intent_id: str,
        payment_method_id: str,
        return_url: str | None = None,
        *,
        is_extension: bool = False,
    ) -> dict[str, Any]:
        """Attach payment method to intent via gateway and update local status."""
        attach_result = self.gateway.attach_payment_method(
            payment_intent_id=payment_intent_id,
            payment_method_id=payment_method_id,
            return_url=return_url,
        )

        if not is_extension:
            try:
                payment = Payment.objects.get(payment_intent_id=payment_intent_id)
                payment.payment_method_id = payment_method_id
                payment.status = attach_result.get("status", "unknown")
                payment.save()
            except Payment.DoesNotExist:
                logger.warning(
                    "Payment record not found for PI %s during attach update.",
                    payment_intent_id,
                )

        return {
            "status": attach_result.get("status", "unknown"),
            "next_action": attach_result.get("next_action"),
        }

    def verify_and_parse_webhook(
        self, payload: bytes, signature_header: str, webhook_secret: str
    ) -> dict[str, Any]:
        """Verify signature and parse incoming webhook payload."""
        self.gateway.verify_webhook_signature(payload, signature_header, webhook_secret)
        return json.loads(payload.decode("utf-8"))

    @staticmethod
    def _check_amount_currency(
        expected_total, amount: int | None, currency: str | None, verify_amount: bool, pi_id: str
    ) -> str | None:
        expected = int((expected_total * 100).to_integral_value())
        if (verify_amount or amount is not None) and (amount is None or int(amount) != expected):
            logger.warning("Payment amount mismatch for PI %s: got %s, expected %s", pi_id, amount, expected)
            return "Payment amount mismatch."
        if (verify_amount or currency is not None) and (currency or "").upper() != "PHP":
            logger.warning("Payment currency mismatch for PI %s: got %s", pi_id, currency)
            return "Payment currency mismatch."
        return None

    def fulfill_booking_payment(
        self,
        payment_intent_id: str,
        *,
        status: str,
        amount: int | None = None,
        currency: str | None = None,
        verify_amount: bool = False,
    ) -> tuple[bool, str, dict[str, Any]]:
        """Atomically verify and fulfill a booking payment (shared by redirect and webhook)."""
        import uuid

        from apps.admin_panel.models import Notification
        from apps.bookings.services.assignment import assign_car_instance_to_booking

        with transaction.atomic():
            payment = Payment.objects.select_for_update().filter(payment_intent_id=payment_intent_id).first()
            if payment is None:
                return False, "Payment record not found.", {"status": "not_found"}

            booking = Booking.objects.select_for_update().get(pk=payment.booking_id) if payment.booking_id else None

            if payment.status == Payment.PaymentStatus.SUCCEEDED or (booking and booking.status == Booking.Status.PAID):
                return True, "Payment successful! Your booking is confirmed.", {"payment": payment, "booking": booking, "status": payment.status}

            if status == "succeeded":
                if not booking:
                    return False, "Payment verification error. Please contact support.", {"payment": payment, "status": status}
                if booking.status != Booking.Status.APPROVED:
                    logger.warning("Rejecting payment fulfillment for booking #%s in non-payable status %s", booking.id, booking.status)
                    return False, "Booking is not in a payable state.", {"payment": payment, "booking": booking, "status": status}

                mismatch = self._check_amount_currency(booking.grand_total, amount, currency, verify_amount, payment_intent_id)
                if mismatch:
                    return False, mismatch, {"payment": payment, "booking": booking, "status": status}

                payment.status = Payment.PaymentStatus.SUCCEEDED
                if not payment.receipt_number:
                    payment.receipt_number = uuid.uuid4()
                payment.save(update_fields=["receipt_number", "status", "updated_at"])

                if not booking.car_instance_id:
                    success, message = assign_car_instance_to_booking(booking)
                    if not success:
                        return False, f"Payment successful but instance assignment failed: {message}. Please contact support.", {
                            "payment": payment, "booking": booking, "status": status, "assignment_failed": True,
                        }

                booking.status = Booking.Status.PAID
                booking.save(update_fields=["status", "updated_at"])

                for admin in User.objects.filter(is_staff=True):
                    Notification.objects.create(
                        user=admin,
                        notification_type="booking_paid",
                        message=f"Payment for booking #{booking.id} was successful.",
                        link=f"/admin_panel/adminBookings/?tab=pickups&highlight={booking.id}",
                    )
                return True, "Payment successful! Your booking is confirmed.", {"payment": payment, "booking": booking, "status": status}

            payment.status = status
            payment.save(update_fields=["status", "updated_at"])

            if status in ["processing", "awaiting_payment_method", "awaiting_next_action"]:
                return False, f"Payment is still processing (status: {status}). Please wait or check back.", {
                    "payment": payment, "booking": booking, "status": status, "is_pending": True,
                }
            return False, f"Payment was not successful (status: {status}).", {"payment": payment, "booking": booking, "status": status}

    def confirm_booking_payment(self, payment_intent_id: str) -> tuple[bool, str, dict[str, Any]]:
        """Verify and finalize a booking payment from payment intent status."""
        if not Payment.objects.filter(payment_intent_id=payment_intent_id).exists():
            return False, "Payment record not found.", {"status": "not_found"}

        intent_result = self.gateway.retrieve_payment_intent(payment_intent_id)
        return self.fulfill_booking_payment(
            payment_intent_id,
            status=intent_result.get("status", "unknown"),
            amount=intent_result.get("amount"),
            currency=intent_result.get("currency"),
        )

    def fulfill_extension_payment(
        self,
        payment_intent_id: str,
        *,
        amount: int | None = None,
        currency: str | None = None,
        verify_amount: bool = False,
    ) -> tuple[bool, str, BookingExtension | None]:
        """Verify amount/currency/status and finalize a booking extension payment."""
        from apps.bookings.services.extensions import finalize_extension

        extension = BookingExtension.objects.select_related("booking").filter(payment_intent_id=payment_intent_id).first()
        if not extension:
            return False, "Extension record not found.", None
        if extension.status == BookingExtension.Status.PAID:
            return True, "Extension payment already confirmed!", extension
        if extension.status != BookingExtension.Status.RESERVED:
            logger.warning("Rejecting extension fulfillment for #%s in non-payable status %s", extension.id, extension.status)
            return False, "Extension is not in a payable state.", extension

        mismatch = self._check_amount_currency(extension.total, amount, currency, verify_amount, payment_intent_id)
        if mismatch:
            return False, mismatch, extension

        finalized = finalize_extension(extension.id, payment_intent_id)
        return True, f"Booking extended successfully! New return date: {finalized.new_return_date.strftime('%B %d, %Y')}", finalized

    def confirm_extension_payment(self, payment_intent_id: str) -> tuple[bool, str, BookingExtension | None]:
        """Verify and finalize a booking extension payment."""
        extension = BookingExtension.objects.select_related("booking").get(payment_intent_id=payment_intent_id)
        if extension.status == BookingExtension.Status.PAID:
            return True, "Extension payment already confirmed!", extension

        intent_result = self.gateway.retrieve_payment_intent(payment_intent_id)
        status = intent_result.get("status")
        if status == "succeeded":
            return self.fulfill_extension_payment(
                payment_intent_id,
                amount=intent_result.get("amount"),
                currency=intent_result.get("currency"),
            )
        return False, f"Payment status is '{status}'. Please wait for confirmation.", extension
