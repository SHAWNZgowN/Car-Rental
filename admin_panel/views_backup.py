from django.shortcuts import render
from io import BytesIO
from django.http import HttpResponse, JsonResponse
from openpyxl import Workbook
from openpyxl.utils import get_column_letter
from config.utils.messages import add_message
from django.db.models import Sum, Count, F
from datetime import date, timedelta
from decimal import Decimal
from bookings.models import Booking, Penalty, BookingExtension
from django.contrib.auth import authenticate, login
from django.contrib.auth.decorators import login_required, user_passes_test
from django.contrib.auth.models import User
from django.shortcuts import render, redirect
from django.db.models.functions import ExtractMonth, ExtractYear
from django.shortcuts import get_object_or_404
from django.core.paginator import Paginator
from django.views.decorators.http import require_POST
from rentals.models import Car, CarInstance, Driver
from django.db.models import Q 
from django.db import transaction 
from django.utils import timezone
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.contrib.auth.decorators import login_required, user_passes_test
from django.views.decorators.http import require_POST
from admin_panel.models import Notification
from django.urls import reverse
import json
import logging

logger = logging.getLogger(__name__)

# Create your views here.
def adminLogin(request):
    return render(request, 'admin_panel/adminLogin.html')

def in_staff_group(user):
    return user.is_authenticated and user.groups.filter(name='Staff').exists()

def staff_login(request):
    if request.method == 'POST':
        email = request.POST.get('email', '').strip()
        password = request.POST.get('password', '')

        if not email or not password:
            add_message(request, "Please enter both email and password.", level='error')
            return render(request, 'admin_panel/adminLogin.html')

        # Find user by email (case-insensitive)
        qs = User.objects.filter(email__iexact=email)
        if not qs.exists():
            add_message(request, "Invalid email or password.", level='error')
            return render(request, 'admin_panel/adminLogin.html')

        # If multiple users share the same email, block and ask to fix
        if qs.count() > 1:
            add_message(request, "Multiple accounts use this email. Contact admin.", level='error')
            return render(request, 'admin_panel/adminLogin.html')

        user = qs.first()
        user_auth = authenticate(request, username=user.username, password=password)
        if user_auth is None:
            add_message(request, "Invalid email or password.", level='error')
            return render(request, 'admin_panel/adminLogin.html')

        if not in_staff_group(user_auth):
            add_message(request, "You do not have Staff access.", level='error')
            return render(request, 'admin_panel/adminLogin.html')

        # All good
        login(request, user_auth)
        return redirect('adminReport')

    # GET
    return render(request, 'admin_panel/adminLogin.html')

@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
def adminReport(request):
    # Stats
    current_year = date.today().year
    current_month = date.today().month

    # Sales filter: PAID, COMPLETED, or PENALTY with penalty_status='paid'
    sales_filter = (
        Q(status__in=['paid', 'completed']) |
        Q(status='penalty', penalty_status='paid')
    )

    total_sales_year = Booking.objects.filter(
        sales_filter,
        created_at__year=current_year,
    ).aggregate(total=Sum(F('grand_total') + F('penalty_amount')))['total'] or 0

    total_sales_month = Booking.objects.filter(
        sales_filter,
        created_at__year=current_year,
        created_at__month=current_month,
    ).aggregate(total=Sum(F('grand_total') + F('penalty_amount')))['total'] or 0

    total_bookings = Booking.objects.filter(status=Booking.Status.PENDING).count()
    
    # Pickups: Booking status = paid AND car_instance status = booked
    pickups_count = Booking.objects.filter(
        status=Booking.Status.PAID,
        car_instance__status='booked'
    ).count()
    
    # Returns: Booking status = paid AND car_instance status = in_use
    returns_count = Booking.objects.filter(
        status=Booking.Status.PAID,
        car_instance__status='in_use'
    ).count()
    
    # Penalty: Booking status = penalty
    penalty_count = Booking.objects.filter(status=Booking.Status.PENALTY).count()

    # Report table bookings - optimized with select_related
    bookings = Booking.objects.select_related("user", "car", "car_instance").order_by("-created_at")

    context = {
        "total_sales_year": total_sales_year,
        "total_sales_month": total_sales_month,
        "total_bookings": total_bookings,
        "pickups_count": pickups_count,
        "returns_count": returns_count,
        "penalty_count": penalty_count,
        "bookings": bookings,
    }
    return render(request, "admin_panel/adminReport.html", context)

def _payment_status_safe(b):
    # Booking has related_name='payment' on Payment OneToOneField
    p = getattr(b, "payment", None)
    return getattr(p, "status", "")

@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
def export_bookings_xlsx(request):
    """
    Export bookings to Excel with professional formatting.
    Matches the Reports Table structure and respects active filters.
    Supports custom date range filtering with Start Date and End Date.
    """
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from django.db.models import Sum
    from datetime import datetime, timedelta
    
    # Apply same filters as reports_panel
    status_filter = request.GET.get('status', 'all')
    date_range = request.GET.get('date_range', 'all')
    start_date_str = request.GET.get('start_date', '').strip()
    end_date_str = request.GET.get('end_date', '').strip()
    service_type = request.GET.get('service_type', 'all')
    car_category = request.GET.get('car_category', 'all')
    has_penalty = request.GET.get('has_penalty', 'all')
    search_query = request.GET.get('search', '').strip()
    
    # Parse custom date range
    start_date = None
    end_date = None
    try:
        if start_date_str:
            start_date = datetime.strptime(start_date_str, '%Y-%m-%d').date()
    except ValueError:
        start_date = None
    
    try:
        if end_date_str:
            end_date = datetime.strptime(end_date_str, '%Y-%m-%d').date()
    except ValueError:
        end_date = None
    
    # Build queryset with same filters
    qs = Booking.objects.select_related(
        "user", "user__profile", "car", "car_instance", "payment"
    ).prefetch_related('penalties').annotate(
        penalty_total=Sum('penalties__amount')
    ).order_by("-created_at")
    
    # Apply status filter
    # When 'all' is selected for export, include only Paid, Completed, and Penalty
    if status_filter == 'all':
        qs = qs.filter(status__in=[
            Booking.Status.PAID,
            Booking.Status.COMPLETED,
            Booking.Status.PENALTY,
        ])
    else:
        if status_filter == 'completed':
            qs = qs.filter(status=Booking.Status.COMPLETED)
        elif status_filter == 'paid':
            qs = qs.filter(status=Booking.Status.PAID)
        elif status_filter == 'penalty':
            qs = qs.filter(status=Booking.Status.PENALTY)
    
    # Apply date range filter
    # Custom dates take priority over preset date range
    now = timezone.now()
    if start_date or end_date:
        # Custom date range filter
        if start_date and end_date:
            qs = qs.filter(created_at__date__gte=start_date, created_at__date__lte=end_date)
        elif start_date:
            qs = qs.filter(created_at__date__gte=start_date)
        elif end_date:
            qs = qs.filter(created_at__date__lte=end_date)
    elif date_range == 'today':
        qs = qs.filter(created_at__date=now.date())
    elif date_range == 'week':
        week_start = now - timedelta(days=now.weekday())
        qs = qs.filter(created_at__gte=week_start)
    elif date_range == 'month':
        qs = qs.filter(created_at__year=now.year, created_at__month=now.month)
    elif date_range == 'year':
        qs = qs.filter(created_at__year=now.year)
    
    # Apply service type filter
    if service_type == 'self_drive':
        qs = qs.filter(with_driver=False)
    elif service_type == 'with_driver':
        qs = qs.filter(with_driver=True)
    
    # Apply car category filter
    if car_category != 'all':
        qs = qs.filter(car__category=car_category)
    
    # Apply penalty filter
    if has_penalty == 'yes':
        qs = qs.filter(penalties__isnull=False).distinct()
    elif has_penalty == 'no':
        qs = qs.filter(penalties__isnull=True)
    
    # Apply search filter
    if search_query:
        qs = qs.filter(
            Q(id__icontains=search_query) |
            Q(user__first_name__icontains=search_query) |
            Q(user__last_name__icontains=search_query) |
            Q(user__username__icontains=search_query) |
            Q(car__name__icontains=search_query)
        )

    wb = Workbook()
    ws = wb.active
    ws.title = "Booking Reports"

    # Updated headers matching the new table structure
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
        # Get customer full name
        customer_name = b.user.get_full_name() or b.user.username
        
        # Get penalty amount
        penalty_amt = float(b.penalty_total) if b.penalty_total else 0.00
        
        ws.append([
            customer_name,
            b.car.name,
            float(b.grand_total),
            penalty_amt,
            b.get_status_display(),
            timezone.localtime(b.get_action_date()).strftime("%Y-%m-%d %I:%M %p"),
        ])
        
        # Alternating row colors for readability
        if idx % 2 == 0:
            row_fill = PatternFill(start_color="F9FAFB", end_color="F9FAFB", fill_type="solid")
        else:
            row_fill = PatternFill(start_color="FFFFFF", end_color="FFFFFF", fill_type="solid")
        
        for cell in ws[idx]:
            cell.fill = row_fill
            cell.border = border
            cell.alignment = Alignment(vertical='center')

    # Format currency columns (Grand Total = column 3, Penalty = column 4)
    for row in ws.iter_rows(min_row=2, min_col=3, max_col=4):
        for cell in row:
            cell.number_format = '₱#,##0.00'
            cell.alignment = Alignment(horizontal='right', vertical='center')
    
    # Format date column
    for row in ws.iter_rows(min_row=2, min_col=6, max_col=6):
        for cell in row:
            cell.alignment = Alignment(horizontal='center', vertical='center')

    # Auto-adjust column widths
    column_widths = {
        'A': 25,  # Customer
        'B': 30,  # Car
        'C': 15,  # Grand Total
        'D': 15,  # Penalty
        'E': 12,  # Status
        'F': 20,  # Created At
    }
    for col, width in column_widths.items():
        ws.column_dimensions[col].width = width
    
    # Enable auto-filter
    ws.auto_filter.ref = ws.dimensions

    # Stream to response
    bio = BytesIO()
    wb.save(bio)
    bio.seek(0)
    
    # Generate filename with custom date range if provided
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

