"""
Models package for the bookings app.
"""

from .advance import AdvanceBookingRequest
from .booking import Booking
from .extension import BookingExtension
from .location import PickupLocation
from .payment import Payment, PayMongoWebhookEvent
from .penalty import Penalty
from .querysets import BookingManager, BookingQuerySet

# Aliases for domain naming clarity and backwards compatibility
BookingPayment = Payment
BookingPenalty = Penalty

__all__ = [
    "AdvanceBookingRequest",
    "Booking",
    "BookingExtension",
    "BookingManager",
    "BookingPayment",
    "BookingPenalty",
    "BookingQuerySet",
    "PayMongoWebhookEvent",
    "Payment",
    "Penalty",
    "PickupLocation",
]
