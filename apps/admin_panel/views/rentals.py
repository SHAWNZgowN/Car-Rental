"""
Admin Panel Rental Views

Handles start and complete rental operations.
"""

import json
import logging

from django.contrib.auth.decorators import login_required, user_passes_test
from django.db import transaction
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.views.decorators.http import require_POST

from apps.admin_panel.models import Notification
from apps.admin_panel.permissions import in_staff_group
from apps.bookings.models import Booking
from apps.bookings.services import AdvanceBookingService
from apps.rentals.models import CarInstance, Driver
from config.utils.messages import add_message

logger = logging.getLogger(__name__)


@require_POST
@login_required(login_url="staff_login")
@user_passes_test(in_staff_group, login_url="staff_login")
@transaction.atomic
def start_rental(request, pk):
    """
    Staff: Mark a booking as 'In Use' when customer picks up the car.
    Updates the CarInstance status to IN_USE.
    """
    booking = get_object_or_404(Booking.objects.select_for_update(), pk=pk)

    if booking.status != Booking.Status.PAID:
        return HttpResponse(
            "Cannot mark as picked up: Booking is not in 'Paid' state.", status=400
        )

    if not booking.car_instance_id:
        return HttpResponse(
            f"Cannot start rental: No car instance assigned to Booking #{booking.pk}.",
            status=400,
        )

    car_instance = CarInstance.objects.select_for_update().get(
        pk=booking.car_instance_id
    )
    if car_instance.status != CarInstance.Status.BOOKED:
        return HttpResponse(
            "Cannot start rental: Assigned vehicle is not in 'Booked' state.",
            status=400,
        )

    car_instance.status = CarInstance.Status.IN_USE
    car_instance.save(update_fields=["status", "updated_at"])

    booking.status = Booking.Status.PAID
    booking.save(update_fields=["status", "updated_at"])

    add_message(
        request,
        f"Booking #{booking.pk} marked as picked up. Car {car_instance.plate_number} is now in use.",
        level="success",
    )

    # Customer notification (skip for walk-ins)
    if booking.user:
        try:
            base = reverse("booking_list")
            link = f"{base}?tab=recent"

            Notification.objects.create(
                user=booking.user,
                audience=Notification.Audience.CUSTOMER,
                notification_type=Notification.NotificationType.PICKUP_TODAY,
                title=f"Booking #{booking.pk} picked up",
                message=f"Your booking #{booking.pk} is now in use. Drive safe!",
                link=link,
                related_booking_id=booking.pk,
                icon="fa-truck-moving",
                color="blue",
                priority=0,
            )
        except Exception as e:
            logger.warning(
                "Failed to create customer notification for booking %s: %s",
                getattr(booking, "id", None),
                e,
            )

    response = HttpResponse(status=204)
    response["HX-Trigger"] = json.dumps({"bookingListChanged": None})
    return response


