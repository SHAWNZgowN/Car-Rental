"""
Filters and query filtering helpers for the bookings app.
"""

from collections.abc import Iterable
from typing import Any

from django.db.models import Q, QuerySet

from apps.bookings.models import Booking

TAB_STATUS_CONFIG = {
    "recent": (
        [
            Booking.Status.PENDING,
            Booking.Status.APPROVED,
            Booking.Status.PAID,
            Booking.Status.PENALTY,
        ],
        ("pickup_date", "created_at"),
    ),
    "advance": (
        [
            Booking.Status.PENDING_CONFIRMATION,
        ],
        ("pickup_date", "created_at"),
    ),
    "history": (
        [
            Booking.Status.DECLINED,
            Booking.Status.COMPLETED,
            Booking.Status.CANCELED,
        ],
        ("-updated_at", "-created_at"),
    ),
}


def apply_booking_filters(
    queryset: QuerySet,
    *,
    tab: str | None = None,
    status: str | None = None,
    statuses: Iterable[str] | None = None,
    search_query: str | None = None,
    pickup_date_from: Any | None = None,
    pickup_date_to: Any | None = None,
    return_date_from: Any | None = None,
    return_date_to: Any | None = None,
    user: Any | None = None,
) -> QuerySet:
    """
    Apply filtering and ordering criteria to a Booking queryset.
    """
    if tab:
        tab_key = tab.lower()
        if tab_key in TAB_STATUS_CONFIG:
            tab_statuses, tab_ordering = TAB_STATUS_CONFIG[tab_key]
            queryset = queryset.filter(status__in=tab_statuses).order_by(*tab_ordering)

    if status:
        queryset = queryset.filter(status=status)

    if statuses:
        queryset = queryset.filter(status__in=statuses)

    if user is not None:
        queryset = queryset.filter(user=user)

    if pickup_date_from:
        queryset = queryset.filter(pickup_date__gte=pickup_date_from)
    if pickup_date_to:
        queryset = queryset.filter(pickup_date__lte=pickup_date_to)
    if return_date_from:
        queryset = queryset.filter(return_date__gte=return_date_from)
    if return_date_to:
        queryset = queryset.filter(return_date__lte=return_date_to)

    if search_query:
        query_text = str(search_query).strip()
        search_filter = (
            Q(user__first_name__icontains=query_text)
            | Q(user__last_name__icontains=query_text)
            | Q(user__username__icontains=query_text)
            | Q(guest_name__icontains=query_text)
            | Q(user__email__icontains=query_text)
            | Q(car__name__icontains=query_text)
            | Q(car__brand__icontains=query_text)
            | Q(car_instance__plate_number__icontains=query_text)
        )
        if query_text.isdigit():
            search_filter |= Q(id=int(query_text))

        queryset = queryset.filter(search_filter)

    return queryset


class BookingFilter:
    """Filter helper class for booking queries."""

    @staticmethod
    def apply(queryset: QuerySet, **kwargs: Any) -> QuerySet:
        """Apply arbitrary booking filter parameters."""
        return apply_booking_filters(queryset, **kwargs)

    @staticmethod
    def filter_by_tab(queryset: QuerySet, tab: str = "recent") -> QuerySet:
        """Filter bookings by predefined dashboard tabs."""
        return apply_booking_filters(queryset, tab=tab)

    @staticmethod
    def filter_by_status(queryset: QuerySet, status: str) -> QuerySet:
        """Filter bookings by a specific status string."""
        return apply_booking_filters(queryset, status=status)

    @staticmethod
    def filter_by_date_range(
        queryset: QuerySet,
        pickup_date_from: Any | None = None,
        pickup_date_to: Any | None = None,
        return_date_from: Any | None = None,
        return_date_to: Any | None = None,
    ) -> QuerySet:
        """Filter bookings by pickup and return date boundaries."""
        return apply_booking_filters(
            queryset,
            pickup_date_from=pickup_date_from,
            pickup_date_to=pickup_date_to,
            return_date_from=return_date_from,
            return_date_to=return_date_to,
        )

    @staticmethod
    def filter_by_search(queryset: QuerySet, search_query: str) -> QuerySet:
        """Search bookings across customer, car, plate, and id fields."""
        return apply_booking_filters(queryset, search_query=search_query)
