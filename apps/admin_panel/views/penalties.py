"""
Admin Panel Penalty Views

Handles penalty modal, adding penalties, marking as paid, and delinquent handling.
"""

import json
import logging
from decimal import Decimal, InvalidOperation

from django.contrib.auth.decorators import login_required, user_passes_test
from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from apps.admin_panel.models import Notification
from apps.admin_panel.permissions import in_staff_group
from apps.bookings.models import Booking, Penalty
from apps.bookings.services import AdvanceBookingService
from apps.rentals.models import CarInstance, Driver
from config.utils.messages import add_message

logger = logging.getLogger(__name__)


@login_required(login_url="staff_login")
@user_passes_test(in_staff_group, login_url="staff_login")
def penalty_modal(request, booking_pk):
    """Render penalty modal with predefined penalty options."""
    booking = get_object_or_404(Booking, pk=booking_pk)

    predefined_penalties = {
        "Late Return Fee": "1000.00",
        "Minor Scratch": "2500.00",
        "Heavy Cleaning Required": "500.00",
        "Fuel Refill Charge": "1500.00",
    }

    context = {
        "booking": booking,
        "predefined_penalties": predefined_penalties,
    }
    return render(request, "admin_panel/partials/_penalty_modal.html", context)


@require_POST
@login_required(login_url="staff_login")
@user_passes_test(in_staff_group, login_url="staff_login")
@transaction.atomic
def add_penalty(request, booking_pk):
    """Add penalties to a booking."""
    penalty_names = request.POST.getlist("penalty_name[]")
    penalty_amounts = request.POST.getlist("penalty_amount[]")

    parsed_penalties = []
    total_penalty_amount = Decimal("0.00")
    for name, amount_str in zip(penalty_names, penalty_amounts, strict=False):
        name = (name or "").strip()
        amount_str = (amount_str or "").strip()
        if not name and not amount_str:
            continue
        if not name or not amount_str:
            add_message(
                request,
                "Each penalty requires both a name and an amount.",
                level="error",
            )
            return HttpResponse(status=400, content="Invalid penalty entry.")
        try:
            amount = Decimal(amount_str)
        except (InvalidOperation, ValueError, TypeError):
            add_message(
                request,
                f"Invalid amount provided for penalty: {name}",
                level="error",
            )
            return HttpResponse(status=400, content=f"Invalid amount for {name}")
        if not amount.is_finite() or amount <= 0:
            add_message(
                request,
                f"Invalid amount provided for penalty: {name}",
                level="error",
            )
            return HttpResponse(status=400, content=f"Invalid amount for {name}")
        amount = amount.quantize(Decimal("0.01"))
        parsed_penalties.append((name, amount))
        total_penalty_amount += amount

    booking = get_object_or_404(Booking.objects.select_for_update(), pk=booking_pk)
    if booking.status not in {Booking.Status.PAID, Booking.Status.PENALTY}:
        return HttpResponse(
            "Cannot record penalty for booking in its current state.", status=400
        )

    car_instance = (
        CarInstance.objects.select_for_update().get(pk=booking.car_instance_id)
        if booking.car_instance_id
        else None
    )
    driver = (
        Driver.objects.select_for_update().get(pk=booking.driver_id)
        if booking.driver_id
        else None
    )

    # Clear existing penalties only after all inputs and state are validated
    booking.penalties.all().delete()
    for name, amount in parsed_penalties:
        Penalty.objects.create(booking=booking, name=name, amount=amount)

    if total_penalty_amount > 0:
        booking.penalty_amount = total_penalty_amount
        booking.penalty_status = "unpaid"
        booking.status = Booking.Status.PENALTY
        booking.save(
            update_fields=["penalty_amount", "penalty_status", "status", "updated_at"]
        )

        # Set CarInstance to MAINTENANCE
        if car_instance:
            car_instance.status = CarInstance.Status.MAINTENANCE
            car_instance.save(update_fields=["status", "updated_at"])
            logger.info(
                f"Set CarInstance {car_instance.plate_number} to MAINTENANCE due to penalty on booking #{booking.pk}"
            )

        # Wake up advance bookings
        woken_bookings = AdvanceBookingService.wake_up_advance_booking(booking)
        if woken_bookings:
            logger.info(
                f"Woke up {len(woken_bookings)} advance booking(s) after adding penalty to booking #{booking.pk}"
            )

        # Free driver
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

        add_message(
            request,
            f"Penalties totaling {total_penalty_amount} added to Booking #{booking.pk}.",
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
                    notification_type=Notification.NotificationType.PENALTY_ADDED,
                    title=f"Penalty added to Booking #{booking.pk}",
                    message=f"A penalty of {total_penalty_amount} has been added to your booking #{booking.pk}.",
                    link=link,
                    related_booking_id=booking.pk,
                    icon="fa-exclamation-triangle",
                    color="red",
                    priority=1,
                )
            except Exception as e:
                logger.warning(
                    "Failed to create customer notification for booking %s: %s",
                    getattr(booking, "id", None),
                    e,
                )
    else:
        booking.penalty_amount = Decimal("0.00")
        booking.penalty_status = "none"
        booking.save(update_fields=["penalty_amount", "penalty_status", "updated_at"])
        add_message(request, "No penalties were added.", level="info")

    response = HttpResponse(status=204)
    response["HX-Trigger"] = json.dumps({"bookingListChanged": None})
    return response


