from django.db.models import Q

from apps.rentals.models import Car


def get_bookable_cars_queryset():
    return Car.objects.with_bookable_instances()


def apply_car_filters(
    queryset,
    *,
    brand="",
    category="",
    transmission="",
    fuel_type="",
    search_query="",
):
    if brand:
        queryset = queryset.filter(brand=brand)
    if category:
        queryset = queryset.filter(category=category)
    if transmission:
        queryset = queryset.filter(transmission=transmission)
    if fuel_type:
        queryset = queryset.filter(fuel_type=fuel_type)
    if search_query:
        queryset = queryset.filter(
            Q(name__icontains=search_query) | Q(brand__icontains=search_query)
        )
    return queryset
