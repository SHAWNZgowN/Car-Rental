"""Domain payment service for booking and extension payment workflows."""

from __future__ import annotations

import json
import logging
import uuid
from typing import TYPE_CHECKING, Any

from django.db import transaction

from apps.bookings.models import Booking, BookingExtension, Payment
from apps.bookings.services.paymongo_gateway import PayMongoError, PayMongoGateway

if TYPE_CHECKING:
    from django.contrib.auth.models import User

logger = logging.getLogger(__name__)

ACTIVE_INTENT_STATUSES = frozenset({"awaiting_payment_method", "awaiting_next_action", "processing"})
REUSABLE_PAYMENT_STATUSES = frozenset({
    Payment.PaymentStatus.PENDING, Payment.PaymentStatus.PROCESSING,
    Payment.PaymentStatus.AWAITING_PAYMENT_METHOD, Payment.PaymentStatus.AWAITING_NEXT_ACTION,
})


class BookingPaymentService:
    """Domain service orchestrating booking payments, extensions, and gateway actions."""

    def __init__(self, gateway: PayMongoGateway | None = None):
        self.gateway = gateway or PayMongoGateway()

    @staticmethod
    def _intent_payload(intent: dict[str, Any]) -> dict[str, Any]:
        return {"payment_intent_id": intent["id"], "client_key": intent["client_key"], "next_action": intent.get("next_action")}

    def _get_reusable_intent(self, pi_id: str | None, expected_amount: int, already_paid_msg: str) -> dict[str, Any] | None:
        if not pi_id:
            return None
        try:
            intent = self.gateway.retrieve_payment_intent(pi_id)
        except PayMongoError:
            return None
        if intent.get("status") == "succeeded":
            raise ValueError(already_paid_msg)
        if (
            intent.get("status") in ACTIVE_INTENT_STATUSES and intent.get("amount") == expected_amount
            and (intent.get("currency") or "PHP").upper() == "PHP" and intent.get("client_key")
        ):
            return self._intent_payload(intent)
        return None

    def create_booking_payment_intent(self, booking: Booking, user: User) -> dict[str, Any]:
        """Create or reuse an active payment intent for a Booking."""
        if booking.payment_method != Booking.PaymentMethod.ONLINE_PAYMENT:
            raise ValueError("Booking is not configured for online payment.")
        if booking.status != Booking.Status.APPROVED:
            raise ValueError("Only approved bookings can initiate online payment.")
        amount = int((booking.grand_total * 100).to_integral_value())
        if amount <= 0:
            raise ValueError("Invalid booking payment amount.")

        existing = Payment.objects.filter(booking=booking).first()
        if existing and existing.status == Payment.PaymentStatus.SUCCEEDED:
            raise ValueError("This booking has already been paid.")
        existing_pi_before = existing.payment_intent_id if existing else None
        if existing and existing.status in REUSABLE_PAYMENT_STATUSES and existing.amount == booking.grand_total:
            reused = self._get_reusable_intent(existing.payment_intent_id, amount, "This booking has already been paid.")
            if reused:
                return reused

        intent_result = self.gateway.create_payment_intent(
            amount=amount, description=f"Rental Booking #{booking.id} - {booking.car.name}",
            payment_methods=["gcash"], statement_descriptor="YourRentalCoName",
            metadata={"booking_id": str(booking.id), "user_id": str(user.id), "car_id": str(booking.car.id)},
        )
        winner_pi_id: str | None = None
        with transaction.atomic():
            locked_booking = Booking.objects.select_for_update().get(pk=booking.pk)
            if locked_booking.status != Booking.Status.APPROVED:
                raise ValueError("Only approved bookings can initiate online payment.")
            locked_payment = Payment.objects.select_for_update().filter(booking=locked_booking).first()
            if locked_payment and locked_payment.status == Payment.PaymentStatus.SUCCEEDED:
                raise ValueError("This booking has already been paid.")
            if (
                locked_payment and locked_payment.payment_intent_id
                and locked_payment.payment_intent_id != existing_pi_before
                and locked_payment.status in REUSABLE_PAYMENT_STATUSES
                and locked_payment.amount == locked_booking.grand_total
            ):
                winner_pi_id = locked_payment.payment_intent_id
            else:
                Payment.objects.update_or_create(
                    booking=locked_booking,
                    defaults={"amount": locked_booking.grand_total, "status": intent_result.get("status", "unknown"), "payment_intent_id": intent_result["id"], "raw_response": None},
                )
        return self._intent_payload(self.gateway.retrieve_payment_intent(winner_pi_id) if winner_pi_id else intent_result)

    def create_extension_payment_intent(self, extension: BookingExtension, user: User) -> dict[str, Any]:
        """Create or reuse an active payment intent for a BookingExtension under row locking."""
        if extension.status == BookingExtension.Status.PAID:
            raise ValueError("This extension has already been paid.")
        if extension.is_reservation_expired():
            with transaction.atomic():
                locked = BookingExtension.objects.select_for_update().get(pk=extension.pk)
                if locked.is_reservation_expired():
                    locked.status = BookingExtension.Status.CANCELLED
                    locked.save(update_fields=["status", "updated_at"])
            raise ValueError("Reservation expired. Please request extension again.")
        if extension.status != BookingExtension.Status.RESERVED:
            raise ValueError("Invalid extension status.")
        amount = int((extension.total * 100).to_integral_value())
        if amount <= 0:
            raise ValueError("Invalid extension payment amount.")

        existing_pi_before = extension.payment_intent_id
        reused = self._get_reusable_intent(existing_pi_before, amount, "This extension has already been paid.")
        if reused:
            return reused

        intent_result = self.gateway.create_payment_intent(
            amount=amount, description=f"Booking Extension #{extension.id} - {extension.number_of_days} days",
            payment_methods=["gcash", "paymaya", "card"], statement_descriptor="Car Rental Extension",
            metadata={"extension_id": str(extension.id), "booking_id": str(extension.booking_id), "user_id": str(user.id)},
        )
        winner_pi_id, expired = None, False
        with transaction.atomic():
            locked_ext = BookingExtension.objects.select_for_update().get(pk=extension.pk)
            if locked_ext.status == BookingExtension.Status.PAID:
                raise ValueError("This extension has already been paid.")
            if locked_ext.is_reservation_expired():
                locked_ext.status = BookingExtension.Status.CANCELLED
                locked_ext.save(update_fields=["status", "updated_at"])
                expired = True
            elif locked_ext.status != BookingExtension.Status.RESERVED:
                raise ValueError("Invalid extension status.")
            elif locked_ext.payment_intent_id and locked_ext.payment_intent_id != existing_pi_before:
                winner_pi_id = locked_ext.payment_intent_id
            else:
                locked_ext.payment_intent_id = intent_result["id"]
                locked_ext.save(update_fields=["payment_intent_id", "updated_at"])
        if expired:
            raise ValueError("Reservation expired. Please request extension again.")
        return self._intent_payload(self.gateway.retrieve_payment_intent(winner_pi_id) if winner_pi_id else intent_result)

    def attach_payment_method(self, payment_intent_id: str, payment_method_id: str, return_url: str | None = None, *, is_extension: bool = False) -> dict[str, Any]:
        """Attach payment method to intent via gateway and update local status."""
        attach_result = self.gateway.attach_payment_method(payment_intent_id=payment_intent_id, payment_method_id=payment_method_id, return_url=return_url)
        if not is_extension:
            booking_id = Payment.objects.filter(payment_intent_id=payment_intent_id).values_list("booking_id", flat=True).first()
            with transaction.atomic():
                booking = Booking.objects.select_for_update().filter(pk=booking_id).first() if booking_id is not None else None
                payment = Payment.objects.select_for_update().filter(payment_intent_id=payment_intent_id).first()
                if payment is None:
                    logger.warning("Payment record not found for PI %s during attach update.", payment_intent_id)
                elif payment.status == Payment.PaymentStatus.SUCCEEDED or (booking and booking.status in (Booking.Status.PAID, Booking.Status.COMPLETED)):
                    if not payment.payment_method_id:
                        payment.payment_method_id = payment_method_id
                        payment.save(update_fields=["payment_method_id", "updated_at"])
                else:
                    payment.payment_method_id, payment.status = payment_method_id, attach_result.get("status", "unknown")
                    payment.save(update_fields=["payment_method_id", "status", "updated_at"])
        return {"status": attach_result.get("status", "unknown"), "next_action": attach_result.get("next_action")}

    def verify_and_parse_webhook(self, payload: bytes, signature_header: str, webhook_secret: str) -> dict[str, Any]:
        """Verify signature and parse incoming webhook payload."""
        self.gateway.verify_webhook_signature(payload, signature_header, webhook_secret)
        return json.loads(payload.decode("utf-8"))

    @staticmethod
    def _check_amount_currency(expected_total, amount: int | None, currency: str | None, verify_amount: bool, pi_id: str) -> str | None:
        expected = int((expected_total * 100).to_integral_value())
        if verify_amount or amount is not None:
            try:
                parsed = None if amount is None or isinstance(amount, bool) else int(amount)
            except (TypeError, ValueError):
                parsed = None
            if parsed is None or parsed != expected:
                logger.warning("Payment amount mismatch for PI %s: got %s, expected %s", pi_id, amount, expected)
                return "Payment amount mismatch."
        if (verify_amount or currency is not None) and (currency or "").upper() != "PHP":
            logger.warning("Payment currency mismatch for PI %s: got %s", pi_id, currency)
            return "Payment currency mismatch."
        return None

    def fulfill_booking_payment(self, payment_intent_id: str, *, status: str, amount: int | None = None, currency: str | None = None, verify_amount: bool = False) -> tuple[bool, str, dict[str, Any]]:
        """Atomically verify and fulfill a booking payment in canonical Booking -> Payment lock order."""
        from apps.bookings.services.assignment import assign_car_instance_to_booking
        from apps.bookings.services.payment_events import (
            notify_staff_booking_paid,
            notify_staff_payment_alert,
        )

        booking_id = Payment.objects.filter(payment_intent_id=payment_intent_id).values_list("booking_id", flat=True).first()
        if booking_id is None:
            return False, "Payment record not found.", {"status": "not_found"}

        with transaction.atomic():
            booking = Booking.objects.select_for_update().filter(pk=booking_id).first()
            payment = Payment.objects.select_for_update().filter(payment_intent_id=payment_intent_id).first()
            if payment is None:
                return False, "Payment record not found.", {"status": "not_found"}
            if booking and booking.status == Booking.Status.PAID and booking.car_instance_id:
                return True, "Payment successful! Your booking is confirmed.", {"payment": payment, "booking": booking, "status": payment.status}

            if status == "succeeded":
                if not booking:
                    return False, "Payment verification error. Please contact support.", {"payment": payment, "status": status}
                payable = booking.status == Booking.Status.APPROVED or (booking.status == Booking.Status.PAID and not booking.car_instance_id)
                if not payable:
                    logger.warning("Rejecting payment fulfillment for booking #%s in non-payable status %s", booking.id, booking.status)
                    notify_staff_payment_alert(booking.id, title=f"Payment Refund Review Needed for Booking #{booking.id}", message=f"Online payment captured for Booking #{booking.id} in non-payable status '{booking.status}'. Please review for refund.", link=f"/admin_panel/adminBookings/?highlight={booking.id}")
                    return False, "Booking is not in a payable state.", {"payment": payment, "booking": booking, "status": status, "staff_notified": True}
                mismatch = self._check_amount_currency(booking.grand_total, amount, currency, verify_amount, payment_intent_id)
                if mismatch:
                    return False, mismatch, {"payment": payment, "booking": booking, "status": status}

                if not booking.car_instance_id:
                    assigned, assign_msg = assign_car_instance_to_booking(booking)
                    if not assigned:
                        payment.status = Payment.PaymentStatus.SUCCEEDED
                        payment.save(update_fields=["status", "updated_at"])
                        if booking.status != Booking.Status.PAID:
                            booking.status = Booking.Status.PAID
                            booking.save(update_fields=["status", "updated_at"])
                        notify_staff_payment_alert(
                            booking.id, title=f"Paid Booking #{booking.id} Needs Vehicle Assignment",
                            message=f"Online payment captured for Booking #{booking.id}, but vehicle assignment failed: {assign_msg}",
                            link=f"/admin_panel/adminBookings/?tab=pickups&highlight={booking.id}",
                        )
                        return False, f"Payment received, but vehicle assignment failed: {assign_msg}. Please contact support.", {"payment": payment, "booking": booking, "status": status, "assignment_failed": True, "staff_notified": True}

                payment.status = Payment.PaymentStatus.SUCCEEDED
                if not payment.receipt_number:
                    payment.receipt_number = uuid.uuid4()
                payment.save(update_fields=["receipt_number", "status", "updated_at"])
                booking.status = Booking.Status.PAID
                booking.save(update_fields=["status", "updated_at"])
                notify_staff_booking_paid(booking.id)
                return True, "Payment successful! Your booking is confirmed.", {"payment": payment, "booking": booking, "status": status}

            payment.status = status
            payment.save(update_fields=["status", "updated_at"])
            if status in ["processing", "awaiting_payment_method", "awaiting_next_action"]:
                return False, f"Payment is still processing (status: {status}). Please wait or check back.", {"payment": payment, "booking": booking, "status": status, "is_pending": True}
            return False, f"Payment was not successful (status: {status}).", {"payment": payment, "booking": booking, "status": status}

    def confirm_booking_payment(self, payment_intent_id: str) -> tuple[bool, str, dict[str, Any]]:
        """Verify and finalize a booking payment, short-circuiting when already paid and assigned."""
        payment = Payment.objects.select_related("booking").filter(payment_intent_id=payment_intent_id).first()
        if payment is None:
            return False, "Payment record not found.", {"status": "not_found"}
        if payment.status == Payment.PaymentStatus.SUCCEEDED and payment.booking_id and payment.booking.status == Booking.Status.PAID and payment.booking.car_instance_id:
            return True, "Payment successful! Your booking is confirmed.", {"payment": payment, "booking": payment.booking, "status": payment.status}

        intent_result = self.gateway.retrieve_payment_intent(payment_intent_id)
        return self.fulfill_booking_payment(
            payment_intent_id, status=intent_result.get("status", "unknown"),
            amount=intent_result.get("amount"), currency=intent_result.get("currency"), verify_amount=True,
        )

    def fulfill_extension_payment(self, payment_intent_id: str, *, amount: int | None = None, currency: str | None = None, verify_amount: bool = False) -> tuple[bool, str, BookingExtension | None]:
        """Verify amount/currency/status and finalize a booking extension payment."""
        from apps.bookings.services.extensions import try_finalize_extension
        from apps.bookings.services.payment_events import notify_staff_payment_alert

        extension = BookingExtension.objects.select_related("booking").filter(payment_intent_id=payment_intent_id).first()
        if not extension:
            return False, "Extension record not found.", None
        if extension.status == BookingExtension.Status.PAID:
            return True, "Extension payment already confirmed!", extension
        mismatch = self._check_amount_currency(extension.total, amount, currency, verify_amount, payment_intent_id)
        if mismatch:
            return False, mismatch, extension

        if extension.status != BookingExtension.Status.RESERVED:
            logger.warning("Rejecting extension fulfillment for #%s in non-payable status %s", extension.id, extension.status)
            ok, message, updated = False, "Extension is not in a payable state.", extension
        else:
            ok, message, updated = try_finalize_extension(extension.id, payment_intent_id)

        if not ok:
            notify_staff_payment_alert(
                updated.booking_id, title=f"Extension #{updated.id} Refund Review Required",
                message=f"Paid extension #{updated.id} for Booking #{updated.booking_id} was rejected ({message}). Please review for refund.",
                link=f"/admin_panel/adminBookings/?highlight={updated.booking_id}",
            )
        return ok, message, updated

    def confirm_extension_payment(self, payment_intent_id: str) -> tuple[bool, str, BookingExtension | None]:
        """Verify and finalize a booking extension payment."""
        extension = BookingExtension.objects.select_related("booking").get(payment_intent_id=payment_intent_id)
        if extension.status == BookingExtension.Status.PAID:
            return True, "Extension payment already confirmed!", extension
        intent_result = self.gateway.retrieve_payment_intent(payment_intent_id)
        status = intent_result.get("status")
        if status == "succeeded":
            return self.fulfill_extension_payment(payment_intent_id, amount=intent_result.get("amount"), currency=intent_result.get("currency"), verify_amount=True)
        return False, f"Payment status is '{status}'. Please wait for confirmation.", extension
