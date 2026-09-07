from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from django.contrib.auth.models import User
from django.db import transaction
from django.http import QueryDict
from django.utils import timezone
from django.utils.dateparse import parse_date

from apps.admin_panel.models import Notification
from apps.bookings.models import AdvanceBookingRequest, Booking, PickupLocation
from apps.bookings.queries.availability import find_available_instance
from apps.bookings.services import AdvanceBookingService
from apps.bookings.services.pricing import calculate_booking_costs
from apps.bookings.services.time_formatting import (
    format_time_12_hour as shared_format_time_12_hour,
    format_time_24_hour as shared_format_time_24_hour,
)
from apps.rentals.models import Car, CarInstance, Driver
from apps.users.models import Profile


SELECTED_CAR_SESSION_KEY = "selected_car"
BOOKING_DETAILS_SESSION_KEY = "booking_details"
PERSONAL_INFO_SESSION_KEY = "personal_info"


class BookingIntakeError(Exception):
    def __init__(self, message, *, redirect_name="home", level="error"):
        super().__init__(message)
        self.message = message
        self.redirect_name = redirect_name
        self.level = level


@dataclass
class StepOneEvaluation:
    is_valid: bool = True
    messages: list[tuple[str, str]] = field(default_factory=list)
    is_advance_booking: bool = False
    available_driver_count: int | None = None
    advance_eligible_instances: list = field(default_factory=list)
    advance_active_bookings: list = field(default_factory=list)
    advance_earliest_available: object | None = None

    def add_error(self, message):
        self.is_valid = False
        self.messages.append(("error", message))

    def add_info(self, message):
        self.messages.append(("info", message))


@dataclass(frozen=True)
class BookingSubmission:
    booking_details: dict
    personal_info: dict
    pickup_date: object
    return_date: object
    pickup_time: object
    pickup_location: PickupLocation
    payment_method: str
    with_driver: bool
    is_advance_booking: bool

    @property
    def number_of_days(self):
        return max((self.return_date - self.pickup_date).days, 1)


def format_time_24_hour(time_str_12hr):
    return shared_format_time_24_hour(time_str_12hr)


def format_time_12_hour(time_str_24hr):
    return shared_format_time_12_hour(time_str_24hr)


def clear_intake_session(request, *, clear_selected_car=False):
    request.session.pop(BOOKING_DETAILS_SESSION_KEY, None)
    request.session.pop(PERSONAL_INFO_SESSION_KEY, None)
    if clear_selected_car:
        request.session.pop(SELECTED_CAR_SESSION_KEY, None)
    request.session.modified = True