def revenue_data(request):
    # Sales filter: PAID, COMPLETED, or PENALTY with penalty_status='paid'
    sales_filter = (
        Q(status__in=["paid", "completed"]) |
        Q(status="penalty", penalty_status="paid")
    )

    # --- Monthly ---
    monthly_qs = (
        Booking.objects
        .filter(sales_filter)
        .annotate(month=ExtractMonth("created_at"))
        .values("month")
        .annotate(total=Sum(F("grand_total") + F("penalty_amount")))
        .order_by("month")
    )
    monthly_data = [0] * 12
    for m in monthly_qs:
        monthly_data[m["month"] - 1] = float(m["total"])

    # --- Yearly ---
    yearly_qs = (
        Booking.objects
        .filter(sales_filter)
        .annotate(year=ExtractYear("created_at"))
        .values("year")
        .annotate(total=Sum(F("grand_total") + F("penalty_amount")))
        .order_by("year")
    )
    yearly_data = [{"year": y["year"], "total": float(y["total"])} for y in yearly_qs]

    return JsonResponse({
        "monthly": monthly_data,
        "yearly": yearly_data,
    })

def revenue_panel(request):
    return render(request, "admin_panel/partials/_revenue_panel.html")

def reports_panel(request):
    """
    Enhanced reports panel with filtering, search, and pagination.
    Supports custom date range filtering with Start Date and End Date.
    """
    from datetime import datetime, timedelta
    from django.db.models import Q, Sum
    
    # Get filter parameters
    status_filter = request.GET.get('status', 'all')
    date_range = request.GET.get('date_range', 'all')
    start_date_str = request.GET.get('start_date', '').strip()
    end_date_str = request.GET.get('end_date', '').strip()
    service_type = request.GET.get('service_type', 'all')
    car_category = request.GET.get('car_category', 'all')
    has_penalty = request.GET.get('has_penalty', 'all')
    search_query = request.GET.get('search', '').strip()
    
    # Parse custom date range
    start_date = None
    end_date = None
    try:
        if start_date_str:
            start_date = datetime.strptime(start_date_str, '%Y-%m-%d').date()
    except ValueError:
        start_date = None
    
    try:
        if end_date_str:
            end_date = datetime.strptime(end_date_str, '%Y-%m-%d').date()
    except ValueError:
        end_date = None
    
    # Start with base queryset - optimize with select_related and prefetch_related
    bookings = Booking.objects.select_related(
        'user', 'user__profile', 'car', 'payment'
    ).prefetch_related('penalties').annotate(
        penalty_total=Sum('penalties__amount')
    ).order_by('-created_at')
    
    # Apply status filter
    # When 'all' is selected, show only Paid, Completed, and Penalty statuses
    if status_filter == 'all':
        bookings = bookings.filter(status__in=[
            Booking.Status.PAID,
            Booking.Status.COMPLETED,
            Booking.Status.PENALTY,
        ])
    else:
        if status_filter == 'completed':
            bookings = bookings.filter(status=Booking.Status.COMPLETED)
        elif status_filter == 'paid':
            bookings = bookings.filter(status=Booking.Status.PAID)
        elif status_filter == 'penalty':
            bookings = bookings.filter(status=Booking.Status.PENALTY)
    
    # Apply date range filter
    # Custom dates take priority over preset date range
    now = timezone.now()
    if start_date or end_date:
        # Custom date range filter
        if start_date and end_date:
            bookings = bookings.filter(created_at__date__gte=start_date, created_at__date__lte=end_date)
        elif start_date:
            bookings = bookings.filter(created_at__date__gte=start_date)
        elif end_date:
            bookings = bookings.filter(created_at__date__lte=end_date)
    elif date_range == 'today':
        bookings = bookings.filter(created_at__date=now.date())
    elif date_range == 'week':
        week_start = now - timedelta(days=now.weekday())
        bookings = bookings.filter(created_at__gte=week_start)
    elif date_range == 'month':
        bookings = bookings.filter(created_at__year=now.year, created_at__month=now.month)
    elif date_range == 'year':
        bookings = bookings.filter(created_at__year=now.year)
    
    # Apply service type filter
    if service_type == 'self_drive':
        bookings = bookings.filter(with_driver=False)
    elif service_type == 'with_driver':
        bookings = bookings.filter(with_driver=True)
    
    # Apply car category filter
    if car_category != 'all':
        bookings = bookings.filter(car__category=car_category)
    
    # Apply penalty filter
    if has_penalty == 'yes':
        bookings = bookings.filter(penalties__isnull=False).distinct()
    elif has_penalty == 'no':
        bookings = bookings.filter(penalties__isnull=True)
    
    # Apply search filter
    if search_query:
        bookings = bookings.filter(
            Q(id__icontains=search_query) |
            Q(user__first_name__icontains=search_query) |
            Q(user__last_name__icontains=search_query) |
            Q(user__username__icontains=search_query) |
            Q(car__name__icontains=search_query)
        )
    
    # Pagination
    paginator = Paginator(bookings, 20)  # 20 items per page
    page_number = request.GET.get('page', 1)
    page_obj = paginator.get_page(page_number)
    
    # Get car categories for filter dropdown
    from rentals.models import Car
    car_categories = Car.Category.choices
    
    context = {
        'bookings': page_obj,
        'page_obj': page_obj,
        'car_categories': car_categories,
        'filters': {
            'status': status_filter,
            'date_range': date_range,
            'start_date': start_date_str,
            'end_date': end_date_str,
            'service_type': service_type,
            'car_category': car_category,
            'has_penalty': has_penalty,
            'search': search_query,
        }
    }
    return render(request, "admin_panel/partials/_reports_panel.html", context)


@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
def print_report_view(request):
    """
    Print-optimized report view that renders all filtered bookings (no pagination)
    as a professional A4 document ready for printing.
    """
    from datetime import datetime, timedelta
    from django.db.models import Q, Sum
    
    # Get filter parameters (same as reports_panel)
    status_filter = request.GET.get('status', 'all')
    date_range = request.GET.get('date_range', 'all')
    start_date_str = request.GET.get('start_date', '').strip()
    end_date_str = request.GET.get('end_date', '').strip()
    service_type = request.GET.get('service_type', 'all')
    car_category = request.GET.get('car_category', 'all')
    has_penalty = request.GET.get('has_penalty', 'all')
    search_query = request.GET.get('search', '').strip()
    
    # Parse custom date range
    start_date = None
    end_date = None
    try:
        if start_date_str:
            start_date = datetime.strptime(start_date_str, '%Y-%m-%d').date()
    except ValueError:
        start_date = None
    
    try:
        if end_date_str:
            end_date = datetime.strptime(end_date_str, '%Y-%m-%d').date()
    except ValueError:
        end_date = None
    
    # Build queryset with same filters as reports_panel (no pagination)
    bookings = Booking.objects.select_related(
        'user', 'user__profile', 'car', 'payment'
    ).prefetch_related('penalties').annotate(
        penalty_total=Sum('penalties__amount')
    ).order_by('-created_at')
    
    # Apply status filter
    # When 'all' is selected, show only Paid, Completed, and Penalty statuses
    if status_filter == 'all':
        bookings = bookings.filter(status__in=[
            Booking.Status.PAID,
            Booking.Status.COMPLETED,
            Booking.Status.PENALTY,
        ])
    else:
        if status_filter == 'completed':
            bookings = bookings.filter(status=Booking.Status.COMPLETED)
        elif status_filter == 'paid':
            bookings = bookings.filter(status=Booking.Status.PAID)
        elif status_filter == 'penalty':
            bookings = bookings.filter(status=Booking.Status.PENALTY)
    
    # Apply date range filter
    # Custom dates take priority over preset date range
    now = timezone.now()
    if start_date or end_date:
        # Custom date range filter
        if start_date and end_date:
            bookings = bookings.filter(created_at__date__gte=start_date, created_at__date__lte=end_date)
        elif start_date:
            bookings = bookings.filter(created_at__date__gte=start_date)
        elif end_date:
            bookings = bookings.filter(created_at__date__lte=end_date)
    elif date_range == 'today':
        bookings = bookings.filter(created_at__date=now.date())
    elif date_range == 'week':
        week_start = now - timedelta(days=now.weekday())
        bookings = bookings.filter(created_at__gte=week_start)
    elif date_range == 'month':
        bookings = bookings.filter(created_at__year=now.year, created_at__month=now.month)
    elif date_range == 'year':
        bookings = bookings.filter(created_at__year=now.year)
    
    # Apply service type filter
    if service_type == 'self_drive':
        bookings = bookings.filter(with_driver=False)
    elif service_type == 'with_driver':
        bookings = bookings.filter(with_driver=True)
    
    # Apply car category filter
    if car_category != 'all':
        bookings = bookings.filter(car__category=car_category)
    
    # Apply penalty filter
    if has_penalty == 'yes':
        bookings = bookings.filter(penalties__isnull=False).distinct()
    elif has_penalty == 'no':
        bookings = bookings.filter(penalties__isnull=True)
    
    # Apply search filter
    if search_query:
        bookings = bookings.filter(
            Q(id__icontains=search_query) |
            Q(user__first_name__icontains=search_query) |
            Q(user__last_name__icontains=search_query) |
            Q(user__username__icontains=search_query) |
            Q(car__name__icontains=search_query)
        )
    
    # Calculate totals for summary
    bookings_list = list(bookings)  # Evaluate queryset once
    total_records = len(bookings_list)
    total_grand_total = sum(b.grand_total or 0 for b in bookings_list)
    total_penalties = sum(b.penalty_total or 0 for b in bookings_list)
    combined_total = total_grand_total + total_penalties
    
    # Build filter description for the header
    filter_parts = []
    if status_filter != 'all':
        filter_parts.append(status_filter.title())
    if date_range == 'today':
        filter_parts.append('Today')
    elif date_range == 'week':
        filter_parts.append('This Week')
    elif date_range == 'month':
        filter_parts.append('This Month')
    elif date_range == 'year':
        filter_parts.append('This Year')
    elif start_date or end_date:
        if start_date and end_date:
            filter_parts.append(f'{start_date_str} to {end_date_str}')
        elif start_date:
            filter_parts.append(f'From {start_date_str}')
        else:
            filter_parts.append(f'Until {end_date_str}')
    
    filter_description = ', '.join(filter_parts) if filter_parts else 'All Time'
    
    context = {
        'bookings': bookings_list,
        'total_records': total_records,
        'total_grand_total': total_grand_total,
        'total_penalties': total_penalties,
        'combined_total': combined_total,
        'generated_at': timezone.now(),
        'filter_description': filter_description,
        'filters': {
            'status': status_filter,
            'date_range': date_range,
            'start_date': start_date_str,
            'end_date': end_date_str,
            'service_type': service_type,
            'car_category': car_category,
            'has_penalty': has_penalty,
            'search': search_query,
        }
    }
    return render(request, "admin_panel/partials/_print_report.html", context)


