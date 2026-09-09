import logging
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import get_object_or_404

from apps.rentals.models import Car

from ..models import Booking
from ..services.booking_intake import build_occupied_dates_payload

logger = logging.getLogger(__name__)


def get_occupied_dates(request, car_id):
    try:
        car = Car.objects.get(pk=car_id)
    except Car.DoesNotExist:
        return JsonResponse({"success": False, "error": "Car not found"}, status=404)

    try:
        return JsonResponse(build_occupied_dates_payload(request, car))
    except Exception:
        logger.exception("Error fetching occupied dates for car %s", car_id)
        return JsonResponse(
            {
                "success": False,
                "error": "Failed to fetch occupied dates",
                "blocked_dates": [],
            },
            status=500,
        )


@login_required
def get_extension_limit(request, booking_id):
    booking = get_object_or_404(
        Booking.objects.select_related("car", "car_instance"),
        pk=booking_id,
        user=request.user,
    )
    try:
        if booking.status != Booking.Status.PAID:
            return JsonResponse(
                {
                    "can_extend": False,
                    "max_date": None,
                    "reason": "Booking must be in PAID status to extend.",
                    "next_booking_start": None,
                    "buffer_days": 0,
                }
            )

        if not booking.car_instance:
            return JsonResponse(
                {
                    "can_extend": False,
                    "max_date": None,
                    "reason": "No vehicle assigned to this booking.",
                    "next_booking_start": None,
                    "buffer_days": 0,
                }
            )

        turnaround_hours = getattr(settings, "ADVANCE_BOOKING_TURNAROUND_HOURS", 24)
        buffer_days = turnaround_hours // 24

        blocking_bookings = (
            Booking.objects.filter(
                blocks_car_instance=booking.car_instance,
                pickup_date__gt=booking.return_date,
                status__in=[
                    Booking.Status.PENDING_CONFIRMATION,
                    Booking.Status.PENDING,
                    Booking.Status.APPROVED,
                ],
            )
            .exclude(pk=booking.pk)
            .order_by("pickup_date")
        )

        regular_future_bookings = (
            Booking.objects.filter(
                car_instance=booking.car_instance,
                pickup_date__gt=booking.return_date,
                status__in=[
                    Booking.Status.PENDING,
                    Booking.Status.APPROVED,
                    Booking.Status.PAID,
                ],
            )
            .exclude(pk=booking.pk)
            .order_by("pickup_date")
        )

        earliest_blocking = None
        if blocking_bookings.exists():
            earliest_blocking = blocking_bookings.first().pickup_date

        if regular_future_bookings.exists():
            regular_first = regular_future_bookings.first().pickup_date
            if earliest_blocking is None or regular_first < earliest_blocking:
                earliest_blocking = regular_first

        if earliest_blocking:
            max_date = earliest_blocking - timedelta(days=buffer_days + 1)
            if max_date <= booking.return_date:
                return JsonResponse(
                    {
                        "can_extend": False,
                        "max_date": None,
                        "reason": "This vehicle is reserved for another customer immediately after your return.",
                        "next_booking_start": earliest_blocking.strftime("%Y-%m-%d"),
                        "buffer_days": buffer_days,
                        "blocked": True,
                    }
                )

            return JsonResponse(
                {
                    "can_extend": True,
                    "max_date": max_date.strftime("%Y-%m-%d"),
                    "reason": f"Limited availability. Vehicle reserved starting {earliest_blocking.strftime('%b %d')}.",
                    "next_booking_start": earliest_blocking.strftime("%Y-%m-%d"),
                    "buffer_days": buffer_days,
                    "limited": True,
                }
            )

        default_max_days = getattr(settings, "MAX_EXTENSION_DAYS", 30)
        max_date = booking.return_date + timedelta(days=default_max_days)
        return JsonResponse(
            {
                "can_extend": True,
                "max_date": max_date.strftime("%Y-%m-%d"),
                "reason": None,
                "next_booking_start": None,
                "buffer_days": buffer_days,
                "unlimited": True,
            }
        )
    except Exception:
        logger.exception("Error in get_extension_limit for booking %s", booking_id)
        return JsonResponse(
            {
                "can_extend": False,
                "max_date": None,
                "reason": "An error occurred while checking extension availability.",
                "next_booking_start": None,
                "buffer_days": 0,
            },
            status=500,
        )
