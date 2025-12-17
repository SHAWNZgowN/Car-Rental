"""
Admin Panel Extension Views

Handles booking extension viewing and receipt display for staff.
"""
from datetime import timedelta

from django.shortcuts import render, get_object_or_404
from django.http import HttpResponse
from django.contrib.auth.decorators import login_required, user_passes_test

from bookings.models import Booking, BookingExtension
from admin_panel.utils import in_staff_group
from config.utils.messages import add_message


@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
def view_booking_extensions(request, booking_id):
    """HTMX partial to show extension history modal for staff."""
    booking = get_object_or_404(
        Booking.objects.prefetch_related('extensions'),
        pk=booking_id
    )
    
    extensions = booking.extensions.filter(
        status=BookingExtension.Status.PAID
    ).order_by('created_at')
    
    total_extension_cost = sum(ext.total for ext in extensions)
    total_days_added = sum(ext.number_of_days for ext in extensions)
    
    context = {
        'booking': booking,
        'extensions': extensions,
        'total_extension_cost': total_extension_cost,
        'total_days_added': total_days_added,
    }
    
    return render(request, 'admin_panel/partials/_booking_extension_details_modal.html', context)


@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
def admin_view_receipt(request, booking_id):
    """HTMX partial to show receipt modal for staff."""
    booking = get_object_or_404(
        Booking.objects.select_related('payment', 'car', 'user', 'user__profile')
                       .prefetch_related('extensions', 'penalties'),
        pk=booking_id
    )
    
    if not hasattr(booking, 'payment') or not booking.payment:
        add_message(request, "Receipt details are not available for this booking.", level='error')
        return HttpResponse("No payment found for this booking.", status=404)
    
    payment = booking.payment
    
    paid_extensions = booking.extensions.filter(status=BookingExtension.Status.PAID)
    total_extension_cost = sum(ext.total for ext in paid_extensions)
    
    context = {
        'booking': booking,
        'payment': payment,
        'total_extension_cost': total_extension_cost,
    }
    
    # Add driver fee breakdown if applicable
    if booking.with_driver:
        weekday_days = 0
        weekend_days = 0
        driver_weekday_rate = booking.car.driver_price_per_day
        driver_weekend_rate = booking.car.driver_weekend_rate
        current_date = booking.pickup_date
        while current_date < booking.return_date:
            if current_date.weekday() < 5:
                weekday_days += 1
            else:
                weekend_days += 1
            current_date += timedelta(days=1)
        context.update({
            'weekday_days': weekday_days,
            'weekend_days': weekend_days,
            'driver_weekday_rate': driver_weekday_rate,
            'driver_weekend_rate': driver_weekend_rate,
        })
    
    return render(request, 'admin_panel/partials/_booking_receipt_modal.html', context)