@require_POST
@login_required(login_url="staff_login")
@user_passes_test(in_staff_group, login_url="staff_login")
@transaction.atomic
def complete_rental(request, pk):
    """
    Complete a rental when customer returns the car.
    Sets the CarInstance status to AVAILABLE or MAINTENANCE based on action.
    """
    action = request.POST.get("action")
    if action not in {"ok", "maintenance"}:
        return HttpResponse("Invalid action.", status=400)

    booking = get_object_or_404(Booking.objects.select_for_update(), pk=pk)

    if booking.status != Booking.Status.PAID:
        return HttpResponse(
            "Cannot complete rental: Booking is not in 'Paid' state.",
            status=400,
        )

    if not booking.car_instance_id:
        return HttpResponse(
            f"Cannot complete rental: No car instance assigned to Booking #{booking.pk}.",
            status=400,
        )

    car_instance = CarInstance.objects.select_for_update().get(
        pk=booking.car_instance_id
    )
    if car_instance.status != CarInstance.Status.IN_USE:
        return HttpResponse(
            "Cannot complete rental: Assigned vehicle is not currently in use.",
            status=400,
        )

    driver = (
        Driver.objects.select_for_update().get(pk=booking.driver_id)
        if booking.driver_id
        else None
    )

    booking.status = Booking.Status.COMPLETED
    booking.save(update_fields=["status", "updated_at"])

    # Wake up any advance bookings waiting on this rental
    woken_bookings = AdvanceBookingService.wake_up_advance_booking(booking)
    if woken_bookings:
        logger.info(
            f"Woke up {len(woken_bookings)} advance booking(s) after completing booking #{booking.pk}"
        )

    if action == "ok":
        car_instance.status = CarInstance.Status.AVAILABLE
        car_instance.save(update_fields=["status", "updated_at"])
        add_message(
            request,
            f"Booking #{booking.pk} completed. Car {car_instance.plate_number} is now available.",
            level="success",
        )

        # Customer notification (skip for walk-ins)
        if booking.user:
            try:
                base = reverse("booking_list")
                link = f"{base}?tab=history"

                Notification.objects.create(
                    user=booking.user,
                    audience=Notification.Audience.CUSTOMER,
                    notification_type=Notification.NotificationType.BOOKING_COMPLETED,
                    title=f"Booking #{booking.pk} completed",
                    message=f"Your booking #{booking.pk} has been completed. Thank you for using our service!",
                    link=link,
                    related_booking_id=booking.pk,
                    icon="fa-check-double",
                    color="green",
                    priority=0,
                )
            except Exception as e:
                logger.warning(
                    "Failed to create customer notification for booking %s: %s",
                    getattr(booking, "id", None),
                    e,
                )
    else:
        car_instance.status = CarInstance.Status.MAINTENANCE
        car_instance.save(update_fields=["status", "updated_at"])
        add_message(
            request,
            f"Booking #{booking.pk} completed. Car {car_instance.plate_number} sent for maintenance.",
            level="success",
        )

        if booking.user:
            try:
                base = reverse("booking_list")
                link = f"{base}?tab=history"

                Notification.objects.create(
                    user=booking.user,
                    audience=Notification.Audience.CUSTOMER,
                    notification_type=Notification.NotificationType.BOOKING_COMPLETED,
                    title=f"Booking #{booking.pk} completed",
                    message=f"Your booking #{booking.pk} has been completed. The vehicle has been sent for maintenance.",
                    link=link,
                    related_booking_id=booking.pk,
                    icon="fa-tools",
                    color="orange",
                    priority=0,
                )
            except Exception as e:
                logger.warning(
                    "Failed to create customer notification for booking %s: %s",
                    getattr(booking, "id", None),
                    e,
                )

    # Free assigned driver
    try:
        if driver:
            driver.status = Driver.Status.AVAILABLE
            driver.save(update_fields=["status"])
    except Exception as e:
        logger.warning(
            "Failed to update driver status for booking %s: %s",
            getattr(booking, "id", None),
            e,
        )

    response = HttpResponse(status=204)
    response["HX-Trigger"] = json.dumps({"bookingListChanged": None})
    return response


@require_POST
@login_required(login_url="staff_login")
@user_passes_test(in_staff_group, login_url="staff_login")
@transaction.atomic
def complete_booking_and_maintenance(request, pk):
    """Marks the booking as completed and the assigned CarInstance as under maintenance."""
    booking = get_object_or_404(Booking.objects.select_for_update(), pk=pk)

    if not booking.car_instance_id:
        return JsonResponse(
            {"error": f"No car instance assigned to Booking #{booking.pk}."}, status=400
        )

    if booking.status != Booking.Status.PAID:
        return JsonResponse(
            {"error": "Invalid booking status. Must be PAID."}, status=400
        )

    car_instance = CarInstance.objects.select_for_update().get(
        pk=booking.car_instance_id
    )
    if car_instance.status != CarInstance.Status.IN_USE:
        return JsonResponse(
            {"error": "Assigned vehicle is not currently in use."}, status=400
        )

    driver = (
        Driver.objects.select_for_update().get(pk=booking.driver_id)
        if booking.driver_id
        else None
    )

    booking.status = Booking.Status.COMPLETED
    booking.save(update_fields=["status", "updated_at"])

    # Wake up any advance bookings
    woken_bookings = AdvanceBookingService.wake_up_advance_booking(booking)
    if woken_bookings:
        logger.info(
            f"Woke up {len(woken_bookings)} advance booking(s) after completing booking #{booking.pk}"
        )

    car_instance.status = CarInstance.Status.MAINTENANCE
    car_instance.save(update_fields=["status", "updated_at"])

    add_message(
        request,
        f"Booking #{booking.pk} completed. Car {car_instance.plate_number} sent for maintenance.",
        level="success",
    )

    # Customer notification (skip for walk-ins)
    if booking.user:
        try:
            base = reverse("booking_list")
            link = f"{base}?tab=history"

            Notification.objects.create(
                user=booking.user,
                audience=Notification.Audience.CUSTOMER,
                notification_type=Notification.NotificationType.BOOKING_COMPLETED,
                title=f"Booking #{booking.pk} completed",
                message=f"Your booking #{booking.pk} has been completed and the vehicle is in maintenance.",
                link=link,
                related_booking_id=booking.pk,
                icon="fa-tools",
                color="orange",
                priority=0,
            )
        except Exception as e:
            logger.warning(
                "Failed to create customer notification for booking %s: %s",
                getattr(booking, "id", None),
                e,
            )

    # Free assigned driver
    try:
        if driver:
            driver.status = Driver.Status.AVAILABLE
            driver.save(update_fields=["status"])
    except Exception as e:
        logger.warning(
            "Failed to update driver status for booking %s: %s",
            getattr(booking, "id", None),
            e,
        )

    response = HttpResponse(status=204)
    response["HX-Trigger"] = json.dumps({"bookingListChanged": None})
    return response
