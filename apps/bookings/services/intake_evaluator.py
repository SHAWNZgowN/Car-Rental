"""Evaluation logic for Step 1 of the booking intake workflow."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from django.conf import settings
from django.contrib.auth.models import User

from apps.bookings.models import Booking
from apps.bookings.services.advance_booking_service import AdvanceBookingService
from apps.rentals.models import Car, CarInstance, Driver


@dataclass
class StepOneEvaluation:
    is_valid: bool = True
    messages: list[tuple[str, str]] = field(default_factory=list)
    is_advance_booking: bool = False
    available_driver_count: int | None = None
    advance_eligible_instances: list = field(default_factory=list)
    advance_active_bookings: list = field(default_factory=list)
    advance_earliest_available: object | None = None

    def add_error(self, message: str) -> None:
        self.is_valid = False
        self.messages.append(("error", message))

    def add_info(self, message: str) -> None:
        self.messages.append(("info", message))


def evaluate_step_one_submission(
    user: User, car: Car, cleaned_data: dict[str, Any]
) -> StepOneEvaluation:
    """Evaluate date availability, fleet conflicts, advance booking eligibility, and driver availability."""
    evaluation = StepOneEvaluation()
    pickup_date = cleaned_data["pickup_date"]
    return_date = cleaned_data["return_date"]
    with_driver = cleaned_data.get("with_driver", False)

    active_booking = Booking.objects.filter(
        user=user,
        status=Booking.Status.PAID,
        car_instance__status=CarInstance.Status.IN_USE,
    ).first()

    if active_booking:
        buffer_days = getattr(settings, "ADVANCE_BOOKING_MAINTENANCE_BUFFER_DAYS", 2)
        if active_booking.car_id == car.id:
            earliest = active_booking.return_date
            if pickup_date < earliest:
                evaluation.add_error(
                    f"You are currently renting this car until {active_booking.return_date.strftime('%b %d, %Y')}. "
                    f"You can extend or re-book starting from {earliest.strftime('%b %d, %Y')}."
                )
        else:
            earliest = active_booking.return_date + timedelta(days=buffer_days)
            if pickup_date < earliest:
                evaluation.add_error(
                    f"You have an ongoing rental until {active_booking.return_date.strftime('%b %d, %Y')}. "
                    f"You can only book a new car starting from {earliest.strftime('%b %d, %Y')} "
                    f"(includes {buffer_days}-day maintenance buffer)."
                )

    if evaluation.is_valid:
        global_conflict = (
            Booking.objects.filter(
                pickup_date=pickup_date,
                status__in=[
                    Booking.Status.PENDING,
                    Booking.Status.APPROVED,
                    Booking.Status.PAID,
                    Booking.Status.PENDING_CONFIRMATION,
                ],
            )
            .exclude(car_instance__status=CarInstance.Status.IN_USE)
            .exists()
        )
        if global_conflict:
            evaluation.add_error(
                "Selected pickup date is no longer available. Another booking exists for this date across the fleet."
            )

    if evaluation.is_valid:
        standard_instance = Booking.objects.find_available_instance(
            car, pickup_date=pickup_date, return_date=return_date
        )
        if not standard_instance:
            advance_eligibility = AdvanceBookingService.check_advance_eligibility(
                car=car, pickup_date=pickup_date, return_date=return_date
            )
            if advance_eligibility["is_eligible"]:
                active_bookings = advance_eligibility.get("active_bookings", [])
                if active_bookings:
                    buffer_days = getattr(
                        settings, "ADVANCE_BOOKING_MAINTENANCE_BUFFER_DAYS", 2
                    )
                    active_return = active_bookings[0].return_date
                    if active_bookings[0].user_id == user.id:
                        if pickup_date < active_return:
                            evaluation.add_error(
                                f"You are renting this car until {active_return.strftime('%b %d, %Y')}. "
                                f"You can re-book starting from {active_return.strftime('%b %d, %Y')}."
                            )
                    else:
                        earliest_allowed = active_return + timedelta(
                            days=buffer_days + 1
                        )
                        if pickup_date <= active_return + timedelta(days=buffer_days):
                            evaluation.add_error(
                                f"This car is in use until {active_return.strftime('%b %d, %Y')}. "
                                f"Please select a pickup date on or after {earliest_allowed.strftime('%b %d, %Y')} "
                                f"(includes {buffer_days}-day maintenance buffer)."
                            )

                if evaluation.is_valid:
                    evaluation.is_advance_booking = True
                    evaluation.advance_eligible_instances = advance_eligibility[
                        "eligible_instances"
                    ]
                    evaluation.advance_active_bookings = advance_eligibility[
                        "active_bookings"
                    ]
                    evaluation.advance_earliest_available = advance_eligibility[
                        "earliest_available"
                    ]
                    evaluation.add_info(
                        "This car is currently in use but will be available for your dates. "
                        "You can request an Advance Booking."
                    )
            else:
                evaluation.add_error(
                    f"Sorry, {car.name} is not available for the selected dates. "
                    "Please choose different dates or select another car."
                )

    if evaluation.is_valid and with_driver:
        if not car.driver_available:
            evaluation.add_error("Driver service is not available for this vehicle.")
        else:
            available_count = Driver.get_available_driver_count(
                pickup_date=pickup_date, return_date=return_date
            )
            evaluation.available_driver_count = available_count
            if available_count <= 0:
                evaluation.add_error(
                    "No drivers available for the selected dates. Please choose different dates or proceed without a driver."
                )

    return evaluation
