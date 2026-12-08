"""Receipt helpers for booking payments."""

import logging

logger = logging.getLogger(__name__)


def generate_receipt_for_booking(booking):
    """Generate or retrieve a Payment record with a receipt number."""
    from uuid import uuid4

    from apps.bookings.models import Payment

    payment = getattr(booking, "payment", None)

    if payment:
        if not payment.receipt_number:
            payment.receipt_number = uuid4()
            payment.status = "succeeded"
            payment.save(update_fields=["receipt_number", "status"])
            logger.info(
                "Generated receipt number %s for existing Payment %s",
                payment.receipt_number,
                payment.id,
            )
    else:
        counter_payment_intent_id = f"counter_{uuid4().hex}"
        payment = Payment.objects.create(
            booking=booking,
            amount=booking.grand_total,
            status="succeeded",
            payment_intent_id=counter_payment_intent_id,
            receipt_number=uuid4(),
        )
        logger.info(
            "Created new Payment %s with receipt %s for booking %s",
            payment.id,
            payment.receipt_number,
            booking.id,
        )

    return payment


def build_booking_receipt_context(booking):
    """Build unified context dictionary for booking receipt and confirmation templates."""
    from decimal import Decimal

    from apps.bookings.models import BookingExtension
    from apps.bookings.services.pricing import BookingPricingService

    payment = getattr(booking, "payment", None)
    total_extension_cost = Decimal("0.00")
    if hasattr(booking, "extensions"):
        paid_extensions = booking.extensions.filter(status=BookingExtension.Status.PAID)
        total_extension_cost = sum(
            (ext.total for ext in paid_extensions), Decimal("0.00")
        )

    context = {
        "booking": booking,
        "payment": payment,
        "total_extension_cost": total_extension_cost,
        "receipt_grand_total": booking.total_with_penalties,
    }

    if getattr(booking, "with_driver", False):
        context.update(BookingPricingService.get_driver_breakdown(booking))

    return context