@require_POST
@login_required(login_url="staff_login")
@user_passes_test(in_staff_group, login_url="staff_login")
@transaction.atomic
def mark_penalty_paid(request, booking_pk):
    """Mark penalty as paid and complete the booking."""
    booking = get_object_or_404(Booking.objects.select_for_update(), pk=booking_pk)

    if booking.status != Booking.Status.PENALTY:
        return HttpResponse("Booking does not have an outstanding penalty.", status=400)

    if not booking.car_instance_id:
        return HttpResponse(
            f"Cannot complete penalty: No car instance assigned to Booking #{booking.pk}.",
            status=400,
        )

    booking.status = Booking.Status.COMPLETED
    booking.penalty_status = "paid"
    booking.save(update_fields=["status", "penalty_status", "updated_at"])

    add_message(
        request, f"Booking #{booking.pk} penalty paid and completed.", level="success"
    )

    # Customer notification (skip for walk-ins)
    if booking.user:
        try:
            base = reverse("booking_list")
            link = f"{base}?tab=recent"

            Notification.objects.create(
                user=booking.user,
                audience=Notification.Audience.CUSTOMER,
                notification_type=Notification.NotificationType.BOOKING_PAID,
                title=f"Penalty paid for Booking #{booking.pk}",
                message=f"Your penalty for booking #{booking.pk} has been marked as paid and the booking completed.",
                link=link,
                related_booking_id=booking.pk,
                icon="fa-dollar-sign",
                color="green",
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
def mark_delinquent(request, booking_pk):
    """Mark user as delinquent and deactivate their account."""
    booking = get_object_or_404(Booking.objects.select_for_update(), pk=booking_pk)

    if booking.status != Booking.Status.PENALTY:
        return HttpResponse("Booking does not have an outstanding penalty.", status=400)

    if not booking.car_instance_id:
        return HttpResponse(
            f"Cannot mark delinquent: No car instance assigned to Booking #{booking.pk}.",
            status=400,
        )

    car_instance = CarInstance.objects.select_for_update().get(
        pk=booking.car_instance_id
    )

    # Deactivate user account (skip for walk-ins)
    if booking.user:
        user = booking.user
        user.is_active = False
        user.save(update_fields=["is_active"])
        message_prefix = (
            f"User {user.username} has been marked as delinquent and their account deactivated."
        )
    else:
        message_prefix = (
            f"Walk-in customer {booking.customer_display_name} has been marked as delinquent."
        )

    booking.status = Booking.Status.COMPLETED
    booking.penalty_status = "paid"
    booking.save(update_fields=["status", "penalty_status", "updated_at"])

    # Set car instance to available
    car_instance.status = CarInstance.Status.AVAILABLE
    car_instance.save(update_fields=["status", "updated_at"])

    add_message(
        request,
        f"{message_prefix} "
        f"Booking #{booking.pk} closed. Car {car_instance.plate_number} is now available.",
        level="error",
    )

    # Customer notification (skip for walk-ins)
    if booking.user:
        try:
            base = reverse("booking_list")
            link = f"{base}?tab=recent"

            Notification.objects.create(
                user=booking.user,
                audience=Notification.Audience.CUSTOMER,
                notification_type=Notification.NotificationType.PAYMENT_FAILED,
                title=f"Account action on Booking #{booking.pk}",
                message="Your account has been marked delinquent and deactivated. Contact support if this is an error.",
                link=link,
                related_booking_id=booking.pk,
                icon="fa-user-slash",
                color="red",
                priority=2,
            )
        except Exception as e:
            logger.warning(
                "Failed to create customer notification for booking %s: %s",
                getattr(booking, "id", None),
                e,
            )

    response = HttpResponse(status=204)
    response["HX-Trigger"] = json.dumps({"notificationsUpdated": None})
    return response
