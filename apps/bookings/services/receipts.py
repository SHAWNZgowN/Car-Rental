"""Receipt helpers for booking payments."""

import logging


logger = logging.getLogger(__name__)


def generate_receipt_for_booking(booking):
    """Generate or retrieve a Payment record with a receipt number."""
    from apps.bookings.models import Payment
    from uuid import uuid4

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
