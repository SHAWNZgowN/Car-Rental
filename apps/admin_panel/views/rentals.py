"""
Admin Panel Rental Views

Handles start and complete rental operations.
"""

import json

from django.contrib.auth.decorators import login_required, user_passes_test
from django.http import HttpResponse, JsonResponse
from django.views.decorators.http import require_POST

from apps.admin_panel.permissions import in_staff_group
from apps.admin_panel.services.rentals import (
    complete_rental_workflow,
    start_rental_workflow,
)
from config.utils.messages import add_message


@require_POST
@login_required(login_url="staff_login")
@user_passes_test(in_staff_group, login_url="staff_login")
def start_rental(request, pk):
    """Mark a booking as 'In Use' when customer picks up the car."""
    try:
        booking, car_instance = start_rental_workflow(pk)
    except ValueError as exc:
        return HttpResponse(str(exc), status=400, content_type="text/plain")

    add_message(
        request,
        f"Booking #{booking.pk} marked as picked up. Car {car_instance.plate_number} is now in use.",
        level="success",
    )
    response = HttpResponse(status=204)
    response["HX-Trigger"] = json.dumps({"bookingListChanged": None})
    return response


@require_POST
@login_required(login_url="staff_login")
@user_passes_test(in_staff_group, login_url="staff_login")
def complete_rental(request, pk):
    """Complete a rental and set vehicle to AVAILABLE or MAINTENANCE."""
    action = request.POST.get("action")
    if action not in {"ok", "maintenance"}:
        return HttpResponse("Invalid action.", status=400, content_type="text/plain")

    try:
        booking, car_instance = complete_rental_workflow(pk, action=action)
    except ValueError as exc:
        return HttpResponse(str(exc), status=400, content_type="text/plain")

    if action == "ok":
        add_message(
            request,
            f"Booking #{booking.pk} completed. Car {car_instance.plate_number} is now available.",
            level="success",
        )
    else:
        add_message(
            request,
            f"Booking #{booking.pk} completed. Car {car_instance.plate_number} sent for maintenance.",
            level="success",
        )

    response = HttpResponse(status=204)
    response["HX-Trigger"] = json.dumps({"bookingListChanged": None})
    return response


@require_POST
@login_required(login_url="staff_login")
@user_passes_test(in_staff_group, login_url="staff_login")
def complete_booking_and_maintenance(request, pk):
    """Mark the booking completed and the assigned CarInstance under maintenance."""
    try:
        booking, car_instance = complete_rental_workflow(
            pk,
            action="maintenance",
            check_car_first=True,
            maintenance_message=(
                f"Your booking #{pk} has been completed and the vehicle is in maintenance."
            ),
        )
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=400)

    add_message(
        request,
        f"Booking #{booking.pk} completed. Car {car_instance.plate_number} sent for maintenance.",
        level="success",
    )
    response = HttpResponse(status=204)
    response["HX-Trigger"] = json.dumps({"bookingListChanged": None})
    return response
