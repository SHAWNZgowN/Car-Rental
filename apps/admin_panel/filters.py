"""
Filters and query filtering helpers for the admin_panel app.
"""

from datetime import date, timedelta
from typing import Any

from django.db.models import Q, QuerySet
from django.utils import timezone

from apps.bookings.models import Booking
from apps.rentals.models import CarInstance
from apps.users.models import Profile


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
    """Filter queryset by a date field period (today, week, month)."""
    if not period:
        return queryset
    if period == "today":
        return queryset.filter(**{f"{prefix}__date": today})
    if period == "week":
        start_of_week = today - timedelta(days=today.weekday())
        return queryset.filter(**{f"{prefix}__date__gte": start_of_week})
    if period == "month":
        return queryset.filter(
            **{f"{prefix}__year": today.year, f"{prefix}__month": today.month}
        )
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
        return queryset.filter(
            **{
                f"{field_name}__year": today.year,
                f"{field_name}__month": today.month,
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
        if start_date and end_date:
            queryset = queryset.filter(
                created_at__date__gte=start_date,
                created_at__date__lte=end_date,
            )
        elif start_date:
            queryset = queryset.filter(created_at__date__gte=start_date)
        elif end_date:
            queryset = queryset.filter(created_at__date__lte=end_date)
    elif date_range == "today":
        queryset = queryset.filter(created_at__date=now.date())
    elif date_range == "week":
        week_start = (now - timedelta(days=now.weekday())).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        queryset = queryset.filter(created_at__gte=week_start)
    elif date_range == "month":
        queryset = queryset.filter(
            created_at__year=now.year, created_at__month=now.month
        )
    elif date_range == "year":
        queryset = queryset.filter(created_at__year=now.year)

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
