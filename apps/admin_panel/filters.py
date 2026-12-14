"""
Filters and query filtering helpers for the admin_panel app.
"""

from datetime import date, datetime, time, timedelta
from typing import Any

from django.db.models import Count, Q, QuerySet
from django.utils import timezone

from apps.bookings.models import Booking
from apps.rentals.models import CarInstance
from apps.users.models import Profile


def day_bounds(target_date: date) -> tuple[datetime, datetime]:
    """Return timezone-aware half-open [start, end) datetime bounds for a calendar date."""
    tz = timezone.get_current_timezone()
    start = timezone.make_aware(datetime.combine(target_date, time.min), tz)
    end = timezone.make_aware(
        datetime.combine(target_date + timedelta(days=1), time.min), tz
    )
    return start, end


def month_date_bounds(year: int, month: int) -> tuple[date, date]:
    """Return half-open [first_day, next_month_first_day) date bounds for a month."""
    start = date(year, month, 1)
    end = date(year + 1, 1, 1) if month == 12 else date(year, month + 1, 1)
    return start, end


def month_bounds(year: int, month: int) -> tuple[datetime, datetime]:
    """Return timezone-aware half-open [start, end) datetime bounds for a month."""
    start_d, end_d = month_date_bounds(year, month)
    tz = timezone.get_current_timezone()
    return (
        timezone.make_aware(datetime.combine(start_d, time.min), tz),
        timezone.make_aware(datetime.combine(end_d, time.min), tz),
    )


def year_bounds(year: int) -> tuple[datetime, datetime]:
    """Return timezone-aware half-open [start, end) datetime bounds for a year."""
    tz = timezone.get_current_timezone()
    return (
        timezone.make_aware(datetime.combine(date(year, 1, 1), time.min), tz),
        timezone.make_aware(datetime.combine(date(year + 1, 1, 1), time.min), tz),
    )


def apply_common_booking_filters(
    queryset: QuerySet,
    *,
    profile_status: str | None = None,
    service_type: str | None = None,
    search_query: str = "",
) -> QuerySet:
    """Apply profile status, service type, and text search filters to a booking queryset."""
    if profile_status:
        queryset = queryset.filter(user__profile__status=profile_status)

    if service_type:
        queryset = queryset.filter(with_driver=(service_type == "with_driver"))

    if search_query:
        queryset = queryset.filter(
            Q(user__username__icontains=search_query)
            | Q(user__first_name__icontains=search_query)
            | Q(user__last_name__icontains=search_query)
            | Q(car__name__icontains=search_query)
            | Q(id__icontains=search_query)
        )

    return queryset


def _apply_date_period_filter(
    queryset: QuerySet,
    period: str | None,
    today: date,
    prefix: str,
) -> QuerySet:
    """Filter queryset by a datetime field period (today, week, month) using sargable ranges."""
    if not period:
        return queryset
    if period == "today":
        start, end = day_bounds(today)
        return queryset.filter(**{f"{prefix}__gte": start, f"{prefix}__lt": end})
    if period == "week":
        start_of_week = today - timedelta(days=today.weekday())
        start, _ = day_bounds(start_of_week)
        return queryset.filter(**{f"{prefix}__gte": start})
    if period == "month":
        start, end = month_bounds(today.year, today.month)
        return queryset.filter(**{f"{prefix}__gte": start, f"{prefix}__lt": end})
    return queryset


def apply_created_period_filter(
    queryset: QuerySet, period: str | None, today: date
) -> QuerySet:
    """Filter queryset by created_at date period (today, week, month)."""
    return _apply_date_period_filter(queryset, period, today, "created_at")


def apply_updated_period_filter(
    queryset: QuerySet, period: str | None, today: date
) -> QuerySet:
    """Filter queryset by updated_at date period (today, week, month)."""
    return _apply_date_period_filter(queryset, period, today, "updated_at")


def apply_scheduled_period_filter(
    queryset: QuerySet,
    period: str | None,
    today: date,
    field_name: str,
) -> QuerySet:
    """Filter queryset by scheduled date field period (today, week, month)."""
    if not period:
        return queryset
    if period == "today":
        return queryset.filter(**{field_name: today})
    if period == "week":
        start_of_week = today - timedelta(days=today.weekday())
        end_of_week = start_of_week + timedelta(days=6)
        return queryset.filter(
            **{
                f"{field_name}__gte": start_of_week,
                f"{field_name}__lte": end_of_week,
            }
        )
    if period == "month":
        start_d, end_d = month_date_bounds(today.year, today.month)
        return queryset.filter(
            **{
                f"{field_name}__gte": start_d,
                f"{field_name}__lt": end_d,
            }
        )
    return queryset


