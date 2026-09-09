"""Backward-compatible facade for decomposed booking intake services."""

from __future__ import annotations

from apps.bookings.services.customer_intake import (
    PERSONAL_INFO_SESSION_KEY,
    CustomerIntakeService,
)
from apps.bookings.services.fleet_availability import build_occupied_dates_payload
from apps.bookings.services.intake_service import (
    BOOKING_DETAILS_SESSION_KEY,
    SELECTED_CAR_SESSION_KEY,
    BookingIntakeError,
    BookingIntakeService,
    BookingSubmission,
    StepOneEvaluation,
)
from apps.bookings.services.pricing import (
    BookingPricingService,
    calculate_booking_costs,
)
from apps.bookings.services.time_formatting import (
    format_time_12_hour,
    format_time_24_hour,
)

# Backwards compatible function wrappers delegating to BookingIntakeService & CustomerIntakeService
clear_intake_session = BookingIntakeService.clear_session
seed_selected_car_session = BookingIntakeService.seed_selected_car
initialize_intake_session = BookingIntakeService.initialize_session
get_selected_car_id = BookingIntakeService.get_selected_car_id
get_active_rental = BookingIntakeService.get_active_rental

build_step_one_state = BookingIntakeService.build_step_one_state
build_step_one_context = BookingIntakeService.build_step_one_context
evaluate_step_one_submission = BookingIntakeService.evaluate_step_one_submission
store_booking_details_session = BookingIntakeService.store_booking_details

build_step_two_state = CustomerIntakeService.build_step_two_state
build_step_two_context = CustomerIntakeService.build_step_two_context
store_personal_info_session = CustomerIntakeService.store_personal_info
store_verified_personal_info_session = (
    CustomerIntakeService.store_verified_personal_info
)

build_summary_context = BookingIntakeService.build_summary_context
build_submission = BookingIntakeService.build_submission
create_booking_from_submission = BookingIntakeService.create_booking_from_submission

__all__ = [
    "BOOKING_DETAILS_SESSION_KEY",
    "PERSONAL_INFO_SESSION_KEY",
    "SELECTED_CAR_SESSION_KEY",
    "BookingIntakeError",
    "BookingIntakeService",
    "BookingPricingService",
    "BookingSubmission",
    "CustomerIntakeService",
    "StepOneEvaluation",
    "build_occupied_dates_payload",
    "build_step_one_context",
    "build_step_one_state",
    "build_step_two_context",
    "build_step_two_state",
    "build_submission",
    "build_summary_context",
    "calculate_booking_costs",
    "clear_intake_session",
    "create_booking_from_submission",
    "evaluate_step_one_submission",
    "format_time_12_hour",
    "format_time_24_hour",
    "get_active_rental",
    "get_selected_car_id",
    "initialize_intake_session",
    "seed_selected_car_session",
    "store_booking_details_session",
    "store_personal_info_session",
    "store_verified_personal_info_session",
]