# ===================================================================
# === OPERATIONS CALENDAR VIEWS =====================================
# ===================================================================

def calendar_panel(request):
    """
    Renders the Operations Calendar panel partial template.
    The actual event data is fetched via AJAX from calendar_events.
    """
    return render(request, "admin_panel/partials/_calendar_panel.html")


def calendar_events(request):
    """
    API endpoint that returns calendar events for pickups or returns.
    
    Query Parameters:
    - mode: 'pickups' or 'returns'
    - start: Start date (YYYY-MM-DD)
    - end: End date (YYYY-MM-DD)
    
    Returns JSON with events array for FullCalendar.
    """
    mode = request.GET.get('mode', 'pickups')
    start_date_str = request.GET.get('start', '')
    end_date_str = request.GET.get('end', '')
    
    events = []
    today = date.today()
    
    try:
        # Parse dates
        if start_date_str:
            start_date = date.fromisoformat(start_date_str)
        else:
            start_date = today - timedelta(days=30)
        
        if end_date_str:
            end_date = date.fromisoformat(end_date_str)
        else:
            end_date = today + timedelta(days=60)
    except ValueError:
        start_date = today - timedelta(days=30)
        end_date = today + timedelta(days=60)
    
    if mode == 'pickups':
        # Pickups: PAID bookings with assigned instance, awaiting pickup
        # These are bookings with status=PAID and car_instance with BOOKED status
        bookings = Booking.objects.select_related(
            'user', 'car', 'car_instance'
        ).filter(
            status=Booking.Status.PAID,
            car_instance__isnull=False,
            car_instance__status=CarInstance.Status.BOOKED,
            pickup_date__gte=start_date,
            pickup_date__lte=end_date
        )
        
        for booking in bookings:
            customer_name = f"{booking.user.first_name} {booking.user.last_name}".strip()
            if not customer_name:
                customer_name = booking.user.username
            
            time_str = booking.pickup_time.strftime('%I:%M %p') if booking.pickup_time else ''
            
            events.append({
                'id': f'pickup-{booking.id}',
                'title': booking.car.name,
                'start': booking.pickup_date.isoformat(),
                'allDay': True,
                'backgroundColor': '#10b981',  # Emerald-500
                'borderColor': '#10b981',
                'textColor': '#ffffff',
                'extendedProps': {
                    'bookingId': booking.id,
                    'carName': booking.car.name,
                    'customerName': customer_name,
                    'time': time_str,
                    'plateNumber': booking.car_instance.plate_number if booking.car_instance else '',
                    'isOverdue': False,
                    'tooltip': f"Pickup: {booking.car.name}\nCustomer: {customer_name}\nTime: {time_str}"
                }
            })
    
    elif mode == 'returns':
        # Returns: Bookings that are "In Use" (PAID with IN_USE instance)
        # Also include overdue returns (return_date < today)
        bookings = Booking.objects.select_related(
            'user', 'car', 'car_instance'
        ).filter(
            status=Booking.Status.PAID,
            car_instance__isnull=False,
            car_instance__status=CarInstance.Status.IN_USE
        ).filter(
            Q(return_date__gte=start_date, return_date__lte=end_date) |
            Q(return_date__lt=today)  # Include overdue
        )
        
        for booking in bookings:
            customer_name = f"{booking.user.first_name} {booking.user.last_name}".strip()
            if not customer_name:
                customer_name = booking.user.username
            
            is_overdue = booking.return_date < today
            
            # For overdue bookings, show on today's date
            event_date = today if is_overdue else booking.return_date
            
            events.append({
                'id': f'return-{booking.id}',
                'title': booking.car.name,
                'start': event_date.isoformat(),
                'allDay': True,
                'backgroundColor': '#f97316' if is_overdue else '#ef4444',  # Orange-500 or Red-500
                'borderColor': '#f97316' if is_overdue else '#ef4444',
                'textColor': '#ffffff',
                'extendedProps': {
                    'bookingId': booking.id,
                    'carName': booking.car.name,
                    'customerName': customer_name,
                    'time': '',
                    'plateNumber': booking.car_instance.plate_number if booking.car_instance else '',
                    'isOverdue': is_overdue,
                    'originalReturnDate': booking.return_date.isoformat() if is_overdue else None,
                    'tooltip': f"{'OVERDUE ' if is_overdue else ''}Return: {booking.car.name}\nCustomer: {customer_name}" + 
                              (f"\nOriginal Due: {booking.return_date.strftime('%b %d, %Y')}" if is_overdue else '')
                }
            })
    
    return JsonResponse({'events': events})


@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
def booking_receipt_modal(request, pk):
    """
    Display booking receipt in modal for the Reports Table.
    """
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
    
    # Calculate driver fee breakdown for display
    weekday_days = 0
    weekend_days = 0
    if booking.with_driver and booking.pickup_date and booking.return_date:
        for i in range(booking.number_of_days):
            current_date = booking.pickup_date + timedelta(days=i)
            if current_date.weekday() >= 5:  # Saturday or Sunday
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


@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
@require_POST
def confirm_counter_payment(request, pk):
    """
    Confirm a counter payment for an approved booking.
    
    This view handles the admin action of confirming that a customer
    has paid at the counter/HQ. It:
    1. Validates the booking is counter_payment and APPROVED
    2. Generates a receipt using the helper function
    3. Assigns a car instance if not already assigned
    4. Updates booking status to PAID
    5. Returns HTMX-compatible response
    
    Args:
        pk: Booking primary key
    
    Returns:
        HttpResponse: HTMX response with updated card or error
    """
    from bookings.models import Booking
    from bookings.helpers import generate_receipt_for_booking, assign_car_instance_to_booking
    from config.utils.messages import add_message
    
    booking = get_object_or_404(Booking, pk=pk)
    
    # Validate booking is counter payment
    if booking.payment_method != Booking.PaymentMethod.COUNTER_PAYMENT:
        logger.warning(f"Attempted to confirm counter payment for non-counter booking {pk}")
        return HttpResponse(
            '<div class="alert alert-error">This booking is not a counter payment.</div>',
            status=400
        )
    
    # Validate booking is approved
    if booking.status != Booking.Status.APPROVED:
        logger.warning(f"Attempted to confirm counter payment for non-approved booking {pk}")
        return HttpResponse(
            '<div class="alert alert-error">Only approved bookings can be confirmed as paid.</div>',
            status=400
        )
    
    try:
        with transaction.atomic():
            # Generate receipt
            payment = generate_receipt_for_booking(booking)
            logger.info(f"Generated receipt {payment.receipt_number} for counter payment booking {pk}")
            
            # Assign car instance if not already assigned
            if not booking.car_instance:
                success, message = assign_car_instance_to_booking(booking)
                if not success:
                    logger.error(f"Failed to assign car instance for booking {pk}: {message}")
                    return HttpResponse(
                        f'<div class="alert alert-error">Payment confirmed but vehicle assignment failed: {message}</div>',
                        status=500
                    )
                logger.info(f"Assigned car instance for booking {pk}: {message}")
            
            # Update booking status to PAID
            booking.status = Booking.Status.PAID
            booking.save(update_fields=['status', 'updated_at'])
            logger.info(f"Booking {pk} marked as PAID via counter payment")
            
            # Create notification for admins
            admins = User.objects.filter(is_staff=True)
            for admin in admins:
                Notification.objects.create(
                    user=admin,
                    message=f"Counter payment confirmed for booking #{booking.id}",
                    link=f"/admin_panel/adminBookings/?tab=pickups&highlight={booking.id}"
                )
        
        # Return success response - trigger refresh of the booking list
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


@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
def adminCars(request):
    """
    Renders the main page structure for managing cars.
    Passes filter choices to the template.
    """
    context = {
        'brands': Car.Brand.choices,
        'categories': Car.Category.choices,
        'fuel_types': Car.FuelType.choices,
        'transmissions': Car.Transmission.choices,
    }
    return render(request, 'admin_panel/adminCars.html', context)


