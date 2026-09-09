"""
Admin Panel Extension Views

Handles booking extension viewing and receipt display for staff.
"""

from django.contrib.auth.decorators import login_required, user_passes_test
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, render

from apps.admin_panel.permissions import in_staff_group
from apps.admin_panel.services.receipts import (
    build_booking_receipt_context,
    build_extension_details_context,
)
from apps.bookings.models import Booking
from config.utils.messages import add_message


@login_required(login_url="staff_login")
@user_passes_test(in_staff_group, login_url="staff_login")
def view_booking_extensions(request, booking_id):
    """HTMX partial to show extension history modal for staff."""
    booking = get_object_or_404(
        Booking.objects.prefetch_related("extensions"), pk=booking_id
    )

    context = build_extension_details_context(booking)
    return render(
        request, "admin_panel/partials/_booking_extension_details_modal.html", context
    )


@login_required(login_url="staff_login")
@user_passes_test(in_staff_group, login_url="staff_login")
def admin_view_receipt(request, booking_id):
    """HTMX partial to show receipt modal for staff."""
    booking = get_object_or_404(
        Booking.objects.select_related(
            "payment", "car", "user", "user__profile"
        ).prefetch_related("extensions", "penalties"),
        pk=booking_id,
    )

    if not hasattr(booking, "payment") or not booking.payment:
        add_message(
            request,
            "Receipt details are not available for this booking.",
            level="error",
        )
        return HttpResponse("No payment found for this booking.", status=404)

    context = build_booking_receipt_context(booking)
    return render(request, "admin_panel/partials/_booking_receipt_modal.html", context)
