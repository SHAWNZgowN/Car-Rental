"""Customer booking portal views."""

import logging
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from config.utils.availability import turnaround_buffer_days
from config.utils.messages import add_message

from ..filters import apply_booking_filters
from ..models import Booking, BookingExtension
from ..permissions import can_cancel_booking
from ..services.cancellations import (
    cancel_customer_booking,
    check_and_cancel_expired_bookings_throttled,
)
from .checkout import checkout, locate_return, view_booking_receipt
from .customer_modals import (
    user_booking_detail_modal,
    user_declined_booking_modal,
)

logger = logging.getLogger(__name__)

__all__ = [
    "booking_list",
    "cancel_booking",
    "checkout",
    "locate_return",
    "user_booking_detail_modal",
    "user_declined_booking_modal",
    "view_booking_receipt",
]


def _ext_info(
    *,
    can_extend=False,
    is_blocked=False,
    is_limited=False,
    max_date=None,
    reason=None,
    next_booking_start=None,
):
    return {
        "can_extend": can_extend,
        "is_blocked": is_blocked,
        "is_limited": is_limited,
        "max_date": max_date,
        "max_date_formatted": max_date.strftime("%b %d, %Y") if max_date else None,
        "reason": reason,
        "next_booking_start": next_booking_start,
    }


def _attach_extension_info(bookings, user):
    """Batch-compute extension_info once per PAID booking on the current page."""
    paid_in_use = []
    for booking in bookings:
        if booking.status != Booking.Status.PAID:
            continue
        if not booking.car_instance:
            booking.extension_info = _ext_info(
                reason="No vehicle assigned to this booking."
            )
        elif booking.car_instance.status != "in_use":
            booking.extension_info = _ext_info(
                reason="Vehicle is not currently in use."
            )
        else:
            paid_in_use.append(booking)

    if not paid_in_use:
        return

    min_return = min(b.return_date for b in paid_in_use)
    user_future_pickups = list(
        Booking.objects.filter(
            user=user,
            pickup_date__gt=min_return,
            status__in=[
                Booking.Status.PENDING_CONFIRMATION,
                Booking.Status.PENDING,
                Booking.Status.APPROVED,
                Booking.Status.PAID,
            ],
        ).values_list("pickup_date", flat=True)
    )

    instance_ids = {b.car_instance_id for b in paid_in_use}
    future_conflicts = list(
        Booking.objects.filter(
            Q(
                blocks_car_instance_id__in=instance_ids,
                status__in=[
                    Booking.Status.PENDING_CONFIRMATION,
                    Booking.Status.PENDING,
                    Booking.Status.APPROVED,
                ],
            )
            | Q(
                car_instance_id__in=instance_ids,
                status__in=[
                    Booking.Status.PENDING,
                    Booking.Status.APPROVED,
                    Booking.Status.PAID,
                ],
            ),
            pickup_date__gt=min_return,
        )
        .order_by("pickup_date")
        .values_list("pk", "blocks_car_instance_id", "car_instance_id", "pickup_date")
    )

    buffer_days = turnaround_buffer_days()
    default_max_days = getattr(settings, "MAX_EXTENSION_DAYS", 30)

    for booking in paid_in_use:
        if any(p > booking.return_date for p in user_future_pickups):
            booking.extension_info = _ext_info(
                reason="You have another booking scheduled after this one."
            )
            continue

        earliest_blocking = next(
            (
                p_date
                for pk, blk_id, inst_id, p_date in future_conflicts
                if pk != booking.pk
                and p_date > booking.return_date
                and (blk_id == booking.car_instance_id or inst_id == booking.car_instance_id)
            ),
            None,
        )

        if earliest_blocking:
            max_date = earliest_blocking - timedelta(days=buffer_days + 1)
            if max_date <= booking.return_date:
                booking.extension_info = _ext_info(
                    is_blocked=True,
                    reason="This vehicle is reserved for another customer immediately after your return.",
                    next_booking_start=earliest_blocking,
                )
            else:
                booking.extension_info = _ext_info(
                    can_extend=True,
                    is_limited=True,
                    max_date=max_date,
                    reason=f"Vehicle reserved starting {earliest_blocking.strftime('%b %d')}.",
                    next_booking_start=earliest_blocking,
                )
        else:
            booking.extension_info = _ext_info(
                can_extend=True,
                max_date=booking.return_date + timedelta(days=default_max_days),
            )


@login_required
def booking_list(request):
    """Display the logged-in user's bookings with tab filtering and pagination."""
    check_and_cancel_expired_bookings_throttled()
    tab = request.GET.get("tab", "recent")

    base_queryset = (
        Booking.objects.filter(user=request.user)
        .select_related("car", "car_instance", "driver", "pickup_location", "payment")
        .annotate(
            extension_count=Count(
                "extensions",
                filter=Q(extensions__status=BookingExtension.Status.PAID),
            )
        )
    )

    queryset = apply_booking_filters(
        base_queryset,
        tab=tab,
        status=request.GET.get("status"),
        search_query=request.GET.get("search"),
        pickup_date_from=request.GET.get("pickup_date_from"),
        pickup_date_to=request.GET.get("pickup_date_to"),
        return_date_from=request.GET.get("return_date_from"),
        return_date_to=request.GET.get("return_date_to"),
    )

    paginator = Paginator(queryset, 5)
    page_obj = paginator.get_page(request.GET.get("page"))
    _attach_extension_info(page_obj.object_list, request.user)
    template_name = (
        "bookings/partials/_booking_list_content.html"
        if request.htmx
        else "bookings/booking-list.html"
    )

    return render(
        request,
        template_name,
        {
            "bookings": page_obj,
            "current_tab": tab,
            "BOOKING_EXPIRY_SECONDS": settings.BOOKING_EXPIRY_SECONDS,
        },
    )


def _redirect_booking_list(request):
    if getattr(request, "htmx", False) or request.headers.get("HX-Request") == "true":
        response = HttpResponse(status=200)
        response["HX-Redirect"] = reverse("booking_list")
        return response
    return redirect("booking_list")


@login_required
@require_POST
def cancel_booking(request, booking_id):
    """Cancel an eligible booking and release associated inventory resources."""
    booking = get_object_or_404(Booking, id=booking_id, user=request.user)
    can_cancel, err_msg = can_cancel_booking(request.user, booking)
    if not can_cancel:
        add_message(request, err_msg, level="error")
        return _redirect_booking_list(request)

    try:
        success, message = cancel_customer_booking(booking, user=request.user)
        level = "success" if success else "error"
        add_message(request, message, level=level)
    except Exception:
        logger.exception("Error cancelling booking %s", booking_id)
        add_message(
            request,
            "An unexpected error occurred while trying to cancel the booking. Please try again.",
            level="error",
        )

    return _redirect_booking_list(request)
