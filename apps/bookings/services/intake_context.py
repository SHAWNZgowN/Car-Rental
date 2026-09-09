"""Context and state preparation for booking intake templates."""

from __future__ import annotations

from typing import Any

from django.http import QueryDict

from apps.bookings.models import Booking, PickupLocation
from apps.bookings.services.pricing import BookingPricingService
from apps.bookings.services.time_formatting import (
    format_time_12_hour,
    format_time_24_hour,
)
from apps.rentals.models import Car, CarInstance, Driver

DETAILS_SESSION_KEY = "booking_details"
PERSONAL_SESSION_KEY = "personal_info"


def get_active_rental(user) -> Booking | None:
    return Booking.objects.filter(
        user=user,
        status=Booking.Status.PAID,
        car_instance__status=CarInstance.Status.IN_USE,
    ).first()


def build_step_one_state(source: Any = None) -> dict[str, Any]:
    """Build input state dictionary for Step 1 intake form."""
    if not source:
        return {
            "pickup_date": "",
            "return_date": "",
            "pickup_time_24hr_for_input": "",
            "pickup_location": "",
            "payment_method": Booking.PaymentMethod.ONLINE_PAYMENT,
            "with_driver": False,
        }

    pickup_location = source.get("pickup_location", "")
    if hasattr(pickup_location, "name"):
        pickup_location = pickup_location.name

    pickup_date = source.get("pickup_date", "")
    if hasattr(pickup_date, "isoformat"):
        pickup_date = pickup_date.isoformat()

    return_date = source.get("return_date", "")
    if hasattr(return_date, "isoformat"):
        return_date = return_date.isoformat()

    pickup_time_24hr = source.get("pickup_time_24hr") or source.get(
        "pickup_time_24hr_for_input", ""
    )
    pickup_time_val = source.get("pickup_time")
    if hasattr(pickup_time_val, "strftime"):
        pickup_time_24hr = pickup_time_val.strftime("%H:%M")
    elif not pickup_time_24hr and pickup_time_val:
        pickup_time_24hr = format_time_24_hour(pickup_time_val)

    with_driver = source.get("with_driver", False)
    if isinstance(source, QueryDict):
        with_driver = source.get("with_driver") == "on"
    else:
        with_driver = (
            str(with_driver).lower() in {"1", "true", "on"} or with_driver is True
        )

    return {
        "pickup_date": pickup_date,
        "return_date": return_date,
        "pickup_time_24hr_for_input": pickup_time_24hr,
        "pickup_location": pickup_location,
        "payment_method": source.get(
            "payment_method", Booking.PaymentMethod.ONLINE_PAYMENT
        ),
        "with_driver": with_driver,
    }


def build_step_one_context(
    request, car: Car, *, step_state: dict | None = None, evaluation: Any = None
) -> dict[str, Any]:
    """Assemble context data for Step 1 template rendering."""
    active_booking = get_active_rental(request.user)
    context: dict[str, Any] = {
        "session_details": request.session.get(DETAILS_SESSION_KEY, {}),
        "step_state": step_state
        or build_step_one_state(request.session.get(DETAILS_SESSION_KEY, {})),
        "car": car,
        "pickup_locations": PickupLocation.objects.filter(
            is_rental_office=False
        ).order_by("name"),
        "active_booking_return_date": active_booking.return_date.strftime("%Y-%m-%d")
        if active_booking
        else None,
        "driver_service_available": car.driver_available,
        "total_driver_count": Driver.objects.filter(
            status=Driver.Status.AVAILABLE
        ).count(),
    }

    if evaluation:
        if evaluation.available_driver_count is not None:
            context["available_driver_count"] = evaluation.available_driver_count
        if evaluation.is_advance_booking:
            context["is_advance_booking_possible"] = True
            context["advance_eligible_instances"] = (
                evaluation.advance_eligible_instances
            )
            context["advance_active_bookings"] = evaluation.advance_active_bookings
            context["advance_earliest_available"] = (
                evaluation.advance_earliest_available
            )

    return context


def store_booking_details(
    request, cleaned_data: dict[str, Any], *, is_advance_booking: bool
) -> dict[str, Any]:
    """Store validated Step 1 booking details into user session."""
    pickup_time_24hr = cleaned_data["pickup_time"].strftime("%H:%M")
    request.session[DETAILS_SESSION_KEY] = {
        "pickup_date": cleaned_data["pickup_date"].isoformat(),
        "return_date": cleaned_data["return_date"].isoformat(),
        "pickup_time": format_time_12_hour(pickup_time_24hr),
        "pickup_time_24hr": pickup_time_24hr,
        "pickup_location": cleaned_data["pickup_location"].name,
        "payment_method": cleaned_data["payment_method"],
        "with_driver": cleaned_data.get("with_driver", False),
        "is_advance_booking": is_advance_booking,
    }
    request.session.modified = True
    return request.session[DETAILS_SESSION_KEY]


def build_summary_context(request, car: Car, *, is_verified: bool) -> dict[str, Any]:
    """Calculate pricing and construct summary review context."""
    booking_details = request.session.get(DETAILS_SESSION_KEY, {})
    personal_info = request.session.get(PERSONAL_SESSION_KEY, {})
    costs = BookingPricingService.calculate_costs(car, booking_details)

    booking_details = {
        **booking_details,
        "number_of_days": costs["number_of_days"],
        "convenience_fee": float(costs["convenience_fee"]),
        "grand_total": float(costs["grand_total"]),
        "driver_fee": float(costs["driver_fee"]),
        "weekday_days": costs["weekday_days"],
        "weekend_days": costs["weekend_days"],
        "driver_weekday_rate": float(costs["driver_weekday_rate"]),
        "driver_weekend_rate": float(costs["driver_weekend_rate"]),
    }
    request.session[DETAILS_SESSION_KEY] = booking_details
    request.session.modified = True

    return {
        "car": car,
        "booking_details": booking_details,
        "personal_info": personal_info,
        "number_of_days": costs["number_of_days"],
        "total_price": costs["total_price"],
        "driver_fee": costs["driver_fee"],
        "convenience_fee": costs["convenience_fee"],
        "grand_total": costs["grand_total"],
        "with_driver": booking_details.get("with_driver", False),
        "weekday_days": costs["weekday_days"],
        "weekend_days": costs["weekend_days"],
        "driver_weekday_rate": costs["driver_weekday_rate"],
        "driver_weekend_rate": costs["driver_weekend_rate"],
        "is_verified": is_verified,
        "profile": getattr(request.user, "profile", None),
        "is_advance_booking": booking_details.get("is_advance_booking", False),
    }
