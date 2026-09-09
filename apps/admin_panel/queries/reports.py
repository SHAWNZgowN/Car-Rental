from datetime import timedelta

from django.db.models import Q, Sum
from django.utils import timezone

from apps.bookings.models import Booking


def get_filtered_bookings_queryset(filters):
    bookings = (
        Booking.objects.select_related("user", "user__profile", "car", "payment")
        .prefetch_related("penalties")
        .annotate(penalty_total=Sum("penalties__amount"))
        .order_by("-created_at")
    )

    status_filter = filters.get("status_filter", "all")
    if status_filter == "all":
        bookings = bookings.filter(
            status__in=[
                Booking.Status.PAID,
                Booking.Status.COMPLETED,
                Booking.Status.PENALTY,
            ]
        )
    elif status_filter == "completed":
        bookings = bookings.filter(status=Booking.Status.COMPLETED)
    elif status_filter == "paid":
        bookings = bookings.filter(status=Booking.Status.PAID)
    elif status_filter == "penalty":
        bookings = bookings.filter(status=Booking.Status.PENALTY)

    now = timezone.now()
    start_date = filters.get("start_date")
    end_date = filters.get("end_date")
    date_range = filters.get("date_range", "all")

    if start_date or end_date:
        if start_date and end_date:
            bookings = bookings.filter(
                created_at__date__gte=start_date,
                created_at__date__lte=end_date,
            )
        elif start_date:
            bookings = bookings.filter(created_at__date__gte=start_date)
        elif end_date:
            bookings = bookings.filter(created_at__date__lte=end_date)
    elif date_range == "today":
        bookings = bookings.filter(created_at__date=now.date())
    elif date_range == "week":
        week_start = now - timedelta(days=now.weekday())
        bookings = bookings.filter(created_at__gte=week_start)
    elif date_range == "month":
        bookings = bookings.filter(
            created_at__year=now.year, created_at__month=now.month
        )
    elif date_range == "year":
        bookings = bookings.filter(created_at__year=now.year)

    service_type = filters.get("service_type", "all")
    if service_type == "self_drive":
        bookings = bookings.filter(with_driver=False)
    elif service_type == "with_driver":
        bookings = bookings.filter(with_driver=True)

    car_category = filters.get("car_category", "all")
    if car_category != "all":
        bookings = bookings.filter(car__category=car_category)

    has_penalty = filters.get("has_penalty", "all")
    if has_penalty == "yes":
        bookings = bookings.filter(penalties__isnull=False).distinct()
    elif has_penalty == "no":
        bookings = bookings.filter(penalties__isnull=True)

    search_query = filters.get("search_query", "")
    if search_query:
        bookings = bookings.filter(
            Q(id__icontains=search_query)
            | Q(user__first_name__icontains=search_query)
            | Q(user__last_name__icontains=search_query)
            | Q(user__username__icontains=search_query)
            | Q(car__name__icontains=search_query)
        )

    return bookings
