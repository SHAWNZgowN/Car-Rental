"""
Admin Panel Booking Action Views

Handles booking approval, decline, driver assignment, and counter payment.
"""

import json
import logging

from django.contrib.auth.decorators import login_required, user_passes_test
from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_POST

from apps.admin_panel.permissions import in_staff_group
from apps.admin_panel.services.booking_actions import (
    approve_booking_with_driver_workflow,
    approve_booking_workflow,
    assign_driver_workflow,
    confirm_counter_payment_workflow,
    decline_booking_workflow,
    get_available_drivers_for_booking,
)
from apps.bookings.models import Booking
from apps.rentals.models import Driver
from config.utils.messages import add_message

logger = logging.getLogger(__name__)


@require_POST
@login_required(login_url="staff_login")
@user_passes_test(in_staff_group, login_url="staff_login")
@transaction.atomic
def approve_booking(request, pk):
    """
    Approves a booking, assigns a CarInstance, and updates statuses.
    Uses the assign_car_instance_to_booking helper for atomic assignment.
    """
    booking = get_object_or_404(
        Booking.objects.select_related("car", "car_instance"), pk=pk
    )

    try:
        message = approve_booking_workflow(booking)
    except ValueError as exc:
        add_message(request, f"Cannot approve booking: {exc}", level="error")
        return HttpResponse(f"Assignment failed: {exc}", status=400)

    add_message(request, f"Booking #{booking.pk} approved. {message}", level="success")

    response = HttpResponse(status=204)
    response["HX-Trigger"] = json.dumps({"bookingListChanged": None})
    return response


@login_required(login_url="staff_login")
@user_passes_test(in_staff_group, login_url="staff_login")
def assign_driver_modal(request, pk):
    """Returns a modal with available drivers for assignment."""
    booking = get_object_or_404(Booking.objects.select_related("car", "driver"), pk=pk)

    available_drivers = get_available_drivers_for_booking(booking)

    is_approval_flow = booking.status == Booking.Status.PENDING

    context = {
        "booking": booking,
        "available_drivers": available_drivers,
        "is_approval_flow": is_approval_flow,
    }

    return render(request, "admin_panel/partials/_assign_driver_modal.html", context)


@require_POST
@login_required(login_url="staff_login")
@user_passes_test(in_staff_group, login_url="staff_login")
@transaction.atomic
def assign_driver(request, pk):
    """
    Assigns or changes the driver for an existing approved/paid booking.
    Does NOT approve the booking.
    """
    booking = get_object_or_404(
        Booking.objects.select_related("car", "driver", "car_instance"), pk=pk
    )

    driver_id = request.POST.get("driver_id")
    try:
        message = assign_driver_workflow(booking, driver_id)
    except Driver.DoesNotExist:
        add_message(request, "Please select a valid driver.", level="error")
        return HttpResponse("Driver selection required.", status=400)
    except ValueError as exc:
        if str(exc) == "Driver selection required.":
            add_message(request, "Please select a driver.", level="error")
        elif str(exc) == "Driver not available.":
            add_message(
                request,
                "Selected driver is not available for these dates.",
                level="error",
            )
        else:
            add_message(request, str(exc), level="error")
        return HttpResponse(str(exc), status=400)

    add_message(request, message, level="success")

    response = HttpResponse(status=204)
    response["HX-Trigger"] = json.dumps({"bookingListChanged": None})
    return response


@require_POST
@login_required(login_url="staff_login")
@user_passes_test(in_staff_group, login_url="staff_login")
@transaction.atomic
def approve_booking_with_driver(request, pk):
    """Approves a booking AND assigns a driver in one operation."""
    booking = get_object_or_404(
        Booking.objects.select_related("car", "car_instance"), pk=pk
    )

    driver_id = request.POST.get("driver_id")
    try:
        message = approve_booking_with_driver_workflow(booking, driver_id)
    except Driver.DoesNotExist:
        add_message(request, "Please select a valid driver.", level="error")
        return HttpResponse("Driver selection required.", status=400)
    except ValueError as exc:
        if str(exc) == "Driver selection required.":
            add_message(request, "Please select a driver.", level="error")
        else:
            add_message(request, str(exc), level="error")
        return HttpResponse(str(exc), status=400)

    add_message(request, message, level="success")

    response = HttpResponse(status=204)
    response["HX-Trigger"] = json.dumps({"bookingListChanged": None})
    return response


@require_POST
@login_required(login_url="staff_login")
@user_passes_test(in_staff_group, login_url="staff_login")
@transaction.atomic
def decline_booking(request, pk):
    """Declines the booking, frees assigned car instance, and saves decline metadata."""
    booking = get_object_or_404(Booking.objects.select_related("car"), pk=pk)

    reason_selections = request.POST.getlist("reason_selection[]")
    custom_reason = request.POST.get("custom_reason", "").strip()

    decline_reasons_list = []

    for reason in reason_selections:
        if reason:
            decline_reasons_list.append(reason)

    if custom_reason:
        decline_reasons_list.append(custom_reason)

    if not decline_reasons_list:
        add_message(request, "At least one decline reason is required.", level="error")
        return HttpResponse(status=400)

    decline_booking_workflow(booking, decline_reasons_list, request.user)

    add_message(
        request,
        f"Booking #{booking.pk} declined. Car instance freed if assigned.",
        level="error",
    )

    response = HttpResponse(status=204)
    response["HX-Trigger"] = json.dumps({"bookingListChanged": None})
    return response


@login_required(login_url="staff_login")
@user_passes_test(in_staff_group, login_url="staff_login")
def decline_reason_modal(request, pk):
    """HTMX partial view to render the decline reason selection modal."""
    booking = get_object_or_404(Booking.objects.select_related("user", "car"), pk=pk)

    decline_reasons = [
        "Incomplete/Invalid Documents",
        "Unverified Customer Information",
        "Customer Unresponsive",
        "Vehicle Unavailable",
        "Vehicle Condition Issues",
        "Payment Issues",
        "Schedule Conflict",
        "Service Area Restrictions",
        "Failed Background Verification",
        "Duplicate/Test Booking",
    ]

    context = {
        "booking": booking,
        "decline_reasons": decline_reasons,
    }

    return render(request, "admin_panel/partials/_decline_reason_modal.html", context)


@login_required(login_url="staff_login")
@user_passes_test(in_staff_group, login_url="staff_login")
@require_POST
def confirm_counter_payment(request, pk):
    """
    Confirm a counter payment for an approved booking.
    Generates receipt, assigns car instance, and updates status to PAID.
    """
    booking = get_object_or_404(Booking, pk=pk)

    try:
        payment = confirm_counter_payment_workflow(booking)
        response = HttpResponse(status=200)
        response["HX-Trigger"] = "bookingUpdated"
        add_message(
            request,
            f"Payment confirmed for booking #{pk}. Receipt: {payment.receipt_number}",
            level="success",
        )
        return response
    except ValueError as exc:
        logger.warning(
            "Invalid counter payment confirmation request for booking %s: %s", pk, exc
        )
        return HttpResponse(f'<div class="alert alert-error">{exc}</div>', status=400)
    except Exception as e:
        logger.error(
            f"Error confirming counter payment for booking {pk}: {e}", exc_info=True
        )
        return HttpResponse(
            f'<div class="alert alert-error">Error confirming payment: {str(e)}</div>',
            status=500,
        )
