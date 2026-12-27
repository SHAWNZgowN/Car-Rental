"""Helpers for public fleet storefront, collection pages, and SEO context."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlencode

from django.db.models import Count, Q
from django.http import Http404, HttpRequest
from django.urls import reverse

from apps.rentals.models import Car
from apps.rentals.templatetags.media_tags import og_car_image
from config.seo.business import get_canonical_origin

ALLOWED_FILTER_KEYS = ("brand", "category", "transmission", "fuel_type", "search")

CATEGORY_DESCRIPTIONS: dict[str, str] = {
    Car.Category.SEDAN: (
        "Fuel-efficient automatic and manual sedans ideal for Tagbilaran City errands, "
        "business trips, Bohol-Panglao airport transfers, and coastal day drives."
    ),
    Car.Category.SUV: (
        "Spacious 7-seater and family SUVs built for Bohol countryside routes, "
        "Chocolate Hills, Loboc, Panglao, and group out-of-town travel."
    ),
    Car.Category.VAN: (
        "Comfortable passenger vans for corporate teams, family vacations, "
        "airport group pickups, and Bohol island tours with optional chauffeur."
    ),
    Car.Category.TRUCK: (
        "Rugged pickup trucks for heavy-duty transport, outdoor adventures, "
        "and provincial roads across Bohol."
    ),
    Car.Category.CONVERTIBLE: (
        "Stylish convertible vehicles for weddings, special occasions, "
        "and scenic coastal drives around Bohol and Panglao."
    ),
}


def build_clean_filter_querystring(params: Any) -> str:
    """Return a clean URL-encoded querystring keeping only non-empty filter keys."""
    cleaned: list[tuple[str, str]] = []
    for key in ALLOWED_FILTER_KEYS:
        val = (params.get(key) or "").strip()
        if val:
            cleaned.append((key, val))
    return urlencode(cleaned)


def has_active_catalog_filters(filters: Any) -> bool:
    """Return True if any brand/category/transmission/fuel/search filter is active."""
    return any(
        bool(getattr(filters, attr, ""))
        for attr in ("brand", "category", "transmission", "fuel_type", "search_query")
    )


def build_home_canonical_url(request: HttpRequest, filters: Any, page_obj: Any) -> str:
    """Canonicalize `/` and `/rentals/home/` (and filtered views) to clean root URL."""
    origin = get_canonical_origin(request).rstrip("/")
    if not has_active_catalog_filters(filters) and getattr(page_obj, "number", 1) > 1:
        return f"{origin}/?page={page_obj.number}"
    return f"{origin}/"


def build_pagination_rel_urls(
    request: HttpRequest, filters: Any, page_obj: Any
) -> tuple[str, str]:
    """Build clean absolute prev/next pagination URLs for unfiltered catalog pages."""
    if has_active_catalog_filters(filters):
        return "", ""
    origin = get_canonical_origin(request).rstrip("/")
    prev_url = ""
    if page_obj.has_previous():
        prev_num = page_obj.previous_page_number()
        prev_url = f"{origin}/" if prev_num == 1 else f"{origin}/?page={prev_num}"
    next_url = ""
    if page_obj.has_next():
        next_url = f"{origin}/?page={page_obj.next_page_number()}"
    return prev_url, next_url


def build_absolute_og_image(request: HttpRequest, car: Car) -> str:
    """Return an absolute 1200x630 Open Graph image URL for a car, or empty string."""
    image = getattr(car, "image", None)
    if not image:
        return ""
    try:
        raw_url = image.url
    except Exception:
        return ""
    if not raw_url:
        return ""
    optimized = og_car_image(raw_url)
    if optimized.startswith(("https://", "http://")):
        return optimized
    return request.build_absolute_uri(optimized)


def get_active_category_links(
    fleet_summary: dict[str, Any] | None = None,
) -> list[dict[str, str]]:
    """Return crawlable category links limited to active categories in fleet_summary."""
    pairs = (fleet_summary or {}).get("categories") or []
    return [
        {
            "slug": value,
            "label": label,
            "url": reverse("fleet_category", kwargs={"category_slug": value}),
        }
        for value, label in pairs
    ]


def get_active_brand_links(
    fleet_summary: dict[str, Any] | None = None,
) -> list[dict[str, str]]:
    """Return crawlable brand links limited to active brands in fleet_summary."""
    pairs = (fleet_summary or {}).get("brands") or []
    return [
        {
            "slug": value,
            "label": label,
            "url": reverse("fleet_brand", kwargs={"brand_slug": value}),
        }
        for value, label in pairs
    ]


def get_category_links() -> list[dict[str, str]]:
    """Return crawlable category landing links for all Car.Category choices."""
    return [
        {
            "slug": value,
            "label": label,
            "url": reverse("fleet_category", kwargs={"category_slug": value}),
        }
        for value, label in Car.Category.choices
    ]


def get_brand_links() -> list[dict[str, str]]:
    """Return crawlable brand landing links for all Car.Brand choices."""
    return [
        {
            "slug": value,
            "label": label,
            "url": reverse("fleet_brand", kwargs={"brand_slug": value}),
        }
        for value, label in Car.Brand.choices
    ]


def resolve_choice_or_404(choices_cls: Any, slug_value: str) -> tuple[str, str]:
    """Validate a URL slug against a TextChoices enum or raise Http404."""
    normalized = (slug_value or "").strip().lower()
    for value, label in choices_cls.choices:
        if value.lower() == normalized:
            return value, label
    raise Http404(f"Unknown fleet filter: {slug_value}")


def get_collection_stats(cars: list[Car]) -> dict[str, Any]:
    """Compute summary stats from an already-fetched car list with zero DB queries."""
    if not cars:
        return {
            "total_models": 0,
            "available_models": 0,
            "min_price": None,
            "max_price": None,
        }
    prices = [car.price for car in cars if car.price is not None]
    available_models = sum(
        1 for car in cars if getattr(car, "available_count", 0) > 0
    )
    return {
        "total_models": len(cars),
        "available_models": available_models,
        "min_price": min(prices) if prices else None,
        "max_price": max(prices) if prices else None,
    }


def get_public_car_queryset():
    """Return active (non-maintenance) cars annotated with live availability counts."""
    return Car.objects.exclude(status=Car.Status.MAINTENANCE).annotate(
        available_count=Count(
            "instances",
            filter=Q(instances__status="available"),
            distinct=True,
        ),
        in_use_count=Count(
            "instances",
            filter=Q(instances__status="in_use"),
            distinct=True,
        ),
    )


def build_related_cars(car: Car, *, limit: int = 3) -> list[Car]:
    """Fetch up to `limit` related bookable cars, backfilling from the active fleet."""
    primary = list(
        Car.objects.with_bookable_instances()
        .exclude(pk=car.pk)
        .filter(Q(category=car.category) | Q(brand=car.brand))
        .order_by("price", "name")[:limit]
    )
    if len(primary) >= limit:
        return primary
    exclude_ids = [car.pk, *(item.pk for item in primary)]
    remaining = limit - len(primary)
    fallback = list(
        Car.objects.with_bookable_instances()
        .exclude(pk__in=exclude_ids)
        .order_by("price", "name")[:remaining]
    )
    return primary + fallback


def build_category_description(category_value: str, category_label: str) -> str:
    """Return SEO intro copy for a category collection page."""
    return CATEGORY_DESCRIPTIONS.get(
        category_value,
        (
            f"Browse well-maintained {category_label} rentals in Bohol from "
            "LCR Car Rentals. Available for self-drive or with a professional driver."
        ),
    )


def build_brand_description(brand_label: str) -> str:
    """Return SEO intro copy for a brand collection page."""
    return (
        f"Rent reliable {brand_label} vehicles in Bohol with transparent daily PHP "
        "rates, verified units, flexible Bohol pickup locations, and optional chauffeur "
        "service from LCR Car Rentals."
    )
