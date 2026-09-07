"""
Admin Panel Export Views

Handles Excel export and receipt modal functionality.
"""
from datetime import timedelta

from django.shortcuts import render, get_object_or_404
from django.http import HttpResponse
from django.contrib.auth.decorators import login_required, user_passes_test

from apps.bookings.models import Booking
from apps.admin_panel.permissions import in_staff_group
from apps.admin_panel.services.exports import (
    build_booking_reports_filename,
    build_booking_reports_workbook,
)
from apps.admin_panel.services.receipts import build_booking_receipt_context
from apps.admin_panel.services.report_service import (
    parse_report_filters,
    get_filtered_bookings_queryset,
)


@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
def export_bookings_xlsx(request):
    """
    Export bookings to Excel with professional formatting.
    Uses shared report_service for filtering logic.
    """
    # Parse filters using shared service
    filters = parse_report_filters(request)
    
    # Get filtered queryset
    qs = get_filtered_bookings_queryset(filters)

    workbook_bytes = build_booking_reports_workbook(qs)
    filename = build_booking_reports_filename(filters)

    resp = HttpResponse(
        workbook_bytes,
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    resp["Content-Disposition"] = f'attachment; filename="{filename}"'
    return resp


@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
def booking_receipt_modal(request, pk):
    """Display booking receipt in modal for the Reports Table."""
    booking = get_object_or_404(
        Booking.objects.select_related(
            'user', 
            'user__profile',
            'car',
            'car_instance',
            'pickup_location',
            'payment'
        ).prefetch_related('penalties', 'extensions'), 
        pk=pk
    )
    
    context = build_booking_receipt_context(booking)
    return render(request, 'admin_panel/partials/_booking_receipt_modal.html', context)
