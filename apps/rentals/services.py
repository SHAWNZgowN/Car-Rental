"""
Service layer for rentals domain logic.
"""

import hashlib
from dataclasses import dataclass
from typing import Any

from django.core.paginator import EmptyPage, Page, PageNotAnInteger, Paginator

from apps.bookings.services.booking_intake import (
    build_step_one_context,
    initialize_intake_session,
)
from apps.rentals.filters import apply_car_filters
from apps.rentals.models import Car
from config.utils.cache import (
    bump_cache_version,
    get_cache_version,
    safe_cache_get,
    safe_cache_set,
)

CATALOG_PAGE_SIZE = 6
CATALOG_CACHE_TTL = 60
CATALOG_VER_KEY = "catalog:ver"


def invalidate_catalog_cache() -> None:
    bump_cache_version(CATALOG_VER_KEY)


class _CachedPaginator(Paginator):
    def __init__(self, object_list, per_page, *, total_count: int):
        super().__init__(object_list, per_page)
        self._total_count = total_count

    @property
    def count(self):
        return self._total_count


@dataclass(frozen=True)
class CatalogFilters:
    brand: str = ""
    category: str = ""
    transmission: str = ""
    fuel_type: str = ""
    search_query: str = ""
    page_number: str = "1"


class CarCatalogService:
    """Service layer for car catalog presentation and pagination."""

    PAGE_SIZE = CATALOG_PAGE_SIZE

    @staticmethod
    def build_catalog_filters(params, *, include_search=False) -> CatalogFilters:
        return CatalogFilters(
            brand=params.get("brand", ""),
            category=params.get("category", ""),
            transmission=params.get("transmission", ""),
            fuel_type=params.get("fuel_type", ""),
            search_query=params.get("search", "").strip() if include_search else "",
            page_number=params.get("page", 1),
        )

    @staticmethod
    def build_home_context(
        page_obj: Page,
        *,
        user_can_book: bool = False,
        clean_filter_query: str = "",
    ) -> dict[str, Any]:
        return {
            "page_obj": page_obj,
            "user_can_book": user_can_book,
            "clean_filter_query": clean_filter_query,
            "brand_choices": Car.Brand.choices,
            "category_choices": Car.Category.choices,
            "transmission_choices": Car.Transmission.choices,
            "fuel_type_choices": Car.FuelType.choices,
        }

    @staticmethod
    def build_listing_context(
        page_obj: Page,
        filter_params: Any,
        *,
        user_can_book: bool = False,
        clean_filter_query: str = "",
    ) -> dict[str, Any]:
        return {
            "page_obj": page_obj,
            "filter_params": filter_params,
            "clean_filter_query": clean_filter_query,
            "user_can_book": user_can_book,
        }

    @classmethod
    def get_bookable_cars(cls):
        return Car.objects.with_bookable_instances()

    @classmethod
    def build_paginated_catalog_page(cls, filters: CatalogFilters) -> Page:
        ver = get_cache_version(CATALOG_VER_KEY)
        raw_key = "|".join(
            [
                str(ver),
                str(filters.brand),
                str(filters.category),
                str(filters.transmission),
                str(filters.fuel_type),
                str(filters.search_query),
                str(filters.page_number),
            ]
        )
        cache_key = f"catalog:page:{hashlib.sha256(raw_key.encode()).hexdigest()[:24]}"
        cached = safe_cache_get(cache_key)
        if cached is not None:
            paginator = _CachedPaginator(
                cached["items"], cls.PAGE_SIZE, total_count=cached["count"]
            )
            return Page(cached["items"], cached["number"], paginator)

        queryset = apply_car_filters(
            cls.get_bookable_cars(),
            brand=filters.brand,
            category=filters.category,
            transmission=filters.transmission,
            fuel_type=filters.fuel_type,
            search_query=filters.search_query,
        ).order_by("brand", "name")
        page = cls.paginate_catalog_queryset(queryset, filters.page_number)
        safe_cache_set(
            cache_key,
            {
                "items": list(page.object_list),
                "count": page.paginator.count,
                "number": page.number,
            },
            CATALOG_CACHE_TTL,
        )
        return page

    @classmethod
    def paginate_catalog_queryset(
        cls, queryset, page_number, *, per_page=CATALOG_PAGE_SIZE
    ) -> Page:
        paginator = Paginator(queryset, per_page)
        try:
            return paginator.page(page_number)
        except PageNotAnInteger:
            return paginator.page(1)
        except EmptyPage:
            return paginator.page(paginator.num_pages)


# Convenience module-level wrappers for backwards compatibility
build_catalog_filters = CarCatalogService.build_catalog_filters
build_home_context = CarCatalogService.build_home_context
build_listing_context = CarCatalogService.build_listing_context
build_paginated_catalog_page = CarCatalogService.build_paginated_catalog_page
paginate_catalog_queryset = CarCatalogService.paginate_catalog_queryset


def user_can_start_booking(user) -> bool:
    if not getattr(user, "is_authenticated", False):
        return True
    return user.profile.can_book()


def build_booking_entry_context(request, car: Car) -> dict[str, Any]:
    initialize_intake_session(request, car)
    return build_step_one_context(request, car)
