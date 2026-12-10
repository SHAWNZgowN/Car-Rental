"""PayMongo webhook event handlers."""

import logging

from django.db import transaction

from apps.bookings.models import Booking, BookingExtension, Payment
from apps.bookings.services.paymongo_service import booking_payment_service

logger = logging.getLogger(__name__)


def handle_payment_paid(payment_intent_id: str, payment_attributes: dict):
    """Handle a successful payment webhook event via unified fulfillment."""
    logger.info("Processing payment.paid for PI: %s", payment_intent_id)
    amount = payment_attributes.get("amount")
    currency = payment_attributes.get("currency")

    if Payment.objects.filter(payment_intent_id=payment_intent_id).exists():
        booking_payment_service.fulfill_booking_payment(
            payment_intent_id,
            status="succeeded",
            amount=amount,
            currency=currency,
            verify_amount=True,
        )
        return

    if BookingExtension.objects.filter(payment_intent_id=payment_intent_id).exists():
        booking_payment_service.fulfill_extension_payment(
            payment_intent_id,
            amount=amount,
            currency=currency,
            verify_amount=True,
        )
        return

    logger.warning("No Payment or Extension found for PI: %s", payment_intent_id)


def handle_payment_failed(payment_intent_id: str, payment_attributes: dict):
    """Handle a failed payment webhook event without downgrading terminal paid states."""
    logger.info("Processing payment.failed for PI: %s", payment_intent_id)

    with transaction.atomic():
        payment = (
            Payment.objects.select_for_update()
            .select_related("booking")
            .filter(payment_intent_id=payment_intent_id)
            .first()
        )
        if payment:
            if (
                payment.status == Payment.PaymentStatus.SUCCEEDED
                or (payment.booking_id and payment.booking.status == Booking.Status.PAID)
            ):
                logger.info(
                    "Ignoring payment.failed for already succeeded Payment %s",
                    payment.id,
                )
            elif payment.status != Payment.PaymentStatus.FAILED:
                payment.status = Payment.PaymentStatus.FAILED
                payment.save(update_fields=["status", "updated_at"])
                logger.info("Payment %s marked as FAILED via webhook", payment.id)
        else:
            logger.warning("No Payment found for failed PI: %s", payment_intent_id)

        extension = (
            BookingExtension.objects.select_for_update()
            .filter(payment_intent_id=payment_intent_id)
            .first()
        )
        if extension:
            if extension.status == BookingExtension.Status.PAID:
                logger.info(
                    "Ignoring payment.failed for already paid Extension %s",
                    extension.id,
                )
            elif extension.status != BookingExtension.Status.FAILED:
                extension.status = BookingExtension.Status.FAILED
                extension.save(update_fields=["status", "updated_at"])
                logger.info("Extension %s marked as FAILED via webhook", extension.id)
