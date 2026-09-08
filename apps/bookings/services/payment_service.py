"""Domain payment service for booking and extension payment workflows."""

from __future__ import annotations

import json
import logging
from typing import Any

from django.contrib.auth.models import User

from apps.bookings.models import Booking, BookingExtension, Payment
from apps.bookings.services.paymongo_gateway import PayMongoError, PayMongoGateway

logger = logging.getLogger(__name__)


class BookingPaymentService:
    """Domain service orchestrating booking payments, extensions, and gateway actions."""

    def __init__(self, gateway: PayMongoGateway | None = None):
        self.gateway = gateway or PayMongoGateway()

    def create_booking_payment_intent(self, booking: Booking, user: User) -> dict[str, Any]:
        """Create a payment intent for a Booking and record the Payment model."""
        if booking.payment_method != Booking.PaymentMethod.ONLINE_PAYMENT:
            raise ValueError("Booking is not configured for online payment.")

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

        Payment.objects.update_or_create(
            booking=booking,
            defaults={
                "amount": booking.grand_total,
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
        amount = int(extension.total_price * 100)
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
                    "Payment record not found for PI %s during attach update.", payment_intent_id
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
