"""Booking Intake Service orchestrating intake sessions, evaluations, and atomic booking creation."""

from __future__ import annotations

import logging
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.models import User
from django.db import transaction
from django.utils import timezone

from apps.admin_panel.models import Notification
from apps.bookings.models import AdvanceBookingRequest, Booking
from apps.bookings.services.advance_booking_service import AdvanceBookingService
from apps.bookings.services.customer_intake import CustomerIntakeService
from apps.bookings.services.fleet_availability import build_occupied_dates_payload
from apps.bookings.services.intake_context import (
    DETAILS_SESSION_KEY,
    PERSONAL_SESSION_KEY,
    build_step_one_context,
    build_step_one_state,
    build_summary_context,
    get_active_rental,
    store_booking_details,
)
from apps.bookings.services.intake_evaluator import (
    StepOneEvaluation,
    evaluate_step_one_submission,
)
from apps.bookings.services.intake_submission import (
    BookingIntakeError,
    BookingSubmission,
    lock_and_verify_customer_eligibility,
)
from apps.bookings.services.intake_submission import (
    build_submission as assemble_submission,
)
from apps.rentals.models import Car, CarInstance
from apps.users.models import Profile

logger = logging.getLogger(__name__)

SELECTED_CAR_SESSION_KEY = "selected_car"
BOOKING_DETAILS_SESSION_KEY = DETAILS_SESSION_KEY
PERSONAL_INFO_SESSION_KEY = PERSONAL_SESSION_KEY


