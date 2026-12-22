"""PayMongo webhook event handlers."""

import logging

from django.contrib.auth.models import User
from django.db import transaction

from apps.admin_panel.models import Notification
from apps.bookings.models import Booking, BookingExtension, Payment
from apps.bookings.services.paymongo_service import booking_payment_service

logger = logging.getLogger(__name__)


def notify_staff_payment_alert(
    booking_id: int | None, *, title: str, message: str, link: str = ""
) -> None:
    """Alert staff once per booking when a captured online payment requires review or refund."""
    staff_users = list(User.objects.filter(is_staff=True))
    if not staff_users:
        return
    if booking_id is not None:
        existing_staff_ids = set(
            Notification.objects.filter(
                user__in=staff_users,
                audience=Notification.Audience.STAFF,
                notification_type=Notification.NotificationType.PAYMENT_FAILED,
                related_booking_id=booking_id,
                title=title,
            ).values_list("user_id", flat=True)
        )
        staff_users = [staff for staff in staff_users if staff.id not in existing_staff_ids]
        if not staff_users:
            return
    Notification.objects.bulk_create(
        [
            Notification(
                user=staff,
                audience=Notification.Audience.STAFF,
                notification_type=Notification.NotificationType.PAYMENT_FAILED,
                title=title,
                message=message,
                link=link,
                related_booking_id=booking_id,
                priority=2,
            )
            for staff in staff_users
        ]
    )


def notify_staff_booking_paid(booking_id: int) -> None:
    """Notify staff that a booking payment succeeded and vehicle was assigned."""
    staff_users = list(User.objects.filter(is_staff=True))
    if not staff_users:
        return
    Notification.objects.bulk_create(
        [
            Notification(
                user=admin,
                notification_type="booking_paid",
                message=f"Payment for booking #{booking_id} was successful.",
                link=f"/admin_panel/adminBookings/?tab=pickups&highlight={booking_id}",
            )
            for admin in staff_users
        ]
    )


def handle_payment_paid(payment_intent_id: str, payment_attributes: dict):
    """Handle a successful payment webhook event via unified fulfillment."""
    logger.info("Processing payment.paid for PI: %s", payment_intent_id)
    amount = payment_attributes.get("amount")
    currency = payment_attributes.get("currency")

    if Payment.objects.filter(payment_intent_id=payment_intent_id).exists():
        ok, message, result = booking_payment_service.fulfill_booking_payment(
            payment_intent_id,
            status="succeeded",
            amount=amount,
            currency=currency,
            verify_amount=True,
        )
        if not ok:
            logger.error(
                "Webhook payment.paid booking fulfillment failed for PI %s: %s",
                payment_intent_id,
                message,
            )
            booking = result.get("booking")
            if booking and not result.get("staff_notified"):
                notify_staff_payment_alert(
                    booking.id,
                    title=f"Paid Webhook Review Needed for Booking #{booking.id}",
                    message=f"PayMongo payment.paid for Booking #{booking.id} could not be fulfilled: {message}",
                    link=f"/admin_panel/adminBookings/?highlight={booking.id}",
                )
        return

    if BookingExtension.objects.filter(payment_intent_id=payment_intent_id).exists():
        ok, message, _extension = booking_payment_service.fulfill_extension_payment(
            payment_intent_id,
            amount=amount,
            currency=currency,
            verify_amount=True,
        )
        if not ok:
            logger.error(
                "Webhook payment.paid extension fulfillment failed for PI %s: %s",
                payment_intent_id,
                message,
            )
        return

    logger.warning("No Payment or Extension found for PI: %s", payment_intent_id)


def handle_payment_failed(payment_intent_id: str, payment_attributes: dict):
    """Handle a failed payment webhook event without downgrading terminal paid states."""
    logger.info("Processing payment.failed for PI: %s", payment_intent_id)
    booking_id = (
        Payment.objects.filter(payment_intent_id=payment_intent_id)
        .values_list("booking_id", flat=True)
        .first()
    )

    with transaction.atomic():
        booking = (
            Booking.objects.select_for_update().filter(pk=booking_id).first()
            if booking_id is not None
            else None
        )
        payment = (
            Payment.objects.select_for_update()
            .filter(payment_intent_id=payment_intent_id)
            .first()
        )
        if payment:
            if (
                payment.status == Payment.PaymentStatus.SUCCEEDED
                or (booking and booking.status == Booking.Status.PAID)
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