def apply_admin_car_filters(
    queryset: QuerySet,
    instance_status: str,
    *,
    search_query: str = "",
    brand: str = "",
    category: str = "",
    fuel_type: str = "",
    transmission: str = "",
) -> QuerySet:
    """Apply filtering criteria for admin car catalog."""
    queryset = (
        queryset.filter(instances__status=instance_status)
        .distinct()
        .annotate(
            total_instances_count=Count("instances", distinct=True),
            available_instances_count=Count(
                "instances",
                filter=Q(instances__status=CarInstance.Status.AVAILABLE),
                distinct=True,
            ),
            booked_instances_count=Count(
                "instances",
                filter=Q(instances__status=CarInstance.Status.BOOKED),
                distinct=True,
            ),
            in_use_instances_count=Count(
                "instances",
                filter=Q(instances__status=CarInstance.Status.IN_USE),
                distinct=True,
            ),
            maintenance_instances_count=Count(
                "instances",
                filter=Q(instances__status=CarInstance.Status.MAINTENANCE),
                distinct=True,
            ),
        )
        .prefetch_related("instances")
        .order_by("brand", "name")
    )
    if search_query:
        queryset = queryset.filter(
            Q(name__icontains=search_query) | Q(brand__icontains=search_query)
        )
    if brand:
        queryset = queryset.filter(brand=brand)
    if category:
        queryset = queryset.filter(category=category)
    if fuel_type:
        queryset = queryset.filter(fuel_type=fuel_type)
    if transmission:
        queryset = queryset.filter(transmission=transmission)
    return queryset


def apply_report_filters(queryset: QuerySet, filters: dict[str, Any]) -> QuerySet:
    """Apply reporting filters to bookings queryset."""
    status_filter = filters.get("status_filter", "all")
    if status_filter == "completed":
        queryset = queryset.filter(status=Booking.Status.COMPLETED)
    elif status_filter == "paid":
        queryset = queryset.filter(status=Booking.Status.PAID)
    elif status_filter == "penalty":
        queryset = queryset.filter(status=Booking.Status.PENALTY)
    else:
        queryset = queryset.filter(
            status__in=[
                Booking.Status.PAID,
                Booking.Status.COMPLETED,
                Booking.Status.PENALTY,
            ]
        )

    now = timezone.localtime(timezone.now())
    start_date = filters.get("start_date")
    end_date = filters.get("end_date")
    date_range = filters.get("date_range", "all")

    if start_date or end_date:
        if start_date:
            range_start, _ = day_bounds(start_date)
            queryset = queryset.filter(created_at__gte=range_start)
        if end_date:
            _, range_end = day_bounds(end_date)
            queryset = queryset.filter(created_at__lt=range_end)
    elif date_range == "today":
        start, end = day_bounds(now.date())
        queryset = queryset.filter(created_at__gte=start, created_at__lt=end)
    elif date_range == "week":
        week_start, _ = day_bounds(now.date() - timedelta(days=now.weekday()))
        queryset = queryset.filter(created_at__gte=week_start)
    elif date_range == "month":
        start, end = month_bounds(now.year, now.month)
        queryset = queryset.filter(created_at__gte=start, created_at__lt=end)
    elif date_range == "year":
        start, end = year_bounds(now.year)
        queryset = queryset.filter(created_at__gte=start, created_at__lt=end)

    service_type = filters.get("service_type", "all")
    if service_type == "self_drive":
        queryset = queryset.filter(with_driver=False)
    elif service_type == "with_driver":
        queryset = queryset.filter(with_driver=True)

    car_category = filters.get("car_category", "all")
    if car_category != "all":
        queryset = queryset.filter(car__category=car_category)

    has_penalty = filters.get("has_penalty", "all")
    if has_penalty == "yes":
        queryset = queryset.filter(penalties__isnull=False).distinct()
    elif has_penalty == "no":
        queryset = queryset.filter(penalties__isnull=True)

    search_query = filters.get("search_query", "")
    if search_query:
        queryset = queryset.filter(
            Q(id__icontains=search_query)
            | Q(user__first_name__icontains=search_query)
            | Q(user__last_name__icontains=search_query)
            | Q(user__username__icontains=search_query)
            | Q(car__name__icontains=search_query)
        )

    return queryset


