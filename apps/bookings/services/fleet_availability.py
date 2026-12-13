"""Fleet availability and occupied dates computations for car bookings."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from django.conf import settings
from django.db.models import Q
from django.utils import timezone

from apps.bookings.models import Booking
from apps.rentals.models import CarInstance
from config.utils.permissions import is_staff_member


def build_occupied_dates_payload(request, car) -> dict[str, Any]:
    """Calculate blocked ranges and occupied dates for datepicker rendering."""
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
        Q(return_date__gte=today - timedelta(days=buffer_days))
        | Q(status=Booking.Status.PENALTY),
        car=car,
        status__in=[
            Booking.Status.PENDING,
            Booking.Status.APPROVED,
            Booking.Status.PAID,
            Booking.Status.PENDING_CONFIRMATION,
            Booking.Status.PENALTY,
        ],
    ).order_by("pickup_date")

    daily_usage: dict[str, int] = {}
    blocked_ranges: list[dict[str, Any]] = []
    viewer_is_staff = is_staff_member(request.user)

    for booking in active_bookings:
        start_date = max(booking.pickup_date, today)
        is_own_booking = (
            request.user.is_authenticated and booking.user_id == request.user.id
        )
        # An overdue penalty rental is still out: block from today onward
        effective_return = (
            max(booking.return_date, today)
            if booking.status == Booking.Status.PENALTY
            else booking.return_date
        )
        end_date_with_buffer = (
            effective_return
            if is_own_booking
            else effective_return + timedelta(days=buffer_days)
        )

        entry: dict[str, Any] = {
            "from": booking.pickup_date.strftime("%Y-%m-%d"),
            "to": end_date_with_buffer.strftime("%Y-%m-%d"),
            "type": "own_booking" if is_own_booking else "booking_with_buffer",
        }
        if request.user.is_authenticated and (is_own_booking or viewer_is_staff):
            entry["booking_id"] = booking.id
            entry["status"] = booking.status
        blocked_ranges.append(entry)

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

    global_pickup_dates = (
        Booking.objects.filter(
            status__in=[
                Booking.Status.PENDING,
                Booking.Status.APPROVED,
                Booking.Status.PAID,
                Booking.Status.PENDING_CONFIRMATION,
                Booking.Status.PENALTY,
            ],
            pickup_date__gte=today,
        )
        .exclude(car_instance__status=CarInstance.Status.IN_USE)
        .values_list("pickup_date", flat=True)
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
