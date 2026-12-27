"""Single source of truth for LCR Car Rentals business facts, FAQs, and cached summaries."""

from __future__ import annotations

import os
import re
from typing import Any

from django.conf import settings
from django.db.models import Count, Max, Min, Q

from config.utils.cache import get_cache_version, safe_cache_get, safe_cache_set

CATALOG_VER_KEY = "catalog:ver"
SEO_SUMMARY_CACHE_TTL = 300
PICKUP_LOCATIONS_CACHE_KEY = "seo:pickup_locations:v1"


def _clean_optional_url(env_var: str) -> str:
    raw = os.environ.get(env_var, "").strip()
    if raw.startswith(("https://", "http://")):
        return raw
    return ""


def get_business_info() -> dict[str, Any]:
    """Return canonical LCR Car Rentals entity metadata with optional env overrides."""
    phone = os.environ.get("SITE_CONTACT_PHONE", "").strip()
    phone_digits = re.sub(r"[^+\d]", "", phone)
    phone_href = f"tel:{phone_digits}" if phone_digits else ""

    social_links: list[dict[str, str]] = []
    fb_url = _clean_optional_url("SITE_SOCIAL_FACEBOOK")
    if fb_url:
        social_links.append({"name": "Facebook", "slug": "facebook", "url": fb_url})
    wa_url = _clean_optional_url("SITE_SOCIAL_WHATSAPP")
    if wa_url:
        social_links.append({"name": "WhatsApp", "slug": "whatsapp", "url": wa_url})

    turnaround_hours = getattr(settings, "ADVANCE_BOOKING_TURNAROUND_HOURS", 48)

    return {
        "name": "LCR Car Rentals",
        "short_name": "LCR",
        "tagline": (
            "Reliable Self-Drive & With-Driver Car Rentals in Bohol, Philippines"
        ),
        "founded_year": 2020,
        "city": "Tagbilaran City",
        "region": "Bohol",
        "country": "Philippines",
        "country_code": "PH",
        "address_display": "Tagbilaran City, Bohol, Philippines",
        "email": "info@lcrrentals.com",
        "phone": phone,
        "phone_href": phone_href,
        "hours_display": "Monday–Saturday, 8:00 AM – 6:00 PM PHT",
        "hours_schema": "Mo-Sa 08:00-18:00",
        "currency": "PHP",
        "currency_symbol": "₱",
        "driver_weekday_rate": 1500,
        "driver_weekend_rate": 2000,
        "online_fee_percent": "2.6%",
        "online_payment_window_hours": 24,
        "counter_payment_window_hours": 48,
        "advance_turnaround_hours": turnaround_hours,
        "social_links": social_links,
    }


def get_canonical_origin(request=None) -> str:
    """Return canonical scheme + host origin, honoring optional CANONICAL_BASE_URL."""
    configured = os.environ.get("CANONICAL_BASE_URL", "").strip().rstrip("/")
    if configured.startswith(("https://", "http://")):
        return configured
    if request is not None:
        return f"{request.scheme}://{request.get_host()}"
    return "https://lcrrentals.com"


def build_canonical_url(request, path: str | None = None) -> str:
    """Build an absolute canonical URL without query parameters."""
    origin = get_canonical_origin(request)
    target_path = request.path if path is None else path
    if not target_path.startswith("/"):
        target_path = f"/{target_path}"
    return f"{origin}{target_path}"


def get_pickup_locations() -> list[Any]:
    """Return cached PickupLocation records (rental office first, never PII)."""
    cached = safe_cache_get(PICKUP_LOCATIONS_CACHE_KEY)
    if cached is not None:
        return cached

    from apps.bookings.models import PickupLocation

    locations = list(
        PickupLocation.objects.order_by("-is_rental_office", "name").only(
            "id",
            "name",
            "google_maps_link",
            "latitude",
            "longitude",
            "is_rental_office",
        )
    )
    safe_cache_set(PICKUP_LOCATIONS_CACHE_KEY, locations, SEO_SUMMARY_CACHE_TTL)
    return locations


