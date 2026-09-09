from django.db.models import Q

from apps.bookings.models import Booking
from apps.rentals.models import Car


def get_filtered_car_list_queryset(
    instance_status,
    *,
    search_query="",
    brand="",
    category="",
    fuel_type="",
    transmission="",
):
    queryset = (
        Car.objects.filter(instances__status=instance_status)
        .distinct()
        .order_by(
            "brand",
            "name",
        )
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


def get_car_instances_queryset(car):
    return car.instances.all().order_by("plate_number")


def find_waiting_advance_booking(car_instance):
    return (
        Booking.objects.filter(
            blocks_car_instance=car_instance,
            status=Booking.Status.PENDING,
        )
        .order_by("pickup_date")
        .first()
    )