@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
def car_list_partial(request, status=None):
    """
    HTMX view to fetch, filter, search, and render a paginated list of cars
    that have at least one CarInstance with the specified status.
    
    Status can be: 'available', 'booked', 'in_use', 'maintenance'
    """
    # Prefer explicit query param if provided (frontend will send it via hidden input)
    status = request.GET.get('status', status or 'available')

    # Map URL/status param to CarInstance.Status values
    status_mapping = {
        'available': CarInstance.Status.AVAILABLE,
        'booked': CarInstance.Status.BOOKED,
        'in_use': CarInstance.Status.IN_USE,
        'maintenance': CarInstance.Status.MAINTENANCE,
    }
    
    if status not in status_mapping:
        return HttpResponse("Invalid status.", status=400)
    
    instance_status = status_mapping[status]

    # Start with cars that have at least one instance with the specified status
    car_list = Car.objects.filter(
        instances__status=instance_status
    ).distinct().order_by('brand', 'name')

    # Get search and filter parameters from the request
    search_query = request.GET.get('search', '')
    brand = request.GET.get('brand', '')
    category = request.GET.get('category', '')
    fuel_type = request.GET.get('fuel_type', '')
    transmission = request.GET.get('transmission', '')

    # Apply search filter
    if search_query:
        car_list = car_list.filter(
            Q(name__icontains=search_query) |
            Q(brand__icontains=search_query)
        )

    # Apply dropdown filters
    if brand:
        car_list = car_list.filter(brand=brand)
    if category:
        car_list = car_list.filter(category=category)
    if fuel_type:
        car_list = car_list.filter(fuel_type=fuel_type)
    if transmission:
        car_list = car_list.filter(transmission=transmission)

    # Pagination
    paginator = Paginator(car_list, 9)
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)

    # Pass all parameters back to the template for pagination links
    context = {
        'page_obj': page_obj,
        'status': status,
        'search_query': search_query,
        'selected_brand': brand,
        'selected_category': category,
        'selected_fuel_type': fuel_type,
        'selected_transmission': transmission,
    }
    return render(request, "admin_panel/partials/_car_list.html", context)


@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
def car_instances_list(request, car_id):
    """
    Display all instances for a specific car type with management options.
    """
    car = get_object_or_404(Car, pk=car_id)
    instances = car.instances.all().order_by('plate_number')
    available_count = instances.filter(status=CarInstance.Status.AVAILABLE).count()
    
    context = {
        'car': car,
        'instances': instances,
        'available_count': available_count,
    }
    return render(request, 'admin_panel/partials/_car_instances_list.html', context)


@require_POST
@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
@transaction.atomic
def change_car_status(request, pk):
    """
    HTMX view to toggle a CarInstance's status between 'Available' and 'Maintenance'.
    This allows admin to manually override a specific vehicle's availability.
    
    Note: This operates on CarInstance PK, not Car PK.
    """
    car_instance = get_object_or_404(CarInstance, pk=pk)

    # Determine the new status
    if car_instance.status == CarInstance.Status.AVAILABLE:
        car_instance.status = CarInstance.Status.MAINTENANCE
    elif car_instance.status == CarInstance.Status.MAINTENANCE:
        car_instance.status = CarInstance.Status.AVAILABLE
    # For safety, do not change status if it's 'Booked' or 'In Use'
    else:
        # Return an error or just do nothing
        return HttpResponse(status=400, content=f"Cannot change status for car {car_instance.plate_number}: Currently {car_instance.get_status_display()}.")

    car_instance.save(update_fields=['status'])

    # Return success response
    return HttpResponse(status=200)

@require_POST
@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
@transaction.atomic
def change_instance_status(request, car_id):
    """
    HTMX view to change a specific CarInstance's status.
    Used from the car management interface with dropdown selection.
    
    Expected POST data:
    - instance_id: The CarInstance PK to modify
    - new_status: Target status ('available' or 'maintenance')
    """
    car = get_object_or_404(Car, pk=car_id)
    instance_id = request.POST.get('instance_id')
    new_status = request.POST.get('new_status')
    
    if not instance_id or not new_status:
        add_message(request, "Missing required parameters.", level='error')
        return render(request, 'admin_panel/partials/_htmx_messages.html')
    
    # Get the instance
    car_instance = get_object_or_404(CarInstance, pk=instance_id, car=car)
    
    # Map string status to CarInstance.Status
    status_mapping = {
        'available': CarInstance.Status.AVAILABLE,
        'maintenance': CarInstance.Status.MAINTENANCE,
    }
    
    if new_status not in status_mapping:
        add_message(request, "Invalid status change requested.", level='error')
        return render(request, 'admin_panel/partials/_htmx_messages.html')
    
    # Prevent changing status if currently booked or in use
    if car_instance.status in [CarInstance.Status.BOOKED, CarInstance.Status.IN_USE]:
        add_message(request, f"Cannot change status for {car_instance.plate_number}: Currently {car_instance.get_status_display()}.", level='error')
        return render(request, 'admin_panel/partials/_htmx_messages.html')
    
    # Change the status
    old_status = car_instance.get_status_display()
    
    # --- NEW: Smart Handoff for Advance Bookings ---
    # If changing to 'available', check if an advance booking is waiting for this instance
    if new_status == 'available':
        from bookings.models import Booking
        
        # Find advance booking that has shadow-locked this specific instance
        waiting_booking = Booking.objects.filter(
            blocks_car_instance=car_instance,
            status=Booking.Status.PENDING  # Already woken up from PENDING_CONFIRMATION
        ).order_by('pickup_date').first()
        
        if waiting_booking:
            # Auto-assign this instance to the waiting booking
            waiting_booking.car_instance = car_instance
            waiting_booking.save(update_fields=['car_instance', 'updated_at'])
            
            # Set instance to BOOKED (not AVAILABLE)
            car_instance.status = CarInstance.Status.BOOKED
            car_instance.save(update_fields=['status', 'updated_at'])
            
            add_message(
                request, 
                f"Maintenance complete! {car_instance.plate_number} has been auto-assigned to "
                f"Booking #{waiting_booking.id} ({waiting_booking.user.username}) for pickup on "
                f"{waiting_booking.pickup_date.strftime('%b %d, %Y')}.", 
                level='success'
            )
            
            # Notify the waiting customer
            try:
                from admin_panel.models import Notification
                from django.urls import reverse
                
                booking_list_url = reverse('booking_list')
                Notification.objects.create(
                    user=waiting_booking.user,
                    audience=Notification.Audience.CUSTOMER,
                    notification_type=Notification.NotificationType.BOOKING_UPDATE,
                    title="Your Car is Ready!",
                    message=f"Great news! The {waiting_booking.car.name} ({car_instance.plate_number}) "
                            f"is now ready for your booking on {waiting_booking.pickup_date.strftime('%b %d, %Y')}.",
                    link=f"{booking_list_url}?highlight={waiting_booking.id}",
                    related_booking_id=waiting_booking.id,
                    icon='fa-check-circle',
                    color='green',
                    priority=1,
                )
            except Exception as e:
                logger.warning(f"Could not send 'Car Ready' notification for booking #{waiting_booking.id}: {e}")
            
            logger.info(
                f"Auto-assigned {car_instance.plate_number} to advance booking #{waiting_booking.id} "
                f"for user {waiting_booking.user.username}"
            )
            
            response = HttpResponse("")
            response['HX-Trigger'] = json.dumps({'instanceStatusChanged': None})
            return response
    
    # --- Standard Status Change (no waiting booking) ---
    car_instance.status = status_mapping[new_status]
    car_instance.save(update_fields=['status', 'updated_at'])
    
    add_message(request, f"Successfully changed {car_instance.plate_number} from {old_status} to {car_instance.get_status_display()}.", level='success')
    
    # Return an empty 200 response with HX-Trigger encoded as JSON so HTMXMessages
    # middleware can merge it with toast events without JSON parse errors.
    response = HttpResponse("")
    response['HX-Trigger'] = json.dumps({'instanceStatusChanged': None})
    return response

@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
def adminBookings(request):
    """
    MODIFIED: Renders the main booking management shell with tabs.
    The content for each tab is now loaded dynamically via HTMX.
    """
    return render(request, 'admin_panel/adminBookings.html')

