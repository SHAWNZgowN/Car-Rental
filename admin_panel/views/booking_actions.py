"""
Admin Panel Booking Action Views

Handles booking approval, decline, driver assignment, and counter payment.
"""
import json
import logging

from django.shortcuts import render, get_object_or_404
from django.http import HttpResponse
from django.db import transaction
from django.contrib.auth.decorators import login_required, user_passes_test
from django.contrib.auth.models import User
from django.views.decorators.http import require_POST
from django.urls import reverse
from django.utils import timezone

from bookings.models import Booking
from bookings.helpers import assign_car_instance_to_booking, generate_receipt_for_booking
from rentals.models import CarInstance, Driver
from admin_panel.models import Notification
from admin_panel.utils import in_staff_group
from config.utils.messages import add_message

logger = logging.getLogger(__name__)


@require_POST
@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
@transaction.atomic
def approve_booking(request, pk):
    """
    Approves a booking, assigns a CarInstance, and updates statuses.
    Uses the assign_car_instance_to_booking helper for atomic assignment.
    """
    booking = get_object_or_404(Booking.objects.select_related('car', 'car_instance'), pk=pk)

    if booking.status != Booking.Status.PENDING:
        return HttpResponse("Cannot approve: Booking is not in 'Pending' state.", status=400)

    # If an instance was already reserved at submit time, skip re-assignment
    if booking.car_instance:
        booking.status = Booking.Status.APPROVED
        booking.save(update_fields=['status', 'updated_at'])
        success = True
        message = f"Booking already has assigned instance {booking.car_instance.plate_number}."
    else:
        success, message = assign_car_instance_to_booking(booking)
        
        if not success:
            add_message(request, f"Cannot approve booking: {message}", level='error')
            return HttpResponse(f"Assignment failed: {message}", status=400)
        
        booking.status = Booking.Status.APPROVED
        booking.save(update_fields=['status'])
    
    add_message(request, f"Booking #{booking.pk} approved. {message}", level='success')
    
    # Customer notification (skip for walk-ins)
    if booking.user:
        try:
            base = reverse('booking_list')
            link = f"{base}?tab=recent"

            Notification.objects.create(
                user=booking.user,
                audience=Notification.Audience.CUSTOMER,
                notification_type=Notification.NotificationType.BOOKING_APPROVED,
                title=f"Booking #{booking.pk} approved",
                message=f"Your booking #{booking.pk} has been approved. {message}",
                link=link,
                related_booking_id=booking.pk,
                icon='fa-check-circle',
                color='green',
                priority=1,
            )
        except Exception:
            pass

    response = HttpResponse(status=204)
    response['HX-Trigger'] = json.dumps({'bookingListChanged': None})
    return response


@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
def assign_driver_modal(request, pk):
    """Returns a modal with available drivers for assignment."""
    booking = get_object_or_404(
        Booking.objects.select_related('car', 'driver'),
        pk=pk
    )
    
    available_drivers = Driver.get_available_drivers(
        booking.pickup_date,
        booking.return_date,
        exclude_booking_pk=booking.pk
    )
    
    is_approval_flow = booking.status == Booking.Status.PENDING
    
    context = {
        'booking': booking,
        'available_drivers': available_drivers,
        'is_approval_flow': is_approval_flow,
    }
    
    return render(request, 'admin_panel/partials/_assign_driver_modal.html', context)


