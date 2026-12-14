"""
Admin Panel Reports Views

Handles report dashboard, revenue data, and reports panel.
"""

from decimal import Decimal

from django.contrib.auth.decorators import login_required, user_passes_test
from django.core.paginator import Paginator
from django.db.models import Case, Count, DecimalField, F, Q, Sum, Value, When
from django.db.models.functions import ExtractMonth, ExtractYear
from django.http import JsonResponse
from django.shortcuts import render
from django.utils import timezone

from apps.admin_panel.filters import month_bounds, year_bounds
from apps.admin_panel.permissions import in_staff_group, staff_required
from apps.admin_panel.services.report_service import (
    build_filter_context,
    build_filter_description,
    get_filtered_bookings_queryset,
    parse_report_filters,
)
from apps.bookings.models import Booking
from apps.rentals.models import Car


def _paid_revenue_expression():
    """Sum grand_total plus penalty_amount only when the penalty is actually paid."""
    return F("grand_total") + Case(
        When(penalty_status="paid", then=F("penalty_amount")),
        default=Value(Decimal("0.00")),
        output_field=DecimalField(max_digits=12, decimal_places=2),
    )


def _payment_status_safe(b):
    """Helper to safely get payment status from booking."""
    p = getattr(b, "payment", None)
    return getattr(p, "status", "")


@login_required(login_url="staff_login")
@user_passes_test(in_staff_group, login_url="staff_login")
def adminReport(request):
    """Main admin report dashboard with stats."""
    today = timezone.localdate()
    current_year = today.year
    current_month = today.month

    # Sales filter: PAID, COMPLETED, or PENALTY with penalty_status='paid'
    sales_filter = Q(status__in=["paid", "completed"]) | Q(
        status="penalty", penalty_status="paid"
    )
    revenue_expr = _paid_revenue_expression()

    year_start, year_end = year_bounds(current_year)
    month_start, month_end = month_bounds(current_year, current_month)

    kpis = Booking.objects.aggregate(
        total_sales_year=Sum(
            revenue_expr,
            filter=sales_filter
            & Q(created_at__gte=year_start, created_at__lt=year_end),
        ),
        total_sales_month=Sum(
            revenue_expr,
            filter=sales_filter
            & Q(created_at__gte=month_start, created_at__lt=month_end),
        ),
        total_bookings=Count("id", filter=Q(status=Booking.Status.PENDING)),
        pickups_count=Count(
            "id",
            filter=Q(status=Booking.Status.PAID, car_instance__status="booked"),
        ),
        returns_count=Count(
            "id",
            filter=Q(status=Booking.Status.PAID, car_instance__status="in_use"),
        ),
        penalty_count=Count("id", filter=Q(status=Booking.Status.PENALTY)),
    )

    total_sales_year = kpis["total_sales_year"] or 0
    total_sales_month = kpis["total_sales_month"] or 0
    total_bookings = kpis["total_bookings"] or 0
    pickups_count = kpis["pickups_count"] or 0
    returns_count = kpis["returns_count"] or 0
    penalty_count = kpis["penalty_count"] or 0

    # Report table bookings - optimized with select_related
    bookings = Booking.objects.select_related("user", "car", "car_instance").order_by(
        "-created_at"
    )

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


@staff_required
def revenue_data(request):
    """API endpoint for revenue chart data."""
    sales_filter = Q(status__in=["paid", "completed"]) | Q(
        status="penalty", penalty_status="paid"
    )
    revenue_expr = _paid_revenue_expression()

    try:
        selected_year = int(request.GET.get("year") or timezone.localdate().year)
    except ValueError:
        selected_year = timezone.localdate().year

    year_start, year_end = year_bounds(selected_year)
    # Monthly data scoped to a single year
    monthly_qs = (
        Booking.objects.filter(
            sales_filter,
            created_at__gte=year_start,
            created_at__lt=year_end,
        )
        .annotate(month=ExtractMonth("created_at"))
        .values("month")
        .annotate(total=Sum(revenue_expr))
        .order_by("month")
    )
    monthly_data = [0] * 12
    for m in monthly_qs:
        monthly_data[m["month"] - 1] = float(m["total"])

    # Yearly data
    yearly_qs = (
        Booking.objects.filter(sales_filter)
        .annotate(year=ExtractYear("created_at"))
        .values("year")
        .annotate(total=Sum(revenue_expr))
        .order_by("year")
    )
    yearly_data = [{"year": y["year"], "total": float(y["total"])} for y in yearly_qs]

    return JsonResponse(
        {
            "year": selected_year,
            "monthly": monthly_data,
            "yearly": yearly_data,
        }
    )


@staff_required
def revenue_panel(request):
    """Render revenue panel partial."""
    return render(request, "admin_panel/partials/_revenue_panel.html")


@staff_required
def reports_panel(request):
    """
    Enhanced reports panel with filtering, search, and pagination.
    Uses shared report_service for filtering logic.
    """
    # Parse filters using shared service
    filters = parse_report_filters(request)

    # Get filtered queryset
    bookings = get_filtered_bookings_queryset(filters)

    # Pagination
    paginator = Paginator(bookings, 20)
    page_number = request.GET.get("page", 1)
    page_obj = paginator.get_page(page_number)

    # Get car categories for filter dropdown
    car_categories = Car.Category.choices

    context = {
        "bookings": page_obj,
        "page_obj": page_obj,
        "car_categories": car_categories,
        "filters": build_filter_context(filters),
    }
    return render(request, "admin_panel/partials/_reports_panel.html", context)


@login_required(login_url="staff_login")
@user_passes_test(in_staff_group, login_url="staff_login")
def print_report_view(request):
    """
    Print-optimized report view that renders all filtered bookings (no pagination)
    as a professional A4 document ready for printing.
    Uses shared report_service for filtering logic.
    """
    # Parse filters using shared service
    filters = parse_report_filters(request)

    # Get filtered queryset
    bookings = get_filtered_bookings_queryset(filters)

    # Calculate totals for summary
    bookings_list = list(bookings)
    total_records = len(bookings_list)
    total_grand_total = sum(b.grand_total or 0 for b in bookings_list)
    total_penalties = sum(
        (b.penalty_total if b.penalty_total is not None else b.penalty_amount)
        or Decimal("0.00")
        for b in bookings_list
        if b.penalty_status == "paid"
    )
    combined_total = total_grand_total + total_penalties

    context = {
        "bookings": bookings_list,
        "total_records": total_records,
        "total_grand_total": total_grand_total,
        "total_penalties": total_penalties,
        "combined_total": combined_total,
        "generated_at": timezone.now(),
        "filter_description": build_filter_description(filters),
        "filters": build_filter_context(filters),
    }
    return render(request, "admin_panel/partials/_print_report.html", context)