# --- New Partial & Modal Views (Added) ---
@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
def booking_list_partial(request, tab):
    """
    MODIFIED: This view now processes filter parameters and applies defaults
    for the 'bookings' tab on initial load.
    Optimized with select_related for car_instance.
    """
    from django.db.models import Count, Q as DjangoQ
    from django.conf import settings
    from bookings.helpers import check_and_cancel_expired_bookings
    
    # Check and cancel any expired approved bookings before querying (for bookings tab)
    if tab == 'bookings':
        check_and_cancel_expired_bookings()
    
    context = {'current_tab': tab}
    # Pass expiry seconds to template for countdown timer
    context['BOOKING_EXPIRY_SECONDS'] = getattr(settings, 'BOOKING_EXPIRY_SECONDS', 60)
    
    # Add extension count annotation to base queryset
    queryset = Booking.objects.select_related('user', 'car', 'car_instance', 'user__profile').annotate(
        extension_count=Count(
            'extensions',
            filter=DjangoQ(extensions__status=BookingExtension.Status.PAID)
        )
    )
    today = date.today()

    if tab == 'bookings':
        # --- 1. Define Available Filters ---
        from users.models import Profile
        context['available_filters'] = {
            'status': [
                (Booking.Status.PENDING, 'Pending'),
                (Booking.Status.APPROVED, 'Approved'),
                (Booking.Status.DECLINED, 'Declined'),
                (Booking.Status.CANCELED, 'Canceled'),
            ],
            'date_range': [
                ('today', 'Created Today'),
                ('week', 'Created This Week'),
                ('month', 'Created This Month'),
            ],
            'profile_status': [
                (Profile.Status.VERIFIED, 'Verified'),
                (Profile.Status.UNVERIFIED, 'Unverified'),
            ],
            'service_type': [
                ('with_driver', 'With Driver'),
                ('self_drive', 'Self-Drive'),
            ],
        }
        
        # --- 2. Get Selected Filters OR Set Defaults ---
        is_filtering = request.GET.get('filter_form_submitted') # A flag to know if the form was used

        # Use .get() with a default value. If the form was submitted, the default is None.
        # If it's the initial load, the default is your specified value.
        default_status = Booking.Status.PENDING if not is_filtering else None
        default_date_range = 'month' if not is_filtering else None

        selected_status = request.GET.get('status', default_status)
        selected_date_range = request.GET.get('date_range', default_date_range)
        selected_profile_status = request.GET.get('profile_status')
        selected_service_type = request.GET.get('service_type')
        search_query = request.GET.get('search', '')

        # --- 3. Apply Filters to the Queryset ---
        if selected_status:
            queryset = queryset.filter(status=selected_status)
        
        if selected_date_range:
            if selected_date_range == 'today':
                queryset = queryset.filter(created_at__date=today)
            elif selected_date_range == 'week':
                start_of_week = today - timedelta(days=today.weekday())
                queryset = queryset.filter(created_at__date__gte=start_of_week)
            elif selected_date_range == 'month':
                queryset = queryset.filter(created_at__year=today.year, created_at__month=today.month)
        
        if selected_profile_status:
            queryset = queryset.filter(user__profile__status=selected_profile_status)
        
        if selected_service_type:
            if selected_service_type == 'with_driver':
                queryset = queryset.filter(with_driver=True)
            elif selected_service_type == 'self_drive':
                queryset = queryset.filter(with_driver=False)
        
        if search_query:
            queryset = queryset.filter(
                Q(user__username__icontains=search_query) |
                Q(user__first_name__icontains=search_query) |
                Q(user__last_name__icontains=search_query) |
                Q(car__name__icontains=search_query) |
                Q(id__icontains=search_query)
            )

        # --- 4. Pass Selected Values Back to Template ---
        context['selected_filters'] = {
            'status': selected_status,
            'date_range': selected_date_range,
            'profile_status': selected_profile_status,
            'service_type': selected_service_type,
            'search': search_query,
        }

    elif tab == 'pickups':
        from users.models import Profile
        # Show bookings that are paid and have an assigned instance with BOOKED status
        queryset = queryset.filter(
            status=Booking.Status.PAID,
            car_instance__isnull=False,  # Must have an assigned vehicle
            car_instance__status=CarInstance.Status.BOOKED  # Vehicle status is BOOKED
        )
        
        # Define available filters for pickups tab
        context['available_filters'] = {
            'date_range': [
                ('today', 'Today'),
                ('week', 'This Week'),
                ('month', 'This Month'),
            ],
            'profile_status': [
                (Profile.Status.VERIFIED, 'Verified'),
                (Profile.Status.UNVERIFIED, 'Unverified'),
            ],
            'service_type': [
                ('with_driver', 'With Driver'),
                ('self_drive', 'Self-Drive'),
            ],
        }
        
        # Check if coming from calendar (Smart Default: show all time to ensure highlighted booking is visible)
        from_calendar = request.GET.get('from_calendar') == 'true'
        
        # Apply filters
        selected_date_range = request.GET.get('date_range') if not from_calendar else None
        selected_profile_status = request.GET.get('profile_status')
        selected_service_type = request.GET.get('service_type')
        search_query = request.GET.get('search', '')
        
        if selected_date_range:
            if selected_date_range == 'today':
                queryset = queryset.filter(pickup_date=today)
            elif selected_date_range == 'week':
                start_of_week = today - timedelta(days=today.weekday())
                end_of_week = start_of_week + timedelta(days=6)
                queryset = queryset.filter(pickup_date__gte=start_of_week, pickup_date__lte=end_of_week)
            elif selected_date_range == 'month':
                queryset = queryset.filter(pickup_date__year=today.year, pickup_date__month=today.month)
        
        if selected_profile_status:
            queryset = queryset.filter(user__profile__status=selected_profile_status)
        
        if selected_service_type:
            if selected_service_type == 'with_driver':
                queryset = queryset.filter(with_driver=True)
            elif selected_service_type == 'self_drive':
                queryset = queryset.filter(with_driver=False)
        
        if search_query:
            queryset = queryset.filter(
                Q(user__username__icontains=search_query) |
                Q(user__first_name__icontains=search_query) |
                Q(user__last_name__icontains=search_query) |
                Q(car__name__icontains=search_query) |
                Q(id__icontains=search_query)
            )
        
        context['selected_filters'] = {
            'date_range': selected_date_range,
            'profile_status': selected_profile_status,
            'service_type': selected_service_type,
            'search': search_query,
        }

    elif tab == 'returns':
        from users.models import Profile
        # Show bookings that are paid and have an assigned instance with IN_USE status
        queryset = queryset.filter(
            status=Booking.Status.PAID,
            car_instance__isnull=False,  # Must have an assigned vehicle
            car_instance__status=CarInstance.Status.IN_USE  # Vehicle is currently in use
        )
        
        # Define available filters for returns tab
        context['available_filters'] = {
            'date_range': [
                ('today', 'Today'),
                ('week', 'This Week'),
                ('month', 'This Month'),
            ],
            'profile_status': [
                (Profile.Status.VERIFIED, 'Verified'),
                (Profile.Status.UNVERIFIED, 'Unverified'),
            ],
            'service_type': [
                ('with_driver', 'With Driver'),
                ('self_drive', 'Self-Drive'),
            ],
        }
        
        # Check if coming from calendar (Smart Default: show all time to ensure highlighted booking is visible)
        from_calendar = request.GET.get('from_calendar') == 'true'
        
        # Apply filters
        selected_date_range = request.GET.get('date_range') if not from_calendar else None
        selected_profile_status = request.GET.get('profile_status')
        selected_service_type = request.GET.get('service_type')
        search_query = request.GET.get('search', '')
        
        if selected_date_range:
            if selected_date_range == 'today':
                queryset = queryset.filter(return_date=today)
            elif selected_date_range == 'week':
                start_of_week = today - timedelta(days=today.weekday())
                end_of_week = start_of_week + timedelta(days=6)
                queryset = queryset.filter(return_date__gte=start_of_week, return_date__lte=end_of_week)
            elif selected_date_range == 'month':
                queryset = queryset.filter(return_date__year=today.year, return_date__month=today.month)
        
        if selected_profile_status:
            queryset = queryset.filter(user__profile__status=selected_profile_status)
        
        if selected_service_type:
            if selected_service_type == 'with_driver':
                queryset = queryset.filter(with_driver=True)
            elif selected_service_type == 'self_drive':
                queryset = queryset.filter(with_driver=False)
        
        if search_query:
            queryset = queryset.filter(
                Q(user__username__icontains=search_query) |
                Q(user__first_name__icontains=search_query) |
                Q(user__last_name__icontains=search_query) |
                Q(car__name__icontains=search_query) |
                Q(id__icontains=search_query)
            )
        
        context['selected_filters'] = {
            'date_range': selected_date_range,
            'profile_status': selected_profile_status,
            'service_type': selected_service_type,
            'search': search_query,
        }

    elif tab == 'completed':
        from users.models import Profile
        queryset = queryset.filter(
            status=Booking.Status.COMPLETED
        )
        
        # Define available filters for completed tab
        context['available_filters'] = {
            'date_range': [
                ('today', 'Today'),
                ('week', 'This Week'),
                ('month', 'This Month'),
            ],
            'profile_status': [
                (Profile.Status.VERIFIED, 'Verified'),
                (Profile.Status.UNVERIFIED, 'Unverified'),
            ],
            'service_type': [
                ('with_driver', 'With Driver'),
                ('self_drive', 'Self-Drive'),
            ],
        }
        
        # Apply filters
        selected_date_range = request.GET.get('date_range')
        selected_profile_status = request.GET.get('profile_status')
        selected_service_type = request.GET.get('service_type')
        search_query = request.GET.get('search', '')
        
        if selected_date_range:
            if selected_date_range == 'today':
                queryset = queryset.filter(created_at__date=today)
            elif selected_date_range == 'week':
                start_of_week = today - timedelta(days=today.weekday())
                queryset = queryset.filter(created_at__date__gte=start_of_week)
            elif selected_date_range == 'month':
                queryset = queryset.filter(created_at__year=today.year, created_at__month=today.month)
        
        if selected_profile_status:
            queryset = queryset.filter(user__profile__status=selected_profile_status)
        
        if selected_service_type:
            if selected_service_type == 'with_driver':
                queryset = queryset.filter(with_driver=True)
            elif selected_service_type == 'self_drive':
                queryset = queryset.filter(with_driver=False)
        
        if search_query:
            queryset = queryset.filter(
                Q(user__username__icontains=search_query) |
                Q(user__first_name__icontains=search_query) |
                Q(user__last_name__icontains=search_query) |
                Q(car__name__icontains=search_query) |
                Q(id__icontains=search_query)
            )
        
        context['selected_filters'] = {
            'date_range': selected_date_range,
            'profile_status': selected_profile_status,
            'service_type': selected_service_type,
            'search': search_query,
        }

    elif tab == 'penalty':
        from users.models import Profile
        queryset = queryset.filter(
            status=Booking.Status.PENALTY
        ).prefetch_related('penalties')
        
        # Define available filters for penalty tab
        context['available_filters'] = {
            'date_range': [
                ('today', 'Today'),
                ('week', 'This Week'),
                ('month', 'This Month'),
            ],
            'profile_status': [
                (Profile.Status.VERIFIED, 'Verified'),
                (Profile.Status.UNVERIFIED, 'Unverified'),
            ],
            'service_type': [
                ('with_driver', 'With Driver'),
                ('self_drive', 'Self-Drive'),
            ],
        }
        
        # Apply filters
        selected_date_range = request.GET.get('date_range')
        selected_profile_status = request.GET.get('profile_status')
        selected_service_type = request.GET.get('service_type')
        search_query = request.GET.get('search', '')
        
        if selected_date_range:
            if selected_date_range == 'today':
                queryset = queryset.filter(updated_at__date=today)
            elif selected_date_range == 'week':
                start_of_week = today - timedelta(days=today.weekday())
                queryset = queryset.filter(updated_at__date__gte=start_of_week)
            elif selected_date_range == 'month':
                queryset = queryset.filter(updated_at__year=today.year, updated_at__month=today.month)
        
        if selected_profile_status:
            queryset = queryset.filter(user__profile__status=selected_profile_status)
        
        if selected_service_type:
            if selected_service_type == 'with_driver':
                queryset = queryset.filter(with_driver=True)
            elif selected_service_type == 'self_drive':
                queryset = queryset.filter(with_driver=False)
        
        if search_query:
            queryset = queryset.filter(
                Q(user__username__icontains=search_query) |
                Q(user__first_name__icontains=search_query) |
                Q(user__last_name__icontains=search_query) |
                Q(car__name__icontains=search_query) |
                Q(id__icontains=search_query)
            )
        
        context['selected_filters'] = {
            'date_range': selected_date_range,
            'profile_status': selected_profile_status,
            'service_type': selected_service_type,
            'search': search_query,
        }

    elif tab == 'advance':
        # --- Advance Bookings Tab: PENDING_CONFIRMATION status ---
        from users.models import Profile
        queryset = queryset.filter(
            status=Booking.Status.PENDING_CONFIRMATION
        ).select_related('blocks_car_instance', 'conflicting_with_active_booking')
        
        # Define available filters for advance tab
        context['available_filters'] = {
            'date_range': [
                ('week', 'Pickup This Week'),
                ('month', 'Pickup This Month'),
            ],
            'profile_status': [
                (Profile.Status.VERIFIED, 'Verified'),
                (Profile.Status.UNVERIFIED, 'Unverified'),
            ],
            'service_type': [
                ('with_driver', 'With Driver'),
                ('self_drive', 'Self-Drive'),
            ],
        }
        
        # Apply filters
        selected_date_range = request.GET.get('date_range')
        selected_profile_status = request.GET.get('profile_status')
        selected_service_type = request.GET.get('service_type')
        search_query = request.GET.get('search', '')
        
        if selected_date_range:
            if selected_date_range == 'week':
                start_of_week = today - timedelta(days=today.weekday())
                end_of_week = start_of_week + timedelta(days=6)
                queryset = queryset.filter(pickup_date__gte=start_of_week, pickup_date__lte=end_of_week)
            elif selected_date_range == 'month':
                queryset = queryset.filter(pickup_date__year=today.year, pickup_date__month=today.month)
        
        if selected_profile_status:
            queryset = queryset.filter(user__profile__status=selected_profile_status)
        
        if selected_service_type:
            if selected_service_type == 'with_driver':
                queryset = queryset.filter(with_driver=True)
            elif selected_service_type == 'self_drive':
                queryset = queryset.filter(with_driver=False)
        
        if search_query:
            queryset = queryset.filter(
                Q(user__username__icontains=search_query) |
                Q(user__first_name__icontains=search_query) |
                Q(user__last_name__icontains=search_query) |
                Q(car__name__icontains=search_query) |
                Q(id__icontains=search_query)
            )
        
        context['selected_filters'] = {
            'date_range': selected_date_range,
            'profile_status': selected_profile_status,
            'service_type': selected_service_type,
            'search': search_query,
        }

    elif tab == 'accounts':
        # Accounts tab doesn't need pagination for now, so we handle it separately
        users = User.objects.filter(profile__isnull=False).select_related('profile').order_by('username')
        return render(request, 'admin_panel/partials/_booking_accounts_tab.html', {'users': users})

    # =======================================================
    # === 5. ADD PAGINATION LOGIC =============
    # =======================================================
    # Determine ordering based on tab
    if tab == 'pickups':
        order_by = ['-pickup_date', '-pickup_time']
    elif tab == 'returns':
        order_by = ['-return_date']
    elif tab == 'penalty':
        order_by = ['-updated_at']
    elif tab == 'advance':
        order_by = ['pickup_date', 'created_at']  # Soonest pickups first
    else:  # bookings, completed
        order_by = ['-created_at']
    
    paginator = Paginator(queryset.order_by(*order_by), 10)
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)
    
    context['bookings'] = page_obj # Pass the page object to the context

    # =======================================================
    # === 6. ADD HTMX OPTIMIZATION ============
    # =======================================================
    # If the request is for a subsequent page (infinite scroll),
    # only send the list of cards, not the whole panel again.
    if page_number and int(page_number) > 1:
        return render(request, 'admin_panel/partials/_booking_card_list.html', context)

    # For the initial load or a filter submission, render the full panel with filters
    return render(request, 'admin_panel/partials/_booking_management_panel.html', context)

