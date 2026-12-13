"""Compatibility shim for helper imports during the bookings refactor."""

from .models import Booking
from .services.assignment import assign_car_instance_to_booking
from .services.cancellations import (
    cancel_booking_logic,
    check_and_cancel_expired_bookings,
    check_and_cancel_expired_bookings_throttled,
)
from .services.pricing import calculate_booking_costs
from .services.receipts import generate_receipt_for_booking
from .validators.contact import (
    format_ph_phone_display,
    validate_name,
    validate_ph_phone,
)


def find_available_instance(*args, **kwargs):
    return Booking.objects.find_available_instance(*args, **kwargs)


def check_driver_availability(*args, **kwargs):
    return Booking.objects.check_driver_availability(*args, **kwargs)


__all__ = [
    "assign_car_instance_to_booking",
    "calculate_booking_costs",
    "cancel_booking_logic",
    "check_and_cancel_expired_bookings",
    "check_and_cancel_expired_bookings_throttled",
    "check_driver_availability",
    "find_available_instance",
    "format_ph_phone_display",
    "generate_receipt_for_booking",
    "validate_name",
    "validate_ph_phone",
]
