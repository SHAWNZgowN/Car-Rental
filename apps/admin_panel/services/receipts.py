from datetime import timedelta
from decimal import Decimal

from apps.bookings.models import BookingExtension


def build_extension_details_context(booking):
    extensions = booking.extensions.filter(
        status=BookingExtension.Status.PAID
    ).order_by("created_at")
    return {
        "booking": booking,
        "extensions": extensions,
        "total_extension_cost": sum(ext.total for ext in extensions),
        "total_days_added": sum(ext.number_of_days for ext in extensions),
    }


def build_booking_receipt_context(booking):
    total_extension_cost = Decimal("0.00")
    if booking.extensions.exists():
        for extension in booking.extensions.filter(status=BookingExtension.Status.PAID):
            total_extension_cost += extension.total

    context = {
        "booking": booking,
        "payment": booking.payment if hasattr(booking, "payment") else None,
        "total_extension_cost": total_extension_cost,
        "receipt_grand_total": booking.total_with_penalties,
    }

    if booking.with_driver and booking.pickup_date and booking.return_date:
        weekday_days = 0
        weekend_days = 0
        for offset in range(booking.number_of_days):
            current_date = booking.pickup_date + timedelta(days=offset)
            if current_date.weekday() >= 5:
                weekend_days += 1
            else:
                weekday_days += 1

        context.update(
            {
                "weekday_days": weekday_days,
                "weekend_days": weekend_days,
                "driver_weekday_rate": (
                    booking.car.driver_price_per_day or Decimal("1500.00")
                ),
                "driver_weekend_rate": (
                    booking.car.driver_weekend_rate or Decimal("2000.00")
                ),
            }
        )

    return context