@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
def booking_detail_modal(request, pk):
    """
    Display booking details in modal with all related data optimized.
    """
    booking = get_object_or_404(
        Booking.objects.select_related(
            'user', 
            'car',
            'car_instance',  # Added for assigned vehicle info
            'user__profile',
            'pickup_location',
            'payment'  # Include payment data
        ), 
        pk=pk
    )
    context = {'booking': booking}
    return render(request, 'admin_panel/partials/_booking_detail_modal.html', context)

# --- Action Views (Modified for HTMX Trigger Response) ---

@require_POST
@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
@transaction.atomic
def approve_booking(request, pk):
    """
    Approves a booking, assigns a CarInstance, and updates statuses.
    Uses the assign_car_instance_to_booking helper for atomic assignment.
    Optimized with select_related.
    """
    from bookings.helpers import assign_car_instance_to_booking
    
    booking = get_object_or_404(Booking.objects.select_related('car', 'car_instance'), pk=pk)

    # Ensure the booking is in PENDING state
    if booking.status != Booking.Status.PENDING:
        return HttpResponse("Cannot approve: Booking is not in 'Pending' state.", status=400)

    # If an instance was already reserved at submit time, skip re-assignment
    if booking.car_instance:
        # Mark approved without changing the instance status
        booking.status = Booking.Status.APPROVED
        booking.save(update_fields=['status', 'updated_at'])
        success = True
        message = f"Booking already has assigned instance {booking.car_instance.plate_number}."
    else:
        # Attempt to assign a car instance
        success, message = assign_car_instance_to_booking(booking)
        
        if not success:
            # Assignment failed - no available instances
            add_message(request, f"Cannot approve booking: {message}", level='error')
            return HttpResponse(f"Assignment failed: {message}", status=400)
        
        # Assignment successful - update booking status
        booking.status = Booking.Status.APPROVED
        booking.save(update_fields=['status'])
    
    add_message(request, f"Booking #{booking.pk} approved. {message}", level='success')
    
    # --- Customer notification: booking approved ---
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
        # Do not break staff flow if notification fails; log in real app
        pass

    # Return the updated booking card HTML
    response = HttpResponse(status=204)
    response['HX-Trigger'] = json.dumps({'bookingListChanged': None})
    return response


# === DRIVER ASSIGNMENT VIEWS ===

