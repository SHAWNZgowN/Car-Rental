"""
Admin Panel Export Views

Handles Excel export and receipt modal functionality.
"""
from io import BytesIO
from datetime import date, timedelta
from decimal import Decimal

from django.shortcuts import render, get_object_or_404
from django.http import HttpResponse
from django.contrib.auth.decorators import login_required, user_passes_test
from django.utils import timezone
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side

from bookings.models import Booking
from admin_panel.utils import in_staff_group
from admin_panel.services.report_service import (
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

    wb = Workbook()
    ws = wb.active
    ws.title = "Booking Reports"

    # Headers
    headers = [
        "Customer", "Car", "Grand Total", "Penalty", 
        "Status", "Action Date"
    ]
    ws.append(headers)

    # Professional header styling
    header_fill = PatternFill(start_color="1E40AF", end_color="1E40AF", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True, size=11)
    border = Border(
        left=Side(style='thin', color='D1D5DB'),
        right=Side(style='thin', color='D1D5DB'),
        top=Side(style='thin', color='D1D5DB'),
        bottom=Side(style='thin', color='D1D5DB')
    )
    
    for cell in ws[1]:
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal='center', vertical='center')
        cell.border = border
    
    # Freeze header row
    ws.freeze_panes = 'A2'
    
    # Add data rows
    for idx, b in enumerate(qs, start=2):
        if b.user:
            customer_name = b.user.get_full_name() or b.user.username
        else:
            customer_name = b.guest_name
        penalty_amt = float(b.penalty_total) if b.penalty_total else 0.00
        
        ws.append([
            customer_name,
            b.car.name,
            float(b.grand_total),
            penalty_amt,
            b.get_status_display(),
            timezone.localtime(b.get_action_date()).strftime("%Y-%m-%d %I:%M %p"),
        ])
        
        # Alternating row colors
        if idx % 2 == 0:
            row_fill = PatternFill(start_color="F9FAFB", end_color="F9FAFB", fill_type="solid")
        else:
            row_fill = PatternFill(start_color="FFFFFF", end_color="FFFFFF", fill_type="solid")
        
        for cell in ws[idx]:
            cell.fill = row_fill
            cell.border = border
            cell.alignment = Alignment(vertical='center')

    # Format currency columns
    for row in ws.iter_rows(min_row=2, min_col=3, max_col=4):
        for cell in row:
            cell.number_format = '₱#,##0.00'
            cell.alignment = Alignment(horizontal='right', vertical='center')
    
    # Format date column
    for row in ws.iter_rows(min_row=2, min_col=6, max_col=6):
        for cell in row:
            cell.alignment = Alignment(horizontal='center', vertical='center')

    # Column widths
    column_widths = {
        'A': 25, 'B': 30, 'C': 15, 'D': 15, 'E': 12, 'F': 20,
    }
    for col, width in column_widths.items():
        ws.column_dimensions[col].width = width
    
    # Enable auto-filter
    ws.auto_filter.ref = ws.dimensions

    # Stream to response
    bio = BytesIO()
    wb.save(bio)
    bio.seek(0)
    
    # Generate filename
    start_date = filters.get('start_date')
    end_date = filters.get('end_date')
    
    if start_date and end_date:
        filename = f"booking_reports_{start_date.isoformat()}_to_{end_date.isoformat()}.xlsx"
    elif start_date:
        filename = f"booking_reports_from_{start_date.isoformat()}.xlsx"
    elif end_date:
        filename = f"booking_reports_until_{end_date.isoformat()}.xlsx"
    else:
        filename = f"booking_reports_{date.today().isoformat()}.xlsx"
    
    resp = HttpResponse(
        bio.getvalue(),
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
    
    # Calculate extension costs
    total_extension_cost = Decimal('0.00')
    if booking.extensions.exists():
        for extension in booking.extensions.filter(status='paid'):
            total_extension_cost += extension.total
    
    # Calculate driver fee breakdown
    weekday_days = 0
    weekend_days = 0
    if booking.with_driver and booking.pickup_date and booking.return_date:
        for i in range(booking.number_of_days):
            current_date = booking.pickup_date + timedelta(days=i)
            if current_date.weekday() >= 5:
                weekend_days += 1
            else:
                weekday_days += 1
    
    driver_weekday_rate = booking.car.driver_price_per_day if booking.car.driver_price_per_day else Decimal('1500.00')
    driver_weekend_rate = booking.car.driver_weekend_rate if booking.car.driver_weekend_rate else Decimal('2000.00')
    
    context = {
        'booking': booking,
        'payment': booking.payment if hasattr(booking, 'payment') else None,
        'total_extension_cost': total_extension_cost,
        'weekday_days': weekday_days,
        'weekend_days': weekend_days,
        'driver_weekday_rate': driver_weekday_rate,
        'driver_weekend_rate': driver_weekend_rate,
    }
    return render(request, 'admin_panel/partials/_booking_receipt_modal.html', context)
