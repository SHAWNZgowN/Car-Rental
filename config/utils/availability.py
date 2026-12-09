import math

from django.conf import settings


def turnaround_buffer_days():
    """Whole days of turnaround buffer (rounded up so sub-day hours never truncate to 0)."""
    hours = getattr(settings, "ADVANCE_BOOKING_TURNAROUND_HOURS", 24)
    return math.ceil(hours / 24) if hours > 0 else 0