@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
def assign_driver_modal(request, pk):
    """
    Returns a modal with available drivers for assignment.
    Used for both initial assignment (during approval) and changing drivers.
    """
    from rentals.models import Driver
    
    booking = get_object_or_404(
        Booking.objects.select_related('car', 'driver'),
        pk=pk
    )
    
    # Get available drivers for this booking's date range
    available_drivers = Driver.get_available_drivers(
        booking.pickup_date,
        booking.return_date,
        exclude_booking_pk=booking.pk
    )
    
    # Determine if this is an approval flow or just changing driver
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
    Does NOT approve the booking (for already approved bookings).
    """
    from rentals.models import Driver
    
    booking = get_object_or_404(
        Booking.objects.select_related('car', 'driver', 'car_instance'),
        pk=pk
    )
    
    # Validate booking status (must be approved or paid, not in_use)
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
    
    # Verify driver is available for these dates
    if not driver.is_available_for_dates(booking.pickup_date, booking.return_date, exclude_booking_pk=booking.pk):
        add_message(request, f"Driver {driver.full_name} is not available for these dates.", level='error')
        return HttpResponse("Driver not available.", status=400)
    
    # Assign the driver
    old_driver = booking.driver
    booking.driver = driver
    booking.save(update_fields=['driver', 'updated_at'])

    # If there was a previous driver, mark them AVAILABLE
    if old_driver and old_driver.pk != driver.pk:
        try:
            old_driver.status = Driver.Status.AVAILABLE
            old_driver.save(update_fields=['status'])
        except Exception:
            pass

    # Mark the newly assigned driver as UNAVAILABLE
    try:
        driver.status = Driver.Status.UNAVAILABLE
        driver.save(update_fields=['status'])
    except Exception:
        pass

    if old_driver and old_driver.pk != driver.pk:
        add_message(request, f"Driver changed from {old_driver.full_name} to {driver.full_name}.", level='success')
    else:
        add_message(request, f"Driver {driver.full_name} assigned to booking #{booking.pk}.", level='success')
    
    # Return trigger to refresh booking list
    response = HttpResponse(status=204)
    response['HX-Trigger'] = json.dumps({'bookingListChanged': None})
    return response


@require_POST
@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
@transaction.atomic
def approve_booking_with_driver(request, pk):
    """
    Approves a booking AND assigns a driver in one operation.
    Used for bookings with with_driver=True.
    """
    from bookings.helpers import assign_car_instance_to_booking
    from rentals.models import Driver
    
    booking = get_object_or_404(
        Booking.objects.select_related('car', 'car_instance'),
        pk=pk
    )
    
    # Ensure the booking is in PENDING state
    if booking.status != Booking.Status.PENDING:
        add_message(request, "Cannot approve: Booking is not in 'Pending' state.", level='error')
        return HttpResponse("Cannot approve: Booking is not in 'Pending' state.", status=400)
    
    # Get the selected driver
    driver_id = request.POST.get('driver_id')
    if not driver_id:
        add_message(request, "Please select a driver.", level='error')
        return HttpResponse("Driver selection required.", status=400)
    
    driver = get_object_or_404(Driver, pk=driver_id)
    
    # Verify driver is available for these dates
    if not driver.is_available_for_dates(booking.pickup_date, booking.return_date, exclude_booking_pk=booking.pk):
        add_message(request, f"Driver {driver.full_name} is not available for these dates.", level='error')
        return HttpResponse("Driver not available.", status=400)
    
    # Assign car instance (if not already assigned)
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
    
    # Mark assigned driver as UNAVAILABLE
    try:
        driver.status = Driver.Status.UNAVAILABLE
        driver.save(update_fields=['status'])
    except Exception:
        pass
    add_message(
        request, 
        f"Booking #{booking.pk} approved with driver {driver.full_name}. {message}", 
        level='success'
    )
    
    # Customer notification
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
    
    # Return trigger to refresh booking list
    response = HttpResponse(status=204)
    response['HX-Trigger'] = json.dumps({'bookingListChanged': None})
    return response


@require_POST
@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
@transaction.atomic
def decline_booking(request, pk):
    """
    MODIFIED: Now accepts multiple decline reasons (checkboxes) from POST data.
    Declines the booking, frees assigned car instance, and saves decline metadata.
    """
    from rentals.models import CarInstance, Driver
    
    booking = get_object_or_404(Booking.objects.select_related('car'), pk=pk)
    
    # Get multiple reasons from checkboxes
    reason_selections = request.POST.getlist('reason_selection[]')
    custom_reason = request.POST.get('custom_reason', '').strip()
    
    # Collect all reasons
    decline_reasons_list = []
    
    # Add selected standard reasons
    for reason in reason_selections:
        if reason:
            decline_reasons_list.append(reason)
    
    # Add custom reason if provided
    if custom_reason:
        decline_reasons_list.append(custom_reason)
    
    # Validate that at least one reason was provided
    if not decline_reasons_list:
        add_message(request, "At least one decline reason is required.", level='error')
        response = HttpResponse(status=400)
        return response
    
    # Free the assigned car instance (if any)
    if booking.car_instance:
        booking.car_instance.status = CarInstance.Status.AVAILABLE
        booking.car_instance.save(update_fields=['status'])

    # Clear shadow lock for advance bookings
    if booking.blocks_car_instance:
        booking.blocks_car_instance = None
        # We don't save yet, will save with other fields below
    
    # Free the assigned driver (if any)
    if booking.driver:
        try:
            booking.driver.status = Driver.Status.AVAILABLE
            booking.driver.save(update_fields=['status'])
        except Exception:
            pass
    
    # Update booking status and decline metadata
    booking.status = Booking.Status.DECLINED
    booking.decline_reasons = decline_reasons_list  # Save as JSON list
    booking.decline_reason = ", ".join(decline_reasons_list)  # Legacy field (comma-separated)
    booking.declined_by = request.user
    booking.declined_at = timezone.now()
    booking.save()
    
    add_message(request, f"Booking #{booking.pk} declined. Car instance freed if assigned.", level='error')
    
    # --- Customer notification: booking declined ---
    try:
        base = reverse('booking_list')
        # Redirect to history tab since declined bookings appear there
        link = f"{base}?tab=history"
        
        # Format reasons for notification message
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

    # Return HX-Trigger to refresh the booking list
    response = HttpResponse(status=204)
    response['HX-Trigger'] = json.dumps({'bookingListChanged': None})
    return response

@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
def decline_reason_modal(request, pk):
    """
    HTMX partial view to render the decline reason selection modal.
    """
    booking = get_object_or_404(Booking.objects.select_related('user', 'car'), pk=pk)
    
    # Predefined decline reasons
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

@require_POST
@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
@transaction.atomic
def start_rental(request, pk):
    """
    Staff: Mark a booking as 'In Use' when customer picks up the car.
    Requires that the booking has an assigned car_instance.
    Updates the CarInstance status to IN_USE.
    """
    booking = get_object_or_404(Booking.objects.select_related('car', 'car_instance'), pk=pk)

    # Ensure the booking is in the 'paid' state
    if booking.status != Booking.Status.PAID:
        return HttpResponse("Cannot mark as picked up: Booking is not in 'Paid' state.", status=400)
    
    # Validate that a car instance has been assigned
    if not booking.car_instance:
        return HttpResponse(f"Cannot start rental: No car instance assigned to Booking #{booking.pk}.", status=400)

    # Update the car instance status to 'IN_USE'
    booking.car_instance.status = CarInstance.Status.IN_USE
    booking.car_instance.save(update_fields=['status'])
    
    # Update booking status to IN_USE
    booking.status = Booking.Status.PAID
    booking.save(update_fields=['status', 'updated_at'])

    add_message(request, f"Booking #{booking.pk} marked as picked up. Car {booking.car_instance.plate_number} is now in use.", level='success')

    # --- Customer notification: rental started / picked up ---
    try:
        base = reverse('booking_list')
        link = f"{base}?tab=recent"

        Notification.objects.create(
            user=booking.user,
            audience=Notification.Audience.CUSTOMER,
            notification_type=Notification.NotificationType.PICKUP_TODAY,
            title=f"Booking #{booking.pk} picked up",
            message=f"Your booking #{booking.pk} is now in use. Drive safe!",
            link=link,
            related_booking_id=booking.pk,
            icon='fa-truck-moving',
            color='blue',
            priority=0,
        )
    except Exception:
        pass

    # Return the updated booking card HTML
    response = HttpResponse(status=204)
    response['HX-Trigger'] = json.dumps({'bookingListChanged': None})
    return response

@require_POST
@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
@transaction.atomic
def complete_rental(request, pk):
    """
    Complete a rental when customer returns the car.
    Sets the CarInstance status to AVAILABLE or MAINTENANCE based on action.
    """
    action = request.POST.get('action')
    booking = get_object_or_404(Booking.objects.select_related('car', 'car_instance'), pk=pk)
    
    # Validate that a car instance is assigned
    if not booking.car_instance:
        return HttpResponse(f"Cannot complete rental: No car instance assigned to Booking #{booking.pk}.", status=400)
    
    # Update booking status to COMPLETED
    booking.status = Booking.Status.COMPLETED
    booking.save(update_fields=['status', 'updated_at'])
    
    # --- NEW: Wake up any advance bookings waiting on this rental ---
    from bookings.services import AdvanceBookingService
    woken_bookings = AdvanceBookingService.wake_up_advance_booking(booking)
    if woken_bookings:
        logger.info(f"Woke up {len(woken_bookings)} advance booking(s) after completing booking #{booking.pk}")

    if action == 'ok':
        booking.car_instance.status = CarInstance.Status.AVAILABLE
        booking.car_instance.save(update_fields=['status'])
        add_message(request, f"Booking #{booking.pk} completed. Car {booking.car_instance.plate_number} is now available.", level='success')
        # --- Customer notification: booking completed (available) ---
        try:
            base = reverse('booking_list')
            link = f"{base}?tab=history"

            Notification.objects.create(
                user=booking.user,
                audience=Notification.Audience.CUSTOMER,
                notification_type=Notification.NotificationType.BOOKING_COMPLETED,
                title=f"Booking #{booking.pk} completed",
                message=f"Your booking #{booking.pk} has been completed. Thank you for using our service!",
                link=link,
                related_booking_id=booking.pk,
                icon='fa-check-double',
                color='green',
                priority=0,
            )
        except Exception:
            pass
    elif action == 'maintenance':
        booking.car_instance.status = CarInstance.Status.MAINTENANCE
        booking.car_instance.save(update_fields=['status'])
        add_message(request, f"Booking #{booking.pk} completed. Car {booking.car_instance.plate_number} sent for maintenance.", level='success')
        # --- Customer notification: booking completed (maintenance) ---
        try:
            base = reverse('booking_list')
            link = f"{base}?tab=history"

            Notification.objects.create(
                user=booking.user,
                audience=Notification.Audience.CUSTOMER,
                notification_type=Notification.NotificationType.BOOKING_COMPLETED,
                title=f"Booking #{booking.pk} completed",
                message=f"Your booking #{booking.pk} has been completed. The vehicle has been sent for maintenance.",
                link=link,
                related_booking_id=booking.pk,
                icon='fa-tools',
                color='orange',
                priority=0,
            )
        except Exception:
            pass
    else:
        return HttpResponse("Invalid action.", status=400)
    # Free assigned driver (if any) when rental completes
    try:
        from rentals.models import Driver
        if booking.driver:
            booking.driver.status = Driver.Status.AVAILABLE
            booking.driver.save(update_fields=['status'])
    except Exception:
        pass

    response = HttpResponse(status=204)
    response['HX-Trigger'] = json.dumps({'bookingListChanged': None})
    return response


@require_POST
@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
@transaction.atomic
def complete_booking_and_maintenance(request, pk):
    """
    Marks the booking as completed and the assigned CarInstance as under maintenance.
    """
    booking = get_object_or_404(Booking.objects.select_related('car_instance'), pk=pk)

    # Validate that a car instance is assigned
    if not booking.car_instance:
        return JsonResponse({'error': f'No car instance assigned to Booking #{booking.pk}.'}, status=400)
    
    # Ensure the booking status is 'paid' or 'in_use'
    if booking.status not in [Booking.Status.PAID]:
        return JsonResponse({'error': 'Invalid booking status. Must be PAID or IN_USE.'}, status=400)

    # Update booking status to COMPLETED
    booking.status = Booking.Status.COMPLETED
    booking.save(update_fields=['status', 'updated_at'])
    
    # --- NEW: Wake up any advance bookings waiting on this rental ---
    from bookings.services import AdvanceBookingService
    woken_bookings = AdvanceBookingService.wake_up_advance_booking(booking)
    if woken_bookings:
        logger.info(f"Woke up {len(woken_bookings)} advance booking(s) after completing booking #{booking.pk}")

    # Update car instance status to MAINTENANCE
    booking.car_instance.status = CarInstance.Status.MAINTENANCE
    booking.car_instance.save(update_fields=['status'])

    add_message(request, f"Booking #{booking.pk} completed. Car {booking.car_instance.plate_number} sent for maintenance.", level='success')
    # --- Customer notification: booking completed and sent to maintenance ---
    try:
        base = reverse('booking_list')
        link = f"{base}?tab=history"

        Notification.objects.create(
            user=booking.user,
            audience=Notification.Audience.CUSTOMER,
            notification_type=Notification.NotificationType.BOOKING_COMPLETED,
            title=f"Booking #{booking.pk} completed",
            message=f"Your booking #{booking.pk} has been completed and the vehicle is in maintenance.",
            link=link,
            related_booking_id=booking.pk,
            icon='fa-tools',
            color='orange',
            priority=0,
        )
    except Exception:
        pass

    # Free assigned driver (if any) when booking is completed
    try:
        from rentals.models import Driver
        if booking.driver:
            booking.driver.status = Driver.Status.AVAILABLE
            booking.driver.save(update_fields=['status'])
    except Exception:
        pass

    response = HttpResponse(status=204)
    response['HX-Trigger'] = json.dumps({'bookingListChanged': None})
    return response


@require_POST
@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
def mark_notification_read(request, notification_id):
    """
    Marks a notification as read and returns HX-Redirect header
    to navigate the user to the notification's link.
    """
    notification = get_object_or_404(Notification, id=notification_id, user=request.user)
    
    # Mark as read
    notification.is_read = True
    notification.save(update_fields=['is_read'])
    
    # Get the redirect URL from the notification
    redirect_url = notification.link if notification.link else '/admin_panel/adminBookings/'
    
    # Return empty response with HX-Redirect header
    response = HttpResponse(status=200)
    response['HX-Redirect'] = redirect_url
    
    return response


@require_POST
@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
def mark_all_notifications_read(request):
    """
    Marks all unread notifications for the current user as read.
    Returns updated notification count.
    """
    # Mark all unread notifications as read
    updated_count = Notification.objects.filter(
        user=request.user,
        is_read=False
    ).update(is_read=True)
    
    # Return success response
    # HTMX will refresh the dropdown automatically
    response = HttpResponse(status=200)
    response['HX-Trigger'] = json.dumps({'notificationsUpdated': None})
    
    return response


@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
def penalty_modal(request, booking_pk):
    booking = get_object_or_404(Booking, pk=booking_pk)
    
    # Predefined penalties
    predefined_penalties = {
        "Late Return Fee": "1000.00",
        "Minor Scratch": "2500.00",
        "Heavy Cleaning Required": "500.00",
        "Fuel Refill Charge": "1500.00",
    }
    
    context = {
        'booking': booking,
        'predefined_penalties': predefined_penalties,
    }
    return render(request, 'admin_panel/partials/_penalty_modal.html', context)

@require_POST
@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
@transaction.atomic
def add_penalty(request, booking_pk):
    booking = get_object_or_404(Booking, pk=booking_pk)
    
    total_penalty_amount = Decimal('0.00')

    # Get lists of names and amounts from the POST data.
    # Assumes the frontend sends lists with names like 'penalty_name[]' and 'penalty_amount[]'
    penalty_names = request.POST.getlist('penalty_name[]')
    penalty_amounts = request.POST.getlist('penalty_amount[]')

    # Clear any existing penalties for this booking to prevent duplicates
    booking.penalties.all().delete()

    for name, amount_str in zip(penalty_names, penalty_amounts):
        if name and amount_str:
            try:
                amount = Decimal(amount_str)
                if amount > 0:
                    Penalty.objects.create(booking=booking, name=name, amount=amount)
                    total_penalty_amount += amount
            except (ValueError, TypeError):
                # Handle cases where amount is not a valid decimal
                add_message(request, f"Invalid amount provided for penalty: {name}", level='error')
                # Returning a 400 error will stop the process
                return HttpResponse(status=400, content=f"Invalid amount for {name}")

    if total_penalty_amount > 0:
        booking.penalty_amount = total_penalty_amount
        booking.penalty_status = 'unpaid'
        booking.status = Booking.Status.PENALTY
        booking.save(update_fields=['penalty_amount', 'penalty_status', 'status', 'updated_at'])
        
        # --- NEW: "Stop Rental" Logic ---
        # Set CarInstance to MAINTENANCE (car is returned with issues)
        if booking.car_instance:
            booking.car_instance.status = CarInstance.Status.MAINTENANCE
            booking.car_instance.save(update_fields=['status', 'updated_at'])
            logger.info(f"Set CarInstance {booking.car_instance.plate_number} to MAINTENANCE due to penalty on booking #{booking.pk}")
        
        # Wake up any advance bookings waiting on this car
        from bookings.services import AdvanceBookingService
        woken_bookings = AdvanceBookingService.wake_up_advance_booking(booking)
        if woken_bookings:
            logger.info(f"Woke up {len(woken_bookings)} advance booking(s) after adding penalty to booking #{booking.pk}")
        
        # If a driver was assigned to this booking, free them up
        try:
            if booking.driver:
                booking.driver.status = Driver.Status.AVAILABLE
                booking.driver.save(update_fields=['status'])
        except Exception:
            # Be defensive: don't fail the whole operation if driver update fails
            pass
        add_message(request, f"Penalties totaling {total_penalty_amount} added to Booking #{booking.pk}.", level='success')
        # --- Customer notification: penalty added ---
        try:
            base = reverse('booking_list')
            link = f"{base}?tab=recent"

            Notification.objects.create(
                user=booking.user,
                audience=Notification.Audience.CUSTOMER,
                notification_type=Notification.NotificationType.PENALTY_ADDED,
                title=f"Penalty added to Booking #{booking.pk}",
                message=f"A penalty of {total_penalty_amount} has been added to your booking #{booking.pk}.",
                link=link,
                related_booking_id=booking.pk,
                icon='fa-exclamation-triangle',
                color='red',
                priority=1,
            )
        except Exception:
            pass
    else:
        # If for some reason no penalties were added, revert status if it was penalty before
        booking.penalty_amount = Decimal('0.00')
        booking.penalty_status = 'none'
        # We don't know the previous status, so we can't safely revert it.
        # For now, we assume if you open the modal, you intend to add a penalty.
        # Or we could fetch it from the log. For now, this is sufficient.
        booking.save(update_fields=['penalty_amount', 'penalty_status', 'updated_at'])
        add_message(request, "No penalties were added.", level='info')

    response = HttpResponse(status=204) # 204 No Content is a success signal to HTMX/JS
    response['HX-Trigger'] = json.dumps({'bookingListChanged': None})
    return response

@require_POST
@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
@transaction.atomic
def mark_penalty_paid(request, booking_pk):
    booking = get_object_or_404(Booking.objects.select_related('car_instance'), pk=booking_pk)
    
    if booking.status != Booking.Status.PENALTY:
        return HttpResponse("Booking does not have an outstanding penalty.", status=400)
    
    # Validate that a car instance is assigned
    if not booking.car_instance:
        return HttpResponse(f"Cannot complete penalty: No car instance assigned to Booking #{booking.pk}.", status=400)
    
    # Update booking status to COMPLETED (Financial Settlement Only)
    # NOTE: CarInstance is already in MAINTENANCE from add_penalty
    booking.status = Booking.Status.COMPLETED
    booking.penalty_status = 'paid'
    booking.save(update_fields=['status', 'penalty_status', 'updated_at'])
    
    add_message(request, f"Booking #{booking.pk} penalty paid and completed.", level='success')
    # --- Customer notification: penalty paid and booking completed ---
    try:
        base = reverse('booking_list')
        link = f"{base}?tab=recent"

        Notification.objects.create(
            user=booking.user,
            audience=Notification.Audience.CUSTOMER,
            notification_type=Notification.NotificationType.BOOKING_PAID,
            title=f"Penalty paid for Booking #{booking.pk}",
            message=f"Your penalty for booking #{booking.pk} has been marked as paid and the booking completed.",
            link=link,
            related_booking_id=booking.pk,
            icon='fa-dollar-sign',
            color='green',
            priority=0,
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
def mark_delinquent(request, booking_pk):
    booking = get_object_or_404(Booking.objects.select_related('user', 'car_instance'), pk=booking_pk)
    
    if booking.status != Booking.Status.PENALTY:
        return HttpResponse("Booking does not have an outstanding penalty.", status=400)
    
    # Validate that a car instance is assigned
    if not booking.car_instance:
        return HttpResponse(f"Cannot mark delinquent: No car instance assigned to Booking #{booking.pk}.", status=400)

    user = booking.user
    user.is_active = False
    user.save()
    
    # Close out the booking financially and operationally
    booking.status = Booking.Status.COMPLETED
    booking.penalty_status = 'paid' # Or a new 'waived' status if you add it later
    booking.save(update_fields=['status', 'penalty_status', 'updated_at'])
    
    # Set car instance to available (assuming car was returned but penalty unpaid)
    booking.car_instance.status = CarInstance.Status.AVAILABLE
    booking.car_instance.save(update_fields=['status'])
    
    add_message(request, f"User {user.username} has been marked as delinquent and their account deactivated. Booking #{booking.pk} closed. Car {booking.car_instance.plate_number} is now available.", level='error')
    # --- Customer notification: account marked delinquent ---
    try:
        base = reverse('booking_list')
        link = f"{base}?tab=recent"

        Notification.objects.create(
            user=booking.user,
            audience=Notification.Audience.CUSTOMER,
            notification_type=Notification.NotificationType.PAYMENT_FAILED,
            title=f"Account action on Booking #{booking.pk}",
            message=f"Your account has been marked delinquent and deactivated. Contact support if this is an error.",
            link=link,
            related_booking_id=booking.pk,
            icon='fa-user-slash',
            color='red',
            priority=2,
        )
    except Exception:
        pass

    response = HttpResponse(status=204)
    response['HX-Trigger'] = json.dumps({'notificationsUpdated': None})
    return response

# This helper view for messages doesn't need any changes.
def htmx_messages(request):
    return render(request, 'admin_panel/partials/_htmx_messages.html')


# ============================================================
# BOOKING EXTENSION FEATURE - STAFF VIEWS
# ============================================================

@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
def view_booking_extensions(request, booking_id):
    """
    HTMX partial to show extension history modal for staff.
    """
    booking = get_object_or_404(
        Booking.objects.prefetch_related('extensions'),
        pk=booking_id
    )
    
    extensions = booking.extensions.filter(
        status=BookingExtension.Status.PAID
    ).order_by('created_at')
    
    # Calculate totals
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
    """
    HTMX partial to show receipt modal for staff.
    No user ownership check - staff can view any booking receipt.
    """
    booking = get_object_or_404(
        Booking.objects.select_related('payment', 'car', 'user', 'user__profile')
                       .prefetch_related('extensions', 'penalties'),
        pk=booking_id
    )
    
    # Check if payment exists
    if not hasattr(booking, 'payment') or not booking.payment:
        add_message(request, "Receipt details are not available for this booking.", level='error')
        return HttpResponse("No payment found for this booking.", status=404)
    
    payment = booking.payment
    
    # Calculate extension totals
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