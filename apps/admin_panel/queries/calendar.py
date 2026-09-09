from django.db.models import Q

from apps.bookings.models import Booking
from apps.rentals.models import CarInstance


def get_pickup_calendar_queryset(start_date, end_date):
    return Booking.objects.select_related("user", "car", "car_instance").filter(
        status=Booking.Status.PAID,
        car_instance__isnull=False,
        car_instance__status=CarInstance.Status.BOOKED,
        pickup_date__gte=start_date,
        pickup_date__lte=end_date,
    )


def get_return_calendar_queryset(start_date, end_date, today):
    return (
        Booking.objects.select_related("user", "car", "car_instance")
        .filter(
            status=Booking.Status.PAID,
            car_instance__isnull=False,
            car_instance__status=CarInstance.Status.IN_USE,
        )
        .filter(
            Q(return_date__gte=start_date, return_date__lte=end_date)
            | Q(return_date__lt=today)
        )
    )