@require_POST
@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
@transaction.atomic
def assign_driver(request, pk):
    """
    Assigns or changes the driver for an existing approved/paid booking.
    Does NOT approve the booking.
    """
    booking = get_object_or_404(
        Booking.objects.select_related('car', 'driver', 'car_instance'),
        pk=pk
    )
    
    if booking.status not in [Booking.Status.APPROVED, Booking.Status.PAID]:
        add_message(request, "Cannot change driver: Booking is not in 'Approved' or 'Paid' state.", level='error')
        return HttpResponse("Invalid booking status.", status=400)
    
    if booking.car_instance and booking.car_instance.status == 'in_use':
        add_message(request, "Cannot change driver: Vehicle is currently in use.", level='error')
        return HttpResponse("Cannot change driver while vehicle is in use.", status=400)
    
    driver_id = request.POST.get('driver_id')
    if not driver_id:
        add_message(request, "Please select a driver.", level='error')
        return HttpResponse("Driver selection required.", status=400)
    
    driver = get_object_or_404(Driver, pk=driver_id)
    
    if not driver.is_available_for_dates(booking.pickup_date, booking.return_date, exclude_booking_pk=booking.pk):
        add_message(request, f"Driver {driver.full_name} is not available for these dates.", level='error')
        return HttpResponse("Driver not available.", status=400)
    
    old_driver = booking.driver
    booking.driver = driver
    booking.save(update_fields=['driver', 'updated_at'])

    # Free previous driver
    if old_driver and old_driver.pk != driver.pk:
        try:
            old_driver.status = Driver.Status.AVAILABLE
            old_driver.save(update_fields=['status'])
        except Exception:
            pass

    # Mark new driver as unavailable
    try:
        driver.status = Driver.Status.UNAVAILABLE
        driver.save(update_fields=['status'])
    except Exception:
        pass

    if old_driver and old_driver.pk != driver.pk:
        add_message(request, f"Driver changed from {old_driver.full_name} to {driver.full_name}.", level='success')
    else:
        add_message(request, f"Driver {driver.full_name} assigned to booking #{booking.pk}.", level='success')
    
    response = HttpResponse(status=204)
    response['HX-Trigger'] = json.dumps({'bookingListChanged': None})
    return response


@require_POST
@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
@transaction.atomic
def approve_booking_with_driver(request, pk):
    """Approves a booking AND assigns a driver in one operation."""
    booking = get_object_or_404(
        Booking.objects.select_related('car', 'car_instance'),
        pk=pk
    )
    
    if booking.status != Booking.Status.PENDING:
        add_message(request, "Cannot approve: Booking is not in 'Pending' state.", level='error')
        return HttpResponse("Cannot approve: Booking is not in 'Pending' state.", status=400)
    
    driver_id = request.POST.get('driver_id')
    if not driver_id:
        add_message(request, "Please select a driver.", level='error')
        return HttpResponse("Driver selection required.", status=400)
    
    driver = get_object_or_404(Driver, pk=driver_id)
    
    if not driver.is_available_for_dates(booking.pickup_date, booking.return_date, exclude_booking_pk=booking.pk):
        add_message(request, f"Driver {driver.full_name} is not available for these dates.", level='error')
        return HttpResponse("Driver not available.", status=400)
    
    # Assign car instance if not already assigned
    if not booking.car_instance:
        success, message = assign_car_instance_to_booking(booking)
        if not success:
            add_message(request, f"Cannot approve booking: {message}", level='error')
            return HttpResponse(f"Assignment failed: {message}", status=400)
    else:
        message = f"Already has instance {booking.car_instance.plate_number}."
    
    # Assign driver and approve
    booking.driver = driver
    booking.status = Booking.Status.APPROVED
    booking.save(update_fields=['status', 'driver', 'updated_at'])
    
    try:
        driver.status = Driver.Status.UNAVAILABLE
        driver.save(update_fields=['status'])
    except Exception:
        pass
    
    add_message(request, f"Booking #{booking.pk} approved with driver {driver.full_name}. {message}", level='success')
    
    # Customer notification (skip for walk-ins)
    if booking.user:
        try:
            base = reverse('booking_list')
            link = f"{base}?tab=recent"
            
            Notification.objects.create(
                user=booking.user,
                audience=Notification.Audience.CUSTOMER,
                notification_type=Notification.NotificationType.BOOKING_APPROVED,
                title=f"Booking #{booking.pk} approved",
                message=f"Your booking #{booking.pk} has been approved. Driver: {driver.full_name}",
                link=link,
                related_booking_id=booking.pk,
                icon='fa-check-circle',
                color='green',
                priority=1,
            )
        except Exception:
            pass
    
    response = HttpResponse(status=204)
    response['HX-Trigger'] = json.dumps({'bookingListChanged': None})
    return response