def seed_selected_car_session(request, car):
    request.session[SELECTED_CAR_SESSION_KEY] = {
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


def initialize_intake_session(request, car):
    clear_intake_session(request)
    seed_selected_car_session(request, car)


def get_selected_car_id(request):
    return request.session.get(SELECTED_CAR_SESSION_KEY, {}).get("id")


def get_active_rental(user):
    return Booking.objects.filter(
        user=user,
        status=Booking.Status.PAID,
        car_instance__status=CarInstance.Status.IN_USE,
    ).first()


def build_step_one_state(source=None):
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
    pickup_time_value = source.get("pickup_time")
    if hasattr(pickup_time_value, "strftime"):
        pickup_time_24hr = pickup_time_value.strftime("%H:%M")
    elif not pickup_time_24hr and pickup_time_value:
        pickup_time_24hr = format_time_24_hour(pickup_time_value)

    with_driver = source.get("with_driver", False)
    if isinstance(source, QueryDict):
        with_driver = source.get("with_driver") == "on"
    else:
        with_driver = str(with_driver).lower() in {"1", "true", "on"} or with_driver is True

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


def build_step_two_state(source=None):
    if not source:
        return {"first_name": "", "last_name": "", "fb_username": "", "phone": ""}

    return {
        "first_name": source.get("first_name", ""),
        "last_name": source.get("last_name", ""),
        "fb_username": source.get("fb_username", ""),
        "phone": source.get("phone", ""),
    }


def build_step_one_context(request, car, *, step_state=None, evaluation=None):
    active_booking = get_active_rental(request.user)
    context = {
        "session_details": request.session.get(BOOKING_DETAILS_SESSION_KEY, {}),
        "step_state": step_state
        or build_step_one_state(request.session.get(BOOKING_DETAILS_SESSION_KEY, {})),
        "car": car,
        "pickup_locations": PickupLocation.objects.filter(is_rental_office=False).order_by(
            "name"
        ),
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
            context["advance_eligible_instances"] = evaluation.advance_eligible_instances
            context["advance_active_bookings"] = evaluation.advance_active_bookings
            context["advance_earliest_available"] = evaluation.advance_earliest_available

    return context


def build_step_two_context(request, car, *, step_state=None, field_errors=None):
    return {
        "step_state": step_state
        or build_step_two_state(request.session.get(PERSONAL_INFO_SESSION_KEY, {})),
        "session_info": request.session.get(PERSONAL_INFO_SESSION_KEY, {}),
        "field_errors": field_errors or {},
        "car": car,
    }


def evaluate_step_one_submission(user, car, cleaned_data):
    evaluation = StepOneEvaluation()
    pickup_date = cleaned_data["pickup_date"]
    return_date = cleaned_data["return_date"]
    with_driver = cleaned_data.get("with_driver", False)

    active_booking = get_active_rental(user)
    if active_booking:
        from django.conf import settings

        buffer_days = getattr(settings, "ADVANCE_BOOKING_MAINTENANCE_BUFFER_DAYS", 2)
        is_same_car = active_booking.car_id == car.id
        if is_same_car:
            earliest_allowed = active_booking.return_date
            if pickup_date < earliest_allowed:
                evaluation.add_error(
                    f"You are currently renting this car until "
                    f"{active_booking.return_date.strftime('%b %d, %Y')}. "
                    f"You can extend or re-book starting from "
                    f"{earliest_allowed.strftime('%b %d, %Y')}."
                )
        else:
            earliest_allowed = active_booking.return_date + timedelta(days=buffer_days)
            if pickup_date < earliest_allowed:
                evaluation.add_error(
                    f"You have an ongoing rental until "
                    f"{active_booking.return_date.strftime('%b %d, %Y')}. "
                    f"You can only book a new car starting from "
                    f"{earliest_allowed.strftime('%b %d, %Y')} "
                    f"(includes {buffer_days}-day maintenance buffer)."
                )

    if evaluation.is_valid:
        global_conflict = Booking.objects.filter(
            pickup_date=pickup_date,
            status__in=[
                Booking.Status.PENDING,
                Booking.Status.APPROVED,
                Booking.Status.PAID,
                Booking.Status.PENDING_CONFIRMATION,
            ],
        ).exclude(car_instance__status=CarInstance.Status.IN_USE).exists()
        if global_conflict:
            evaluation.add_error(
                "Selected pickup date is no longer available. Another booking exists for this date across the fleet."
            )

    if evaluation.is_valid:
        standard_instance = find_available_instance(
            car, pickup_date=pickup_date, return_date=return_date
        )
        if not standard_instance:
            advance_eligibility = AdvanceBookingService.check_advance_eligibility(
                car=car,
                pickup_date=pickup_date,
                return_date=return_date,
            )
            if advance_eligibility["is_eligible"]:
                active_bookings = advance_eligibility.get("active_bookings", [])
                if active_bookings:
                    from django.conf import settings

                    buffer_days = getattr(
                        settings, "ADVANCE_BOOKING_MAINTENANCE_BUFFER_DAYS", 2
                    )
                    active_booking_obj = active_bookings[0]
                    active_return = active_booking_obj.return_date
                    is_same_user = active_booking_obj.user_id == user.id

                    if is_same_user:
                        earliest_allowed = active_return
                        if pickup_date < earliest_allowed:
                            evaluation.add_error(
                                f"You are renting this car until {active_return.strftime('%b %d, %Y')}. "
                                f"You can re-book starting from {earliest_allowed.strftime('%b %d, %Y')}."
                            )
                    else:
                        earliest_allowed = active_return + timedelta(days=buffer_days + 1)
                        if pickup_date <= active_return + timedelta(days=buffer_days):
                            evaluation.add_error(
                                f"This car is in use until {active_return.strftime('%b %d, %Y')}. "
                                f"Please select a pickup date on or after "
                                f"{earliest_allowed.strftime('%b %d, %Y')} "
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
            available_driver_count = Driver.get_available_driver_count(
                pickup_date=pickup_date,
                return_date=return_date,
            )
            evaluation.available_driver_count = available_driver_count
            if available_driver_count <= 0:
                evaluation.add_error(
                    "No drivers available for the selected dates. Please choose different dates or proceed without a driver."
                )

    return evaluation


def store_booking_details_session(request, cleaned_data, *, is_advance_booking):
    pickup_time_24hr = cleaned_data["pickup_time"].strftime("%H:%M")
    request.session[BOOKING_DETAILS_SESSION_KEY] = {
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
    return request.session[BOOKING_DETAILS_SESSION_KEY]


def store_verified_personal_info_session(request):
    profile = request.user.profile
    request.session[PERSONAL_INFO_SESSION_KEY] = {
        "first_name": request.user.first_name or "",
        "last_name": request.user.last_name or "",
        "fb_username": profile.fb_username or "",
        "phone": profile.phone or "",
    }
    request.session.modified = True
    return request.session[PERSONAL_INFO_SESSION_KEY]


def store_personal_info_session(request, cleaned_data):
    request.session[PERSONAL_INFO_SESSION_KEY] = {
        "first_name": cleaned_data["first_name"],
        "last_name": cleaned_data["last_name"],
        "fb_username": cleaned_data["fb_username"],
        "phone": cleaned_data["phone"],
    }
    request.session.modified = True
    return request.session[PERSONAL_INFO_SESSION_KEY]


def build_summary_context(request, car, *, is_verified):
    booking_details = request.session.get(BOOKING_DETAILS_SESSION_KEY, {})
    personal_info = request.session.get(PERSONAL_INFO_SESSION_KEY, {})
    costs = calculate_booking_costs(car, booking_details)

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
    request.session[BOOKING_DETAILS_SESSION_KEY] = booking_details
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
        "profile": request.user.profile,
        "is_advance_booking": booking_details.get("is_advance_booking", False),
    }


def build_submission(request, car):
    booking_details = request.session.get(BOOKING_DETAILS_SESSION_KEY)
    personal_info = request.session.get(PERSONAL_INFO_SESSION_KEY)

    if not booking_details or not personal_info:
        raise BookingIntakeError(
            "Your session expired or booking details are missing. Please start again."
        )

    pickup_date = parse_date(booking_details.get("pickup_date", ""))
    return_date = parse_date(booking_details.get("return_date", ""))
    pickup_time_str = booking_details.get("pickup_time", "")
    pickup_time = (
        datetime.strptime(pickup_time_str, "%I:%M %p").time()
        if pickup_time_str
        else None
    )
    pickup_location_name = booking_details.get("pickup_location", "")
    payment_method = booking_details.get("payment_method", "")
    with_driver = booking_details.get("with_driver", False)
    is_advance_booking = booking_details.get("is_advance_booking", False)

    try:
        pickup_location = PickupLocation.objects.get(name=pickup_location_name)
    except PickupLocation.DoesNotExist as exc:
        raise BookingIntakeError("Invalid pickup location selected.") from exc

    if not all([pickup_date, return_date, pickup_time, pickup_location_name, payment_method]):
        raise BookingIntakeError(
            "Incomplete booking details found in session. Please restart the booking."
        )

    if pickup_date > return_date:
        raise BookingIntakeError("Return date must be on or after the pickup date.")

    if car.status == Car.Status.BOOKED:
        raise BookingIntakeError(
            "Sorry, this car was just booked by someone else."
        )

    if not is_advance_booking:
        available_count = car.get_available_count_for_dates(pickup_date, return_date)
        if available_count <= 0:
            raise BookingIntakeError(
                f"Sorry, {car.name} is no longer available for the selected dates. Please choose different dates."
            )

    existing_user_booking = Booking.objects.filter(
        user=request.user,
        status__in=[
            Booking.Status.PENDING,
            Booking.Status.APPROVED,
            Booking.Status.PAID,
        ],
        pickup_date__lt=return_date,
        return_date__gt=pickup_date,
    ).exists()
    if existing_user_booking:
        raise BookingIntakeError(
            "You already have an active booking overlapping this period.",
            redirect_name="booking_list",
        )

    if with_driver:
        if not car.driver_available:
            raise BookingIntakeError(
                "Sorry, driver service is not available for this car."
            )

        available_driver_count = Driver.get_available_driver_count(
            pickup_date, return_date
        )
        if available_driver_count <= 0:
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


def _update_user_and_profile(user, personal_info, files, *, with_driver):
    profile, _ = Profile.objects.get_or_create(user=user)

    first_name = personal_info.get("first_name")
    last_name = personal_info.get("last_name")
    user_updated_fields = []
    if first_name and user.first_name != first_name:
        user.first_name = first_name
        user_updated_fields.append("first_name")
    if last_name and user.last_name != last_name:
        user.last_name = last_name
        user_updated_fields.append("last_name")
    if user_updated_fields:
        user.save(update_fields=user_updated_fields)

    profile.fb_username = personal_info.get("fb_username")
    profile.phone = personal_info.get("phone")

    if "valid_id_front" in files:
        profile.valid_id_front = files["valid_id_front"]
    if "valid_id_back" in files:
        profile.valid_id_back = files["valid_id_back"]
    if not with_driver:
        if "drivers_license_front" in files:
            profile.drivers_license_front = files["drivers_license_front"]
        if "drivers_license_back" in files:
            profile.drivers_license_back = files["drivers_license_back"]

    profile.save()
    return profile


def _create_admin_notifications(booking):
    admins = User.objects.filter(is_staff=True)
    for admin in admins:
        Notification.objects.create(
            user=admin,
            message=f"New booking #{booking.id} from {booking.user.username} requires approval.",
            link=f"/admin_panel/adminBookings/?tab=bookings&highlight={booking.id}",
        )


def create_booking_from_submission(request, car, submission):
    try:
        with transaction.atomic():
            _update_user_and_profile(
                request.user,
                submission.personal_info,
                request.FILES,
                with_driver=submission.with_driver,
            )

            booking_status = (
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
                status=booking_status,
                is_advance_booking=submission.is_advance_booking,
            )

            if submission.is_advance_booking:
                _configure_advance_booking(booking, car, submission)
            else:
                _reserve_standard_instance(booking, car, submission)

            _create_admin_notifications(booking)
            return booking
    except BookingIntakeError:
        raise
    except Exception as exc:
        raise BookingIntakeError(
            f"An unexpected error occurred while saving your booking: {exc}. Please try again."
        ) from exc


def _configure_advance_booking(booking, car, submission):
    from django.conf import settings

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

    grace_hours = getattr(settings, "ADVANCE_BOOKING_GRACE_HOURS", 48)
    booking.blocks_car_instance = target_instance
    booking.grace_period_expires = timezone.now() + timedelta(hours=grace_hours)
    if eligibility["active_bookings"]:
        booking.conflicting_with_active_booking = eligibility["active_bookings"][0]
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
        active_renter_booking=eligibility["active_bookings"][0]
        if eligibility["active_bookings"]
        else None,
        status=AdvanceBookingRequest.Status.PENDING,
    )


def _reserve_standard_instance(booking, car, submission):
    instance = find_available_instance(
        car,
        for_update=True,
        pickup_date=submission.pickup_date,
        return_date=submission.return_date,
    )
    if not instance:
        raise BookingIntakeError(
            "No available car instance to reserve. Please try different dates or a different car."
        )

    booking.car_instance = instance
    booking.save(update_fields=["car_instance", "updated_at"])
    instance.status = CarInstance.Status.BOOKED
    instance.save(update_fields=["status", "updated_at"])


def build_occupied_dates_payload(request, car):
    from django.conf import settings

    today = timezone.localdate()
    buffer_days = getattr(settings, "ADVANCE_BOOKING_MAINTENANCE_BUFFER_DAYS", 2)

    total_inventory = car.instances.exclude(
        status=CarInstance.Status.MAINTENANCE
    ).count()
    if total_inventory == 0:
        return {
            "success": True,
            "blocked_ranges": [],
            "blocked_dates": [],
            "earliest_available": None,
            "is_in_use": False,
            "buffer_days": buffer_days,
            "total_blocked_days": 365,
            "error": "No operational vehicles available",
        }

    active_bookings = Booking.objects.filter(
        car=car,
        status__in=[
            Booking.Status.PENDING,
            Booking.Status.APPROVED,
            Booking.Status.PAID,
            Booking.Status.PENDING_CONFIRMATION,
        ],
        return_date__gte=today,
    ).order_by("pickup_date")

    daily_usage = {}
    blocked_ranges = []

    for booking in active_bookings:
        start_date = max(booking.pickup_date, today)
        is_own_booking = (
            request.user.is_authenticated and booking.user_id == request.user.id
        )
        end_date_with_buffer = (
            booking.return_date
            if is_own_booking
            else booking.return_date + timedelta(days=buffer_days)
        )

        blocked_ranges.append(
            {
                "from": booking.pickup_date.strftime("%Y-%m-%d"),
                "to": end_date_with_buffer.strftime("%Y-%m-%d"),
                "booking_id": booking.id,
                "status": booking.status,
                "type": "own_booking" if is_own_booking else "booking_with_buffer",
            }
        )

        current_date = start_date
        while current_date <= end_date_with_buffer:
            date_str = current_date.strftime("%Y-%m-%d")
            daily_usage[date_str] = daily_usage.get(date_str, 0) + 1
            current_date += timedelta(days=1)

    blocked_dates = [
        date_str
        for date_str, usage_count in daily_usage.items()
        if usage_count >= total_inventory
    ]

    global_pickup_dates = Booking.objects.filter(
        status__in=[
            Booking.Status.PENDING,
            Booking.Status.APPROVED,
            Booking.Status.PAID,
            Booking.Status.PENDING_CONFIRMATION,
        ],
        pickup_date__gte=today,
    ).exclude(car_instance__status=CarInstance.Status.IN_USE).values_list(
        "pickup_date", flat=True
    )
    for pickup_date in global_pickup_dates:
        pickup_str = pickup_date.strftime("%Y-%m-%d")
        if pickup_str not in blocked_dates:
            blocked_dates.append(pickup_str)
    blocked_dates.sort()

    earliest_available = None
    check_date = today + timedelta(days=1)
    for _ in range(90):
        check_str = check_date.strftime("%Y-%m-%d")
        if check_str not in blocked_dates:
            earliest_available = check_str
            break
        check_date += timedelta(days=1)

    in_use_booking = Booking.objects.filter(
        car=car,
        status=Booking.Status.PAID,
        car_instance__status=CarInstance.Status.IN_USE,
    ).first()

    return {
        "success": True,
        "blocked_ranges": blocked_ranges,
        "blocked_dates": blocked_dates,
        "is_in_use": in_use_booking is not None,
        "earliest_available": earliest_available,
        "buffer_days": buffer_days,
        "total_blocked_days": len(blocked_dates),
        "total_inventory": total_inventory,
    }
