from dataclasses import dataclass

from django.core.paginator import EmptyPage, PageNotAnInteger, Paginator

from apps.rentals.models import Car
from apps.rentals.queries.cars import apply_car_filters, get_bookable_cars_queryset


CATALOG_PAGE_SIZE = 6


@dataclass(frozen=True)
class CatalogFilters:
    brand: str = ""
    category: str = ""
    transmission: str = ""
    fuel_type: str = ""
    search_query: str = ""
    page_number: str = "1"


def build_catalog_filters(params, *, include_search=False):
    return CatalogFilters(
        brand=params.get("brand", ""),
        category=params.get("category", ""),
        transmission=params.get("transmission", ""),
        fuel_type=params.get("fuel_type", ""),
        search_query=params.get("search", "").strip() if include_search else "",
        page_number=params.get("page", 1),
    )


def build_home_context(page_obj):
    return {
        "page_obj": page_obj,
        "brand_choices": Car.Brand.choices,
        "category_choices": Car.Category.choices,
        "transmission_choices": Car.Transmission.choices,
        "fuel_type_choices": Car.FuelType.choices,
    }


def build_listing_context(page_obj, filter_params):
    return {
        "page_obj": page_obj,
        "filter_params": filter_params,
    }


def build_paginated_catalog_page(filters):
    queryset = apply_car_filters(
        get_bookable_cars_queryset(),
        brand=filters.brand,
        category=filters.category,
        transmission=filters.transmission,
        fuel_type=filters.fuel_type,
        search_query=filters.search_query,
    ).order_by("brand", "name")
    return paginate_catalog_queryset(queryset, filters.page_number)


def paginate_catalog_queryset(queryset, page_number, *, per_page=CATALOG_PAGE_SIZE):
    paginator = Paginator(queryset, per_page)
    try:
        return paginator.page(page_number)
    except PageNotAnInteger:
        return paginator.page(1)
    except EmptyPage:
        return paginator.page(paginator.num_pages)
