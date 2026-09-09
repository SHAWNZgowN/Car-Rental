"""Customer booking modal partial views."""

import logging

from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, render

from ..models import Booking
from ..permissions import check_rebook_eligibility

logger = logging.getLogger(__name__)


@login_required
def user_booking_detail_modal(request, booking_id):
    """Render details modal for a customer booking."""
    booking = get_object_or_404(
        Booking.objects.select_related(
            "user",
            "car",
            "user__profile",
            "pickup_location",
            "payment",
        ),
        id=booking_id,
        user=request.user,
    )
    return render(
        request,
        "admin_panel/partials/_booking_detail_modal.html",
        {"booking": booking},
    )


@login_required
def user_declined_booking_modal(request, pk):
    """Render explanation and re-booking availability for a declined booking."""
    booking = get_object_or_404(
        Booking.objects.select_related("user", "car", "declined_by"),
        id=pk,
        user=request.user,
        status=Booking.Status.DECLINED,
    )

    eligibility = check_rebook_eligibility(request.user, booking)

    return render(
        request,
        "bookings/partials/_user_declined_booking_modal.html",
        {
            "booking": booking,
            "car_available": eligibility["car_available"],
            "has_active_booking": eligibility["has_active_booking"],
            "button_disabled": eligibility["button_disabled"],
            "disable_reason": eligibility["disable_reason"],
            "decline_reasons": eligibility["decline_reasons"],
        },
    )
