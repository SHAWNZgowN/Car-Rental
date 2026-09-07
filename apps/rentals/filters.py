"""
Filters and query filtering helpers for the rentals app.
"""

from django.db.models import Q


def apply_car_filters(
    queryset,
    *,
    brand="",
    category="",
    transmission="",
    fuel_type="",
    search_query="",
):
    """
    Apply filter parameters to a car queryset.
    """
    if brand:
        queryset = queryset.filter(brand=brand)
    if category:
        queryset = queryset.filter(category=category)
    if transmission:
        queryset = queryset.filter(transmission=transmission)
    if fuel_type:
        queryset = queryset.filter(fuel_type=fuel_type)
    if search_query:
        if hasattr(queryset, "search"):
            queryset = queryset.search(search_query)
        else:
            queryset = queryset.filter(
                Q(name__icontains=search_query) | Q(brand__icontains=search_query)
            )
    return queryset


class CarFilter:
    """Filter helper class for car catalog queries."""

    @staticmethod
    def apply(
        queryset,
        *,
        brand="",
        category="",
        transmission="",
        fuel_type="",
        search_query="",
    ):
        return apply_car_filters(
            queryset,
            brand=brand,
            category=category,
            transmission=transmission,
            fuel_type=fuel_type,
            search_query=search_query,
        )
