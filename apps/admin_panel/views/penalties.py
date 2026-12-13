"""
Admin Panel Penalty Views

Handles penalty modal, adding penalties, marking as paid, and delinquent handling.
"""

import json

from django.contrib.auth.decorators import login_required, user_passes_test
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_POST

from apps.admin_panel.permissions import in_staff_group
from apps.admin_panel.services.penalties import (
    PenaltyValidationError,
    apply_penalties_workflow,
    mark_delinquent_workflow,
    mark_penalty_paid_workflow,
    parse_penalty_entries,
)
from apps.bookings.models import Booking
from config.utils.messages import add_message

PREDEFINED_PENALTIES = {
    "Late Return Fee": "1000.00",
    "Minor Scratch": "2500.00",
    "Heavy Cleaning Required": "500.00",
    "Fuel Refill Charge": "1500.00",
}


@login_required(login_url="staff_login")
@user_passes_test(in_staff_group, login_url="staff_login")
def penalty_modal(request, booking_pk):
    """Render penalty modal with predefined penalty options."""
    booking = get_object_or_404(Booking, pk=booking_pk)
    return render(
        request,
        "admin_panel/partials/_penalty_modal.html",
        {"booking": booking, "predefined_penalties": PREDEFINED_PENALTIES},
    )


@require_POST
@login_required(login_url="staff_login")
@user_passes_test(in_staff_group, login_url="staff_login")
def add_penalty(request, booking_pk):
    """Add penalties to a booking."""
    try:
        parsed_penalties, total_penalty_amount = parse_penalty_entries(
            request.POST.getlist("penalty_name[]"),
            request.POST.getlist("penalty_amount[]"),
        )
    except PenaltyValidationError as exc:
        add_message(request, exc.flash_message, level="error")
        return HttpResponse(
            status=400, content=exc.http_content, content_type="text/plain"
        )

    try:
        booking = apply_penalties_workflow(
            booking_pk, parsed_penalties, total_penalty_amount
        )
    except ValueError as exc:
        return HttpResponse(str(exc), status=400, content_type="text/plain")

    if total_penalty_amount > 0:
        add_message(
            request,
            f"Penalties totaling {total_penalty_amount} added to Booking #{booking.pk}.",
            level="success",
        )
    else:
        add_message(request, "No penalties were added.", level="info")

    response = HttpResponse(status=204)
    response["HX-Trigger"] = json.dumps({"bookingListChanged": None})
    return response


@require_POST
@login_required(login_url="staff_login")
@user_passes_test(in_staff_group, login_url="staff_login")
def mark_penalty_paid(request, booking_pk):
    """Mark penalty as paid and complete the booking."""
    try:
        booking = mark_penalty_paid_workflow(booking_pk)
    except ValueError as exc:
        return HttpResponse(str(exc), status=400, content_type="text/plain")

    add_message(
        request, f"Booking #{booking.pk} penalty paid and completed.", level="success"
    )
    response = HttpResponse(status=204)
    response["HX-Trigger"] = json.dumps({"bookingListChanged": None})
    return response


@require_POST
@login_required(login_url="staff_login")
@user_passes_test(in_staff_group, login_url="staff_login")
def mark_delinquent(request, booking_pk):
    """Mark user as delinquent and deactivate their account."""
    try:
        booking, car_instance, message_prefix = mark_delinquent_workflow(booking_pk)
    except ValueError as exc:
        return HttpResponse(str(exc), status=400, content_type="text/plain")

    add_message(
        request,
        f"{message_prefix} "
        f"Booking #{booking.pk} closed. Car {car_instance.plate_number} is now available.",
        level="error",
    )
    response = HttpResponse(status=204)
    response["HX-Trigger"] = json.dumps({"notificationsUpdated": None})
    return response
