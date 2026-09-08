"""PayMongo Service module maintaining backward compatibility with gateway split."""

from __future__ import annotations

import logging

from apps.bookings.services.payment_service import BookingPaymentService
from apps.bookings.services.paymongo_gateway import PayMongoError, PayMongoGateway

logger = logging.getLogger(__name__)


class PayMongoService(PayMongoGateway):
    """Backwards-compatible PayMongoService delegating to PayMongoGateway."""

    pass


# Module-level singletons
paymongo = PayMongoService()
booking_payment_service = BookingPaymentService(gateway=paymongo)

__all__ = [
    "BookingPaymentService",
    "PayMongoError",
    "PayMongoGateway",
    "PayMongoService",
    "booking_payment_service",
    "paymongo",
]
