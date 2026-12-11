"""Pricing helpers for booking calculations."""

import logging
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.utils import timezone

logger = logging.getLogger(__name__)


class BookingPricingService:
    """Domain service for booking rates, fees, and addon computations."""

    ONLINE_CONVENIENCE_FEE_RATE = Decimal("0.026")
    DEFAULT_DRIVER_WEEKDAY_RATE = Decimal("1500.00")
    DEFAULT_DRIVER_WEEKEND_RATE = Decimal("2000.00")

    @classmethod
    def calculate_costs(cls, car, booking_details):
        """Calculate all costs associated with a booking."""
        pickup_date_str = booking_details.get("pickup_date", "")
        return_date_str = booking_details.get("return_date", "")
        with_driver = booking_details.get("with_driver", False)
        payment_method = booking_details.get("payment_method", "")

        number_of_days = 0
        weekday_days = 0
        weekend_days = 0

        if pickup_date_str and return_date_str:
            try:
                pickup_date = datetime.strptime(pickup_date_str, "%Y-%m-%d").date()
                return_date = datetime.strptime(return_date_str, "%Y-%m-%d").date()

                if return_date >= pickup_date:
                    number_of_days = (return_date - pickup_date).days
                    for i in range(number_of_days):
                        current_date = pickup_date + timedelta(days=i)
                        if current_date.weekday() >= 5:
                            weekend_days += 1
                        else:
                            weekday_days += 1
            except ValueError:
                logger.error("Invalid date format in calculate_booking_costs.")
                number_of_days = 0

        if number_of_days <= 0:
            number_of_days = 1
            try:
                temp_date = (
                    datetime.strptime(pickup_date_str, "%Y-%m-%d").date()
                    if pickup_date_str
                    else timezone.localdate()
                )
                if temp_date.weekday() >= 5:
                    weekend_days = 1
                else:
                    weekday_days = 1
            except ValueError:
                weekday_days = 1

        total_price = (car.price * Decimal(number_of_days)).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )

        driver_fee = Decimal("0.00")
        driver_weekday_rate = (
            car.driver_price_per_day
            if car.driver_price_per_day
            else cls.DEFAULT_DRIVER_WEEKDAY_RATE
        )
        driver_weekend_rate = (
            car.driver_weekend_rate
            if car.driver_weekend_rate
            else cls.DEFAULT_DRIVER_WEEKEND_RATE
        )

        if with_driver:
            driver_fee = (
                (Decimal(weekday_days) * driver_weekday_rate)
                + (Decimal(weekend_days) * driver_weekend_rate)
            ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        base_for_fee = total_price + driver_fee
        convenience_fee = (
            (base_for_fee * cls.ONLINE_CONVENIENCE_FEE_RATE).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            if payment_method == "online payment"
            else Decimal("0.00")
        )

        return {
            "number_of_days": number_of_days,
            "weekday_days": weekday_days,
            "weekend_days": weekend_days,
            "total_price": total_price,
            "driver_fee": driver_fee,
            "driver_weekday_rate": driver_weekday_rate,
            "driver_weekend_rate": driver_weekend_rate,
            "convenience_fee": convenience_fee,
            "grand_total": (total_price + driver_fee + convenience_fee).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            ),
        }

    @classmethod
    def get_driver_breakdown(cls, booking):
        """Compute weekday and weekend breakdown along with rates for a booking."""
        weekday_days = 0
        weekend_days = 0
        if (
            getattr(booking, "with_driver", False)
            and booking.pickup_date
            and booking.return_date
        ):
            num_days = max(booking.number_of_days or (booking.return_date - booking.pickup_date).days, 1)
            for i in range(num_days):
                current_date = booking.pickup_date + timedelta(days=i)
                if current_date.weekday() < 5:
                    weekday_days += 1
                else:
                    weekend_days += 1

        car = getattr(booking, "car", None)
        driver_weekday_rate = (
            car.driver_price_per_day
            if car and car.driver_price_per_day
            else cls.DEFAULT_DRIVER_WEEKDAY_RATE
        )
        driver_weekend_rate = (
            car.driver_weekend_rate
            if car and car.driver_weekend_rate
            else cls.DEFAULT_DRIVER_WEEKEND_RATE
        )
        return {
            "weekday_days": weekday_days,
            "weekend_days": weekend_days,
            "driver_weekday_rate": driver_weekday_rate,
            "driver_weekend_rate": driver_weekend_rate,
        }


def calculate_booking_costs(car, booking_details):
    """Compatibility wrapper delegating to BookingPricingService."""
    return BookingPricingService.calculate_costs(car, booking_details)