class BookingIntakeService:
    """Domain service managing multi-step intake session, validation, and atomic creation."""

    CAR_SESSION_KEY = SELECTED_CAR_SESSION_KEY
    DETAILS_SESSION_KEY = BOOKING_DETAILS_SESSION_KEY
    PERSONAL_SESSION_KEY = PERSONAL_INFO_SESSION_KEY

    build_step_one_state = staticmethod(build_step_one_state)
    build_step_one_context = staticmethod(build_step_one_context)
    evaluate_step_one_submission = staticmethod(evaluate_step_one_submission)
    store_booking_details = staticmethod(store_booking_details)
    build_summary_context = staticmethod(build_summary_context)
    build_submission = staticmethod(assemble_submission)
    build_occupied_dates_payload = staticmethod(build_occupied_dates_payload)
    get_active_rental = staticmethod(get_active_rental)

    @classmethod
    def clear_session(cls, request, *, clear_selected_car: bool = False) -> None:
        request.session.pop(cls.DETAILS_SESSION_KEY, None)
        request.session.pop(cls.PERSONAL_SESSION_KEY, None)
        if clear_selected_car:
            request.session.pop(cls.CAR_SESSION_KEY, None)
        request.session.modified = True

    @classmethod
    def seed_selected_car(cls, request, car: Car) -> None:
        request.session[cls.CAR_SESSION_KEY] = {
            "id": car.id,
            "name": car.name,
            "brand": car.get_brand_display(),
            "fuel_type": car.get_fuel_type_display(),
            "transmission": car.get_transmission_display(),
            "category": car.get_category_display(),
            "mileage": car.mileage,
            "seats": car.seats,
            "price": str(car.price),
            "image_url": car.image.url if car.image else "",
        }
        request.session.modified = True

    @classmethod
    def initialize_session(cls, request, car: Car) -> None:
        cls.clear_session(request)
        cls.seed_selected_car(request, car)

    @classmethod
    def get_selected_car_id(cls, request) -> int | None:
        return request.session.get(cls.CAR_SESSION_KEY, {}).get("id")

    @classmethod
    def create_booking_from_submission(
        cls, request, car: Car, submission: BookingSubmission
    ) -> Booking:
        """Upload identity documents outside DB locks, then atomically persist booking."""
        profile, _ = Profile.objects.get_or_create(user=request.user)
        if not profile.can_book(target_pickup_date=submission.pickup_date):
            raise BookingIntakeError(
                "You cannot make a new booking at this time. "
                "Please complete your existing booking or verify your account.",
                redirect_name="booking_list",
            )

        uploaded_paths: dict[str, str] = {}
        try:
            uploaded_paths = CustomerIntakeService.upload_identity_documents(
                request.FILES,
                with_driver=submission.with_driver,
            )
            with transaction.atomic():
                lock_and_verify_customer_eligibility(
                    request.user,
                    pickup_date=submission.pickup_date,
                    return_date=submission.return_date,
                )
                CustomerIntakeService.update_customer_profile(
                    request.user,
                    submission.personal_info,
                    {},
                    with_driver=submission.with_driver,
                    preuploaded_paths=uploaded_paths,
                )

                status = (
                    Booking.Status.PENDING_CONFIRMATION
                    if submission.is_advance_booking
                    else Booking.Status.PENDING
                )
                booking = Booking.objects.create(
                    user=request.user,
                    car=car,
                    car_instance=None,
                    pickup_date=submission.pickup_date,
                    return_date=submission.return_date,
                    pickup_time=submission.pickup_time,
                    pickup_location=submission.pickup_location,
                    payment_method=submission.payment_method,
                    with_driver=submission.with_driver,
                    daily_rate=car.price,
                    number_of_days=submission.number_of_days,
                    status=status,
                    is_advance_booking=submission.is_advance_booking,
                )

                if submission.is_advance_booking:
                    cls._configure_advance_booking(booking, car, submission)
                else:
                    cls._reserve_standard_instance(booking, car, submission)

                cls._create_admin_notifications(booking)
                return booking
        except BookingIntakeError:
            CustomerIntakeService.cleanup_uploaded_documents(uploaded_paths)
            raise
        except Exception as exc:
            CustomerIntakeService.cleanup_uploaded_documents(uploaded_paths)
            logger.exception("Error creating booking from submission")
            raise BookingIntakeError(
                "An unexpected error occurred while saving your booking. Please try again."
            ) from exc

    @classmethod
    def _configure_advance_booking(
        cls, booking: Booking, car: Car, submission: BookingSubmission
    ) -> None:
        eligibility = AdvanceBookingService.check_advance_eligibility(
            car=car,
            pickup_date=submission.pickup_date,
            return_date=submission.return_date,
        )
        if not eligibility["is_eligible"] or not eligibility["eligible_instances"]:
            raise BookingIntakeError(
                "No eligible instances for advance booking. Please try different dates."
            )

        target_instance = (
            CarInstance.objects.select_for_update(skip_locked=True)
            .filter(pk=eligibility["eligible_instances"][0].pk)
            .first()
        )
        if not target_instance:
            raise BookingIntakeError(
                "Could not lock the target instance for advance booking. Please try again."
            )

        # Re-verify under the row lock: eligibility was computed before locking
        is_available, active_booking = target_instance.will_be_available_by(
            submission.pickup_date
        )
        if not is_available:
            raise BookingIntakeError(
                "Selected vehicle is no longer available for advance booking. Please try different dates."
            )
        if AdvanceBookingService._is_instance_blocked(
            target_instance,
            submission.pickup_date,
            submission.return_date,
            exclude_booking_pk=booking.pk,
        ):
            raise BookingIntakeError(
                "Another booking has already reserved this vehicle slot. Please try different dates."
            )

        grace_hours = getattr(settings, "ADVANCE_BOOKING_GRACE_HOURS", 48)
        booking.blocks_car_instance = target_instance
        booking.grace_period_expires = timezone.now() + timedelta(hours=grace_hours)
        if active_booking:
            booking.conflicting_with_active_booking = active_booking
        booking.save(
            update_fields=[
                "blocks_car_instance",
                "grace_period_expires",
                "conflicting_with_active_booking",
                "updated_at",
            ]
        )
        AdvanceBookingRequest.objects.create(
            booking=booking,
            active_renter_booking=active_booking,
            status=AdvanceBookingRequest.Status.PENDING,
        )

    @classmethod
    def _reserve_standard_instance(
        cls, booking: Booking, car: Car, submission: BookingSubmission
    ) -> None:
        instance = Booking.objects.find_available_instance(
            car,
            for_update=True,
            pickup_date=submission.pickup_date,
            return_date=submission.return_date,
            exclude_booking_pk=booking.pk,
        )
        if not instance:
            raise BookingIntakeError(
                "No available car instance to reserve. Please try different dates or a different car."
            )

        booking.car_instance = instance
        booking.save(update_fields=["car_instance", "updated_at"])
        instance.status = CarInstance.Status.BOOKED
        instance.save(update_fields=["status", "updated_at"])

    @classmethod
    def _create_admin_notifications(cls, booking: Booking) -> None:
        Notification.objects.bulk_create(
            [
                Notification(
                    user=admin,
                    message=f"New booking #{booking.id} from {booking.user.username} requires approval.",
                    link=f"/admin_panel/adminBookings/?tab=bookings&highlight={booking.id}",
                )
                for admin in User.objects.filter(is_staff=True)
            ]
        )


__all__ = [
    "BOOKING_DETAILS_SESSION_KEY",
    "PERSONAL_INFO_SESSION_KEY",
    "SELECTED_CAR_SESSION_KEY",
    "BookingIntakeError",
    "BookingIntakeService",
    "BookingSubmission",
    "StepOneEvaluation",
]
