"""Customer booking portal views."""

import logging

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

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


@login_required
def booking_list(request):
    """Display the logged-in user's bookings with tab filtering and pagination."""
    check_and_cancel_expired_bookings_throttled()
    tab = request.GET.get("tab", "recent")

    base_queryset = (
        Booking.objects.filter(user=request.user)
        .select_related("car")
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