def get_fleet_summary() -> dict[str, Any]:
    """Return O(1) aggregated public fleet summary (never exposes plate_number or PII)."""
    ver = get_cache_version(CATALOG_VER_KEY)
    cache_key = f"seo:fleet_summary:v{ver}"
    cached = safe_cache_get(cache_key)
    if cached is not None:
        return cached

    from apps.rentals.models import Car

    bookable_filter = Q(instances__status="available") | Q(instances__status="in_use")
    agg = Car.objects.filter(bookable_filter).aggregate(
        model_count=Count("id", distinct=True),
        available_units=Count(
            "instances", filter=Q(instances__status="available"), distinct=True
        ),
        total_bookable_units=Count(
            "instances",
            filter=Q(instances__status__in=["available", "in_use"]),
            distinct=True,
        ),
        min_price=Min("price"),
        max_price=Max("price"),
        driver_enabled_models=Count("id", filter=Q(driver_available=True), distinct=True),
    )

    pairs = list(
        Car.objects.filter(bookable_filter)
        .values_list("category", "brand")
        .distinct()
    )
    category_labels = dict(Car.Category.choices)
    brand_labels = dict(Car.Brand.choices)

    active_categories = sorted(
        {(cat, category_labels.get(cat, cat.title())) for cat, _ in pairs if cat},
        key=lambda item: item[1],
    )
    active_brands = sorted(
        {(brand, brand_labels.get(brand, brand.title())) for _, brand in pairs if brand},
        key=lambda item: item[1],
    )

    summary = {
        "model_count": agg["model_count"] or 0,
        "available_units": agg["available_units"] or 0,
        "total_bookable_units": agg["total_bookable_units"] or 0,
        "min_price": agg["min_price"],
        "max_price": agg["max_price"],
        "driver_enabled_models": agg["driver_enabled_models"] or 0,
        "categories": active_categories,
        "brands": active_brands,
    }
    safe_cache_set(cache_key, summary, SEO_SUMMARY_CACHE_TTL)
    return summary


def _format_php(amount) -> str:
    if amount is None:
        return ""
    return f"₱{int(amount):,}" if amount == int(amount) else f"₱{amount:,.2f}"


