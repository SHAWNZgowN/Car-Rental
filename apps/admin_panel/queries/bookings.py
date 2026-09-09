from datetime import timedelta

from django.contrib.auth.models import User
from django.db.models import Count, Q

from apps.bookings.models import Booking, BookingExtension


def get_admin_booking_queryset():
    return Booking.objects.select_related(
        "user",
        "car",
        "car_instance",
        "user__profile",
    ).annotate(
        extension_count=Count(
            "extensions",
            filter=Q(extensions__status=BookingExtension.Status.PAID),
        )
    )


def apply_common_booking_filters(
    queryset,
    *,
    profile_status=None,
    service_type=None,
    search_query="",
):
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


def apply_created_period_filter(queryset, period, today):
    if not period:
        return queryset
    if period == "today":
        return queryset.filter(created_at__date=today)
    if period == "week":
        start_of_week = today - timedelta(days=today.weekday())
        return queryset.filter(created_at__date__gte=start_of_week)
    if period == "month":
        return queryset.filter(
            created_at__year=today.year, created_at__month=today.month
        )
    return queryset


def apply_updated_period_filter(queryset, period, today):
    if not period:
        return queryset
    if period == "today":
        return queryset.filter(updated_at__date=today)
    if period == "week":
        start_of_week = today - timedelta(days=today.weekday())
        return queryset.filter(updated_at__date__gte=start_of_week)
    if period == "month":
        return queryset.filter(
            updated_at__year=today.year, updated_at__month=today.month
        )
    return queryset


def apply_scheduled_period_filter(queryset, period, today, field_name):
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


def get_accounts_users_queryset():
    return (
        User.objects.filter(profile__isnull=False)
        .select_related("profile")
        .order_by("username")
    )


def get_booking_detail_queryset():
    return Booking.objects.select_related(
        "user",
        "car",
        "car_instance",
        "user__profile",
        "pickup_location",
        "payment",
    )
