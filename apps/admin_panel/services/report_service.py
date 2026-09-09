"""
Report Service Module

Centralized business logic for report filtering and data retrieval.
Eliminates code duplication across reports_panel, export_bookings_xlsx, and print_report_view.
"""

from datetime import datetime

from apps.bookings.models import Booking

__all__ = [
    "build_filter_context",
    "build_filter_description",
    "get_filtered_bookings_queryset",
    "parse_report_filters",
]


def get_filtered_bookings_queryset(filters):
    """Retrieve filtered bookings for reports using BookingQuerySet."""
    return Booking.objects.for_reports(filters)


def parse_report_filters(request):
    """
    Parse filter parameters from request.

    Returns:
        dict: Dictionary containing all parsed filter values
    """
    filters = {
        "status_filter": request.GET.get("status", "all"),
        "date_range": request.GET.get("date_range", "all"),
        "start_date_str": request.GET.get("start_date", "").strip(),
        "end_date_str": request.GET.get("end_date", "").strip(),
        "service_type": request.GET.get("service_type", "all"),
        "car_category": request.GET.get("car_category", "all"),
        "has_penalty": request.GET.get("has_penalty", "all"),
        "search_query": request.GET.get("search", "").strip(),
    }

    # Parse custom date range
    filters["start_date"] = None
    filters["end_date"] = None

    try:
        if filters["start_date_str"]:
            filters["start_date"] = datetime.strptime(
                filters["start_date_str"], "%Y-%m-%d"
            ).date()
    except ValueError:
        pass

    try:
        if filters["end_date_str"]:
            filters["end_date"] = datetime.strptime(
                filters["end_date_str"], "%Y-%m-%d"
            ).date()
    except ValueError:
        pass

    return filters


def build_filter_context(filters):
    """
    Build a context dict for templates containing current filter values.

    Args:
        filters: Dictionary from parse_report_filters()

    Returns:
        dict: Filter context for templates
    """
    return {
        "status": filters.get("status_filter", "all"),
        "date_range": filters.get("date_range", "all"),
        "start_date": filters.get("start_date_str", ""),
        "end_date": filters.get("end_date_str", ""),
        "service_type": filters.get("service_type", "all"),
        "car_category": filters.get("car_category", "all"),
        "has_penalty": filters.get("has_penalty", "all"),
        "search": filters.get("search_query", ""),
    }


def build_filter_description(filters):
    """
    Build a human-readable description of active filters.

    Args:
        filters: Dictionary from parse_report_filters()

    Returns:
        str: Human-readable filter description
    """
    filter_parts = []

    status_filter = filters.get("status_filter", "all")
    if status_filter != "all":
        filter_parts.append(status_filter.title())

    date_range = filters.get("date_range", "all")
    start_date = filters.get("start_date")
    end_date = filters.get("end_date")
    start_date_str = filters.get("start_date_str", "")
    end_date_str = filters.get("end_date_str", "")

    if date_range == "today":
        filter_parts.append("Today")
    elif date_range == "week":
        filter_parts.append("This Week")
    elif date_range == "month":
        filter_parts.append("This Month")
    elif date_range == "year":
        filter_parts.append("This Year")
    elif start_date or end_date:
        if start_date and end_date:
            filter_parts.append(f"{start_date_str} to {end_date_str}")
        elif start_date:
            filter_parts.append(f"From {start_date_str}")
        else:
            filter_parts.append(f"Until {end_date_str}")

    return ", ".join(filter_parts) if filter_parts else "All Time"