def get_faq_items(
    fleet_summary: dict[str, Any] | None = None,
    pickup_locations: list[Any] | None = None,
) -> list[dict[str, str]]:
    """Return 9 comprehensive Bohol car rental Q&A entries for FAQ page, JSON-LD, and llms.txt."""
    biz = get_business_info()

    if fleet_summary and fleet_summary.get("min_price") is not None:
        min_p = _format_php(fleet_summary["min_price"])
        max_p = _format_php(fleet_summary["max_price"])
        cat_names = ", ".join(label for _, label in fleet_summary.get("categories", []))
        fleet_line = (
            f"LCR Car Rentals offers {fleet_summary['model_count']} active vehicle models"
            f" ({cat_names or 'Sedans, SUVs, Vans, and Trucks'}) in Bohol, with transparent"
            f" daily rates ranging from {min_p} to {max_p} PHP per day."
        )
    else:
        fleet_line = (
            "LCR Car Rentals offers well-maintained Sedans, SUVs, Vans, Trucks, and Convertibles"
            " in Bohol with transparent daily rates quoted in Philippine Pesos (PHP)."
        )

    if pickup_locations:
        loc_names = [
            f"{loc.name} (Main Rental Office / Return Location)"
            if getattr(loc, "is_rental_office", False)
            else loc.name
            for loc in pickup_locations
        ]
        locations_line = (
            f"Pickup is available across {len(loc_names)} Bohol locations: "
            + ", ".join(loc_names)
            + ". All vehicles are returned to our designated Tagbilaran City, Bohol rental office."
        )
    else:
        locations_line = (
            "LCR Car Rentals operates in Tagbilaran City, Bohol, Philippines with designated Bohol"
            " pickup points and vehicle return at our main Bohol rental office."
        )

    return [
        {
            "id": "fleet-and-pricing",
            "question": "What vehicles and daily car rental rates does LCR Car Rentals offer in Bohol?",
            "answer": (
                f"{fleet_line} Every listing displays transmission (Automatic or Manual), fuel type"
                " (Gasoline or Diesel), seating capacity, daily PHP price, and live availability."
            ),
        },
        {
            "id": "pickup-locations",
            "question": "Where are LCR Car Rentals pickup and return locations in Bohol?",
            "answer": locations_line,
        },
        {
            "id": "business-hours",
            "question": "What are LCR Car Rentals operating hours in Bohol?",
            "answer": (
                f"Our office and counter hours are {biz['hours_display']}. Online browsing of"
                " our live vehicle fleet and booking requests are available 24/7 on our website."
            ),
        },
        {
            "id": "self-drive-vs-driver",
            "question": "Do you offer both self-drive and with-driver (chauffeur) car rentals?",
            "answer": (
                "Yes. Eligible vehicles can be booked for self-drive or with a professional"
                f" LCR driver. Optional chauffeur service starts at ₱{biz['driver_weekday_rate']:,}/day"
                f" on weekdays and ₱{biz['driver_weekend_rate']:,}/day on weekends, subject to"
                " driver availability."
            ),
        },
        {
            "id": "id-and-license-requirements",
            "question": "What IDs and driver's license documents are required to rent a car?",
            "answer": (
                "All renters must submit clear front and back images of a valid government-issued"
                " ID (PNG or JPG, up to 5 MB) for account verification. Self-drive renters must"
                " additionally upload front and back photos of a valid driver's license. Only the"
                " verified authorized renter is permitted to operate a self-drive vehicle."
            ),
        },
        {
            "id": "payment-methods-and-fees",
            "question": "What payment methods do you accept and are there any online fees?",
            "answer": (
                "We accept two payment options: (1) Online Payment via GCash / PayMongo, which"
                f" carries a {biz['online_fee_percent']} online convenience fee and must be settled"
                f" within {biz['online_payment_window_hours']} hours of approval; and (2) Counter"
                f" Payment at our Bohol rental office with 0% convenience fee, payable within"
                f" {biz['counter_payment_window_hours']} hours during office hours."
            ),
        },
        {
            "id": "cancellation-and-refund-policy",
            "question": "What is LCR Car Rentals' cancellation, refund, and advance booking policy?",
            "answer": (
                "LCR Car Rentals enforces a strict No Refund policy once a booking is confirmed and"
                " paid. Unpaid bookings automatically expire if payment is not completed within"
                " the payment window. For vehicles currently on the road, advance bookings include"
                f" a {biz['advance_turnaround_hours']}-hour turnaround and inspection buffer"
                " between rentals."
            ),
        },
        {
            "id": "fuel-extensions-and-damages",
            "question": "What are your policies on fuel, cleanliness, extensions, late returns, and damages?",
            "answer": (
                "Vehicles follow a full-to-full fuel policy and must be returned clean and in good"
                " condition. Rental extensions can be requested subject to vehicle availability"
                " and staff approval. Overdue returns incur late-return penalties, and renters are"
                " responsible for any vehicle damage, loss, or accident liability during the rental"
                " period."
            ),
        },
        {
            "id": "how-to-book-online",
            "question": "How do I book a car online with LCR Car Rentals?",
            "answer": (
                "Browse our live Bohol fleet on the homepage or open any vehicle page to review"
                " daily PHP rates and specifications. Create an account or sign in, select your"
                " pickup and return dates, choose self-drive or with-driver service and your Bohol"
                " pickup location, upload your valid ID and license for verification, and complete"
                " payment via GCash/PayMongo or at our rental office counter."
            ),
        },
    ]