class AdminBookingFilter:
    """Helper for building and applying booking tab filters in admin panel."""

    COMMON_FILTERS = {
        "profile_status": [
            (Profile.Status.VERIFIED, "Verified"),
            (Profile.Status.UNVERIFIED, "Unverified"),
        ],
        "service_type": [
            ("with_driver", "With Driver"),
            ("self_drive", "Self-Drive"),
        ],
    }

    STANDARD_DATE_RANGES = [
        ("today", "Today"),
        ("week", "This Week"),
        ("month", "This Month"),
    ]

    @classmethod
    def filter_tab(
        cls,
        queryset: QuerySet,
        tab: str,
        params: Any,
        today: date,
    ) -> tuple[QuerySet, dict[str, Any], dict[str, Any], list[str]]:
        """
        Processes tab filtering, returning (filtered_qs, available_filters, selected_filters, order_by).
        """
        search_query = params.get("search", "")
        selected_profile_status = params.get("profile_status")
        selected_service_type = params.get("service_type")

        if tab == "bookings":
            available_filters = {
                "status": [
                    (Booking.Status.PENDING, "Pending"),
                    (Booking.Status.APPROVED, "Approved"),
                    (Booking.Status.DECLINED, "Declined"),
                    (Booking.Status.CANCELED, "Canceled"),
                ],
                "date_range": [
                    ("today", "Created Today"),
                    ("week", "Created This Week"),
                    ("month", "Created This Month"),
                ],
                **cls.COMMON_FILTERS,
            }
            is_filtering = params.get("filter_form_submitted")
            default_status = Booking.Status.PENDING if not is_filtering else None
            default_date_range = "month" if not is_filtering else None

            selected_status = params.get("status", default_status)
            selected_date_range = params.get("date_range", default_date_range)

            if selected_status:
                queryset = queryset.filter(status=selected_status)
            queryset = apply_created_period_filter(queryset, selected_date_range, today)
            order_by = ["-created_at"]

            selected_filters = {
                "status": selected_status,
                "date_range": selected_date_range,
                "profile_status": selected_profile_status,
                "service_type": selected_service_type,
                "search": search_query,
            }

        elif tab == "pickups":
            queryset = queryset.filter(
                status=Booking.Status.PAID,
                car_instance__isnull=False,
                car_instance__status=CarInstance.Status.BOOKED,
            )
            available_filters = {
                "date_range": cls.STANDARD_DATE_RANGES,
                **cls.COMMON_FILTERS,
            }
            from_calendar = params.get("from_calendar") == "true"
            selected_date_range = (
                params.get("date_range") if not from_calendar else None
            )
            queryset = apply_scheduled_period_filter(
                queryset, selected_date_range, today, "pickup_date"
            )
            order_by = ["-pickup_date", "-pickup_time"]
            selected_filters = {
                "date_range": selected_date_range,
                "profile_status": selected_profile_status,
                "service_type": selected_service_type,
                "search": search_query,
            }

        elif tab == "returns":
            queryset = queryset.filter(
                status=Booking.Status.PAID,
                car_instance__isnull=False,
                car_instance__status=CarInstance.Status.IN_USE,
            )
            available_filters = {
                "date_range": cls.STANDARD_DATE_RANGES,
                **cls.COMMON_FILTERS,
            }
            from_calendar = params.get("from_calendar") == "true"
            selected_date_range = (
                params.get("date_range") if not from_calendar else None
            )
            queryset = apply_scheduled_period_filter(
                queryset, selected_date_range, today, "return_date"
            )
            order_by = ["-return_date"]
            selected_filters = {
                "date_range": selected_date_range,
                "profile_status": selected_profile_status,
                "service_type": selected_service_type,
                "search": search_query,
            }

        elif tab == "completed":
            queryset = queryset.filter(status=Booking.Status.COMPLETED)
            available_filters = {
                "date_range": cls.STANDARD_DATE_RANGES,
                **cls.COMMON_FILTERS,
            }
            selected_date_range = params.get("date_range")
            queryset = apply_created_period_filter(queryset, selected_date_range, today)
            order_by = ["-created_at"]
            selected_filters = {
                "date_range": selected_date_range,
                "profile_status": selected_profile_status,
                "service_type": selected_service_type,
                "search": search_query,
            }

        elif tab == "penalty":
            queryset = queryset.filter(status=Booking.Status.PENALTY).prefetch_related(
                "penalties"
            )
            available_filters = {
                "date_range": cls.STANDARD_DATE_RANGES,
                **cls.COMMON_FILTERS,
            }
            selected_date_range = params.get("date_range")
            queryset = apply_updated_period_filter(queryset, selected_date_range, today)
            order_by = ["-updated_at"]
            selected_filters = {
                "date_range": selected_date_range,
                "profile_status": selected_profile_status,
                "service_type": selected_service_type,
                "search": search_query,
            }

        elif tab == "advance":
            queryset = queryset.filter(
                status=Booking.Status.PENDING_CONFIRMATION
            ).select_related("blocks_car_instance", "conflicting_with_active_booking")
            available_filters = {
                "date_range": [
                    ("week", "Pickup This Week"),
                    ("month", "Pickup This Month"),
                ],
                **cls.COMMON_FILTERS,
            }
            selected_date_range = params.get("date_range")
            queryset = apply_scheduled_period_filter(
                queryset, selected_date_range, today, "pickup_date"
            )
            order_by = ["pickup_date", "created_at"]
            selected_filters = {
                "date_range": selected_date_range,
                "profile_status": selected_profile_status,
                "service_type": selected_service_type,
                "search": search_query,
            }

        else:
            available_filters = {}
            selected_filters = {}
            order_by = ["-created_at"]

        queryset = apply_common_booking_filters(
            queryset,
            profile_status=selected_profile_status,
            service_type=selected_service_type,
            search_query=search_query,
        )

        return queryset, available_filters, selected_filters, order_by
