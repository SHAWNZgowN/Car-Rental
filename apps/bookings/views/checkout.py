"""Customer checkout, receipt, and return location views."""

import logging

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render

from config.utils.messages import add_message

from ..models import Booking, PickupLocation
from ..permissions import can_access_receipt, can_view_booking
from ..services.pricing import BookingPricingService
from ..services.receipts import build_booking_receipt_context

logger = logging.getLogger(__name__)


@login_required
def checkout(request, booking_id):
    """Render checkout and payment collection page for a booking."""
    booking = get_object_or_404(Booking, id=booking_id)
    if not can_view_booking(request.user, booking):
        add_message(
            request,
            "You do not have permission to access this checkout.",
            level="error",
        )
        return redirect("booking_list")

    context = {
        "booking": booking,
        "PAYMONGO_PUBLIC_KEY": settings.PAYMONGO_PUBLIC_KEY,
    }

    if booking.with_driver:
        context.update(BookingPricingService.get_driver_breakdown(booking))

    return render(request, "bookings/checkout.html", context)


@login_required
def view_booking_receipt(request, booking_id):
    """Display the receipt and payment breakdown for a paid booking."""
    booking = get_object_or_404(
        Booking.objects.select_related("payment", "car").prefetch_related("extensions"),
        id=booking_id,
    )

    can_view, error_msg = can_access_receipt(request.user, booking)
    if not can_view:
        logger.warning(
            "Attempt to view receipt for booking %s by user %s: %s",
            booking_id,
            request.user.id,
            error_msg,
        )
        add_message(request, error_msg, level="error")
        return redirect("booking_list")

    try:
        context = build_booking_receipt_context(booking)
        return render(request, "bookings/partials/payment_success.html", context)
    except Exception:
        logger.exception("Error viewing receipt for booking %s", booking_id)
        add_message(
            request,
            "An unexpected error occurred while trying to view the receipt.",
            level="error",
        )
        return redirect("booking_list")


@login_required
def locate_return(request, booking_id):
    """Redirect user to the Google Maps link for vehicle return office."""
    booking = get_object_or_404(Booking, id=booking_id)
    if not can_view_booking(request.user, booking):
        add_message(
            request,
            "You do not have permission to view this booking.",
            level="error",
        )
        return redirect("booking_list")

    office = PickupLocation.get_rental_office()
    if office and office.google_maps_link:
        return redirect(office.google_maps_link)
    add_message(
        request,
        "Rental office location is not configured. Please contact support.",
        level="error",
    )
    return redirect("booking_list")
