"""
Filters and query filtering helpers for the users app.
"""

from django.db.models import Q, QuerySet


def apply_profile_filters(
    queryset: QuerySet,
    *,
    status: str | None = None,
    search_query: str | None = None,
) -> QuerySet:
    """
    Apply filter parameters to a Profile queryset.
    """
    if status:
        queryset = queryset.filter(status=status)
    if search_query:
        if hasattr(queryset, "search"):
            queryset = queryset.search(search_query)
        else:
            queryset = queryset.filter(
                Q(user__username__icontains=search_query)
                | Q(user__first_name__icontains=search_query)
                | Q(user__last_name__icontains=search_query)
                | Q(user__email__icontains=search_query)
                | Q(phone__icontains=search_query)
                | Q(fb_username__icontains=search_query)
            )
    return queryset


class ProfileFilter:
    """Filter helper class for Profile queries."""

    @staticmethod
    def apply(
        queryset: QuerySet,
        *,
        status: str | None = None,
        search_query: str | None = None,
    ) -> QuerySet:
        return apply_profile_filters(queryset, status=status, search_query=search_query)


def apply_user_filters(
    queryset: QuerySet,
    *,
    is_active: bool | None = None,
    is_staff: bool | None = None,
    search_query: str | None = None,
) -> QuerySet:
    """
    Apply filter parameters to a User queryset.
    """
    if is_active is not None:
        queryset = queryset.filter(is_active=is_active)
    if is_staff is not None:
        queryset = queryset.filter(is_staff=is_staff)
    if search_query:
        queryset = queryset.filter(
            Q(username__icontains=search_query)
            | Q(first_name__icontains=search_query)
            | Q(last_name__icontains=search_query)
            | Q(email__icontains=search_query)
        )
    return queryset


class UserFilter:
    """Filter helper class for User queries."""

    @staticmethod
    def apply(
        queryset: QuerySet,
        *,
        is_active: bool | None = None,
        is_staff: bool | None = None,
        search_query: str | None = None,
    ) -> QuerySet:
        return apply_user_filters(
            queryset,
            is_active=is_active,
            is_staff=is_staff,
            search_query=search_query,
        )
