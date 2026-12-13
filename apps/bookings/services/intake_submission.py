"""Booking submission data model and verification before persistence."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time
from typing import Any

from django.utils.dateparse import parse_date

from apps.bookings.models import Booking, PickupLocation
from apps.rentals.models import Car, Driver
from apps.users.models import Profile


def lock_and_verify_customer_eligibility(
    user, *, pickup_date: date | None = None, return_date: date | None = None
) -> Profile:
    """Lock the customer's Profile inside an atomic block and enforce can_book + overlap rules."""
    Profile.objects.get_or_create(user=user)
    profile = Profile.objects.select_for_update().get(user=user)
    if not profile.can_book(target_pickup_date=pickup_date):
        raise BookingIntakeError(
            "You cannot make a new booking at this time. "
            "Please complete your existing booking or verify your account.",
            redirect_name="booking_list",
        )
    if (
        pickup_date
        and return_date
        and Booking.objects.filter(
            user=user,
            status__in=[
                Booking.Status.PENDING,
                Booking.Status.PENDING_CONFIRMATION,
                Booking.Status.APPROVED,
                Booking.Status.PAID,
                Booking.Status.PENALTY,
            ],
            pickup_date__lt=return_date,
            return_date__gt=pickup_date,
        ).exists()
    ):
        raise BookingIntakeError(
            "You already have an active booking overlapping this period.",
            redirect_name="booking_list",
        )
    return profile


class BookingIntakeError(Exception):
    """Domain exception raised during booking intake validation or persistence."""

    def __init__(
        self, message: str, *, redirect_name: str = "home", level: str = "error"
    ):
        super().__init__(message)
        self.message = message
        self.redirect_name = redirect_name
        self.level = level


@dataclass(frozen=True)
class BookingSubmission:
    booking_details: dict[str, Any]
    personal_info: dict[str, Any]
    pickup_date: date
    return_date: date
    pickup_time: time | None
    pickup_location: PickupLocation
    payment_method: str
    with_driver: bool
    is_advance_booking: bool

    @property
    def number_of_days(self) -> int:
        return max((self.return_date - self.pickup_date).days, 1)


def build_submission(
    request,
    car: Car,
    *,
    details_session_key: str = "booking_details",
    personal_session_key: str = "personal_info",
    selected_car_session_key: str = "selected_car",
) -> BookingSubmission:
    """Validate intake session contents and assemble a validated BookingSubmission."""
    selected_car_id = request.session.get(selected_car_session_key, {}).get("id")
    if selected_car_id is None or str(selected_car_id) != str(car.id):
        raise BookingIntakeError(
            "Selected vehicle does not match your booking session. Please select a car and try again.",
            redirect_name="home",
        )

    booking_details = request.session.get(details_session_key)
    personal_info = request.session.get(personal_session_key)

    if not booking_details or not personal_info:
        raise BookingIntakeError(
            "Your session expired or booking details are missing. Please start again."
        )

    pickup_date = parse_date(booking_details.get("pickup_date", ""))
    return_date = parse_date(booking_details.get("return_date", ""))
    pickup_time_str = booking_details.get("pickup_time", "")
    try:
        pickup_time = (
            datetime.strptime(pickup_time_str, "%I:%M %p").time()
            if pickup_time_str
            else None
        )
    except ValueError as exc:
        raise BookingIntakeError(
            "Incomplete booking details found in session. Please restart the booking."
        ) from exc
    pickup_loc_name = booking_details.get("pickup_location", "")
    payment_method = booking_details.get("payment_method", "")
    with_driver = booking_details.get("with_driver", False)
    is_advance_booking = booking_details.get("is_advance_booking", False)

    try:
        pickup_location = PickupLocation.objects.get(name=pickup_loc_name)
    except PickupLocation.DoesNotExist as exc:
        raise BookingIntakeError("Invalid pickup location selected.") from exc

    if not all(
        [pickup_date, return_date, pickup_time, pickup_loc_name, payment_method]
    ):
        raise BookingIntakeError(
            "Incomplete booking details found in session. Please restart the booking."
        )

    if pickup_date > return_date:
        raise BookingIntakeError("Return date must be on or after the pickup date.")

    if car.status == Car.Status.BOOKED:
        raise BookingIntakeError("Sorry, this car was just booked by someone else.")

    if not is_advance_booking:
        if car.get_available_count_for_dates(pickup_date, return_date) <= 0:
            raise BookingIntakeError(
                f"Sorry, {car.name} is no longer available for the selected dates. Please choose different dates."
            )

    if Booking.objects.filter(
        user=request.user,
        status__in=[
            Booking.Status.PENDING,
            Booking.Status.PENDING_CONFIRMATION,
            Booking.Status.APPROVED,
            Booking.Status.PAID,
            Booking.Status.PENALTY,
        ],
        pickup_date__lt=return_date,
        return_date__gt=pickup_date,
    ).exists():
        raise BookingIntakeError(
            "You already have an active booking overlapping this period.",
            redirect_name="booking_list",
        )

    if with_driver:
        if not car.driver_available:
            raise BookingIntakeError(
                "Sorry, driver service is not available for this car."
            )
        if Driver.get_available_driver_count(pickup_date, return_date) <= 0:
            raise BookingIntakeError(
                "Sorry, no driver is available for the selected dates."
            )

    return BookingSubmission(
        booking_details=booking_details,
        personal_info=personal_info,
        pickup_date=pickup_date,
        return_date=return_date,
        pickup_time=pickup_time,
        pickup_location=pickup_location,
        payment_method=payment_method,
        with_driver=with_driver,
        is_advance_booking=is_advance_booking,
    )