@require_POST
@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
@transaction.atomic
def decline_booking(request, pk):
    """Declines the booking, frees assigned car instance, and saves decline metadata."""
    booking = get_object_or_404(Booking.objects.select_related('car'), pk=pk)
    
    reason_selections = request.POST.getlist('reason_selection[]')
    custom_reason = request.POST.get('custom_reason', '').strip()
    
    decline_reasons_list = []
    
    for reason in reason_selections:
        if reason:
            decline_reasons_list.append(reason)
    
    if custom_reason:
        decline_reasons_list.append(custom_reason)
    
    if not decline_reasons_list:
        add_message(request, "At least one decline reason is required.", level='error')
        return HttpResponse(status=400)
    
    # Free the assigned car instance
    if booking.car_instance:
        booking.car_instance.status = CarInstance.Status.AVAILABLE
        booking.car_instance.save(update_fields=['status'])

    # Clear shadow lock for advance bookings
    if booking.blocks_car_instance:
        booking.blocks_car_instance = None
    
    # Free assigned driver
    if booking.driver:
        try:
            booking.driver.status = Driver.Status.AVAILABLE
            booking.driver.save(update_fields=['status'])
        except Exception:
            pass
    
    # Update booking
    booking.status = Booking.Status.DECLINED
    booking.decline_reasons = decline_reasons_list
    booking.decline_reason = ", ".join(decline_reasons_list)
    booking.declined_by = request.user
    booking.declined_at = timezone.now()
    booking.save()
    
    add_message(request, f"Booking #{booking.pk} declined. Car instance freed if assigned.", level='error')
    
    # Customer notification (skip for walk-ins)
    if booking.user:
        try:
            base = reverse('booking_list')
            link = f"{base}?tab=history"
            reasons_message = "; ".join(decline_reasons_list)

            Notification.objects.create(
                user=booking.user,
                audience=Notification.Audience.CUSTOMER,
                notification_type=Notification.NotificationType.BOOKING_DECLINED,
                title=f"Booking #{booking.pk} declined",
                message=f"Your booking #{booking.pk} was declined. Reason(s): {reasons_message}",
                link=link,
                related_booking_id=booking.pk,
                icon='fa-times-circle',
                color='red',
                priority=1,
            )
        except Exception:
            pass

    response = HttpResponse(status=204)
    response['HX-Trigger'] = json.dumps({'bookingListChanged': None})
    return response


@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
def decline_reason_modal(request, pk):
    """HTMX partial view to render the decline reason selection modal."""
    booking = get_object_or_404(Booking.objects.select_related('user', 'car'), pk=pk)
    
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
        'booking': booking,
        'decline_reasons': decline_reasons,
    }
    
    return render(request, 'admin_panel/partials/_decline_reason_modal.html', context)


@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
@require_POST
def confirm_counter_payment(request, pk):
    """
    Confirm a counter payment for an approved booking.
    Generates receipt, assigns car instance, and updates status to PAID.
    """
    booking = get_object_or_404(Booking, pk=pk)
    
    if booking.payment_method != Booking.PaymentMethod.COUNTER_PAYMENT:
        logger.warning(f"Attempted to confirm counter payment for non-counter booking {pk}")
        return HttpResponse(
            '<div class="alert alert-error">This booking is not a counter payment.</div>',
            status=400
        )
    
    if booking.status != Booking.Status.APPROVED:
        logger.warning(f"Attempted to confirm counter payment for non-approved booking {pk}")
        return HttpResponse(
            '<div class="alert alert-error">Only approved bookings can be confirmed as paid.</div>',
            status=400
        )
    
    try:
        with transaction.atomic():
            payment = generate_receipt_for_booking(booking)
            logger.info(f"Generated receipt {payment.receipt_number} for counter payment booking {pk}")
            
            if not booking.car_instance:
                success, message = assign_car_instance_to_booking(booking)
                if not success:
                    logger.error(f"Failed to assign car instance for booking {pk}: {message}")
                    return HttpResponse(
                        f'<div class="alert alert-error">Payment confirmed but vehicle assignment failed: {message}</div>',
                        status=500
                    )
                logger.info(f"Assigned car instance for booking {pk}: {message}")
            
            booking.status = Booking.Status.PAID
            booking.save(update_fields=['status', 'updated_at'])
            logger.info(f"Booking {pk} marked as PAID via counter payment")
            
            # Notify admins
            admins = User.objects.filter(is_staff=True)
            for admin in admins:
                Notification.objects.create(
                    user=admin,
                    message=f"Counter payment confirmed for booking #{booking.id}",
                    link=f"/admin_panel/adminBookings/?tab=pickups&highlight={booking.id}"
                )
        
        response = HttpResponse(status=200)
        response['HX-Trigger'] = 'bookingUpdated'
        add_message(request, f"Payment confirmed for booking #{pk}. Receipt: {payment.receipt_number}", level='success')
        return response
        
    except Exception as e:
        logger.error(f"Error confirming counter payment for booking {pk}: {e}", exc_info=True)
        return HttpResponse(
            f'<div class="alert alert-error">Error confirming payment: {str(e)}</div>',
            status=500
        )
