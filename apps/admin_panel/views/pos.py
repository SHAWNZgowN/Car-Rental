"""
POS (Point of Sale) Views for Walk-In Bookings

Handles the cashier interface for processing walk-in customers
who don't have accounts on the platform.
"""

import json
import logging
from datetime import datetime

from django.contrib.auth.decorators import login_required, user_passes_test
from django.db import transaction
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET, require_POST

from apps.admin_panel.permissions import in_staff_group
from apps.admin_panel.services.pos import (
    build_pos_page_context,
    build_pos_pricing_context,
    create_pos_booking_from_payload,
    get_available_cars_for_range,
    get_available_drivers_for_range,
)
from apps.rentals.models import Car, Driver
from config.utils.messages import add_message

logger = logging.getLogger(__name__)


@login_required(login_url="staff_login")
@user_passes_test(in_staff_group, login_url="staff_login")
def adminPOS(request):
    """
    Render the main POS (Point of Sale) interface for staff.
    Provides real driver list for the "With Driver" selection.
    """
    return render(request, "admin_panel/adminPOS.html", build_pos_page_context())


@login_required(login_url="staff_login")
@user_passes_test(in_staff_group, login_url="staff_login")
@require_GET
def pos_available_cars(request):
    """
    HTMX partial: Return grid of available cars for the selected date range.
    Filters cars that have at least one available instance.
    """
    start_date_str = request.GET.get("start_date")
    end_date_str = request.GET.get("end_date")

    if not start_date_str or not end_date_str:
        return render(request, "admin_panel/partials/_pos_car_grid.html", {"cars": []})

    try:
        start_date = datetime.strptime(start_date_str, "%Y-%m-%d").date()
        end_date = datetime.strptime(end_date_str, "%Y-%m-%d").date()
    except ValueError:
        return render(request, "admin_panel/partials/_pos_car_grid.html", {"cars": []})

    available_cars = get_available_cars_for_range(start_date, end_date)
    return render(
        request, "admin_panel/partials/_pos_car_grid.html", {"cars": available_cars}
    )


@login_required(login_url="staff_login")
@user_passes_test(in_staff_group, login_url="staff_login")
@require_GET
def pos_calculate_price(request):
    """
    HTMX partial: Calculate price based on selected car and dates.
    Returns updated pricing breakdown HTML.
    """
    car_id = request.GET.get("car_id")
    start_date_str = request.GET.get("start_date")
    end_date_str = request.GET.get("end_date")
    with_driver = request.GET.get("with_driver") == "true"

    if not all([car_id, start_date_str, end_date_str]):
        return HttpResponse(
            '<span class="text-gray-400">Select car and dates...</span>'
        )

    try:
        car = Car.objects.get(pk=car_id)
        start_date = datetime.strptime(start_date_str, "%Y-%m-%d").date()
        end_date = datetime.strptime(end_date_str, "%Y-%m-%d").date()
    except (Car.DoesNotExist, ValueError):
        return HttpResponse('<span class="text-red-400">Invalid selection</span>')

    return render(
        request,
        "admin_panel/partials/_pos_pricing_breakdown.html",
        build_pos_pricing_context(car, start_date, end_date, with_driver),
    )


@login_required(login_url="staff_login")
@user_passes_test(in_staff_group, login_url="staff_login")
@require_POST
@transaction.atomic
def pos_create_booking(request):
    """
    Create a walk-in booking from POS interface.
    Handles: validation, booking creation, car assignment, receipt generation.
    Supports both JSON and Form Data.
    """

    try:
        data = {}
        if request.content_type == "application/json":
            try:
                data = json.loads(request.body)
            except json.JSONDecodeError:
                return JsonResponse(
                    {"success": False, "errors": ["Invalid JSON data"]}, status=400
                )
        else:
            data = request.POST

        booking, payment = create_pos_booking_from_payload(data, request.user)
        logger.info(f"POS booking created: #{booking.id} by {request.user.username}")

        add_message(
            request,
            f"Booking #{booking.id} created successfully. Receipt: {payment.receipt_number}",
            level="success",
        )

        return JsonResponse(
            {
                "success": True,
                "booking_id": booking.id,
                "receipt_number": str(payment.receipt_number),
                "message": f"Booking #{booking.id} created successfully!",
            }
        )

    except ValueError as e:
        logger.error(f"POS booking validation error: {e}")
        return JsonResponse(
            {"success": False, "errors": str(e).splitlines()}, status=400
        )
    except Exception as e:
        logger.error(f"POS booking creation failed: {e}", exc_info=True)
        return JsonResponse(
            {
                "success": False,
                "errors": ["An unexpected error occurred. Please try again."],
            },
            status=500,
        )


@login_required(login_url="staff_login")
@user_passes_test(in_staff_group, login_url="staff_login")
@require_GET
def pos_get_drivers(request):
    """
    HTMX partial: Return available drivers for the selected date range.
    Used to refresh driver dropdown when dates change.
    """
    start_date_str = request.GET.get("start_date")
    end_date_str = request.GET.get("end_date")

    if not start_date_str or not end_date_str:
        drivers = Driver.objects.filter(status=Driver.Status.AVAILABLE)
    else:
        try:
            start_date = datetime.strptime(start_date_str, "%Y-%m-%d").date()
            end_date = datetime.strptime(end_date_str, "%Y-%m-%d").date()
            drivers = get_available_drivers_for_range(start_date, end_date)
        except ValueError:
            drivers = get_available_drivers_for_range()

    return render(
        request, "admin_panel/partials/_pos_driver_options.html", {"drivers": drivers}
    )
