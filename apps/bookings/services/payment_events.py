"""PayMongo webhook event handlers."""

import logging
import uuid

from django.contrib.auth.models import User
from django.db import transaction
from django.urls import reverse

from apps.admin_panel.models import Notification
from apps.bookings.models import Booking, BookingExtension, Payment
from apps.bookings.services.extensions import finalize_extension


logger = logging.getLogger(__name__)


def handle_payment_paid(payment_intent_id: str, payment_attributes: dict):
    """Handle a successful payment webhook event."""
    logger.info("Processing payment.paid for PI: %s", payment_intent_id)

    try:
        payment = Payment.objects.select_related("booking").get(
            payment_intent_id=payment_intent_id
        )

        if payment.status == Payment.PaymentStatus.SUCCEEDED:
            logger.info("Payment %s already succeeded, skipping", payment.id)
            return

        with transaction.atomic():
            payment.status = Payment.PaymentStatus.SUCCEEDED
            payment.receipt_number = uuid.uuid4()
            payment.save(update_fields=["status", "receipt_number", "updated_at"])

            booking = payment.booking
            if booking.status != Booking.Status.PAID:
                booking.status = Booking.Status.PAID
                booking.save(update_fields=["status", "updated_at"])

                admin_users = User.objects.filter(is_staff=True)
                for admin in admin_users:
                    Notification.objects.create(
                        user=admin,
                        notification_type="booking_paid",
                        message=f"Payment confirmed for Booking #{booking.id} (via webhook)",
                        link=reverse("adminBookings"),
                    )

                logger.info("Booking %s updated to PAID via webhook", booking.id)

        return
    except Payment.DoesNotExist:
        pass

    try:
        extension = BookingExtension.objects.get(payment_intent_id=payment_intent_id)
        if extension.status == BookingExtension.Status.PAID:
            logger.info("Extension %s already paid, skipping", extension.id)
            return

        finalize_extension(extension.id, payment_intent_id)
        logger.info("Extension %s finalized via webhook", extension.id)
    except BookingExtension.DoesNotExist:
        logger.warning("No Payment or Extension found for PI: %s", payment_intent_id)


def handle_payment_failed(payment_intent_id: str, payment_attributes: dict):
    """Handle a failed payment webhook event."""
    logger.info("Processing payment.failed for PI: %s", payment_intent_id)

    try:
        payment = Payment.objects.get(payment_intent_id=payment_intent_id)
        if payment.status != Payment.PaymentStatus.FAILED:
            payment.status = Payment.PaymentStatus.FAILED
            payment.save(update_fields=["status", "updated_at"])
            logger.info("Payment %s marked as FAILED via webhook", payment.id)
    except Payment.DoesNotExist:
        logger.warning("No Payment found for failed PI: %s", payment_intent_id)

    try:
        extension = BookingExtension.objects.get(payment_intent_id=payment_intent_id)
        if extension.status != BookingExtension.Status.FAILED:
            extension.status = BookingExtension.Status.FAILED
            extension.save(update_fields=["status", "updated_at"])
            logger.info("Extension %s marked as FAILED via webhook", extension.id)
    except BookingExtension.DoesNotExist:
        pass
