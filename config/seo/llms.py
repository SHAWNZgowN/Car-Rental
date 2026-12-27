"""AI Discovery endpoints (/llms.txt and /llms-full.txt) per llmstxt.org."""

from __future__ import annotations

import hashlib

from django.http import HttpResponse
from django.utils import timezone
from django.utils.http import http_date
from django.views.decorators.http import require_GET

from apps.rentals.models import Car
from config.utils.cache import get_cache_version, safe_cache_get, safe_cache_set

from .business import (
    CATALOG_VER_KEY,
    get_business_info,
    get_canonical_origin,
    get_faq_items,
    get_fleet_summary,
    get_pickup_locations,
)

_LLMS_CACHE_TTL = 300


def _bookable_cars() -> list[Car]:
    return list(
        Car.objects.with_bookable_instances()
        .only(
            "id",
            "slug",
            "name",
            "brand",
            "category",
            "transmission",
            "fuel_type",
            "seats",
            "price",
            "driver_available",
            "driver_price_per_day",
            "driver_weekend_rate",
            "updated_at",
        )
        .order_by("brand", "name")
    )


def _availability_label(car: Car) -> str:
    available = getattr(car, "available_count", 0) or 0
    in_use = getattr(car, "in_use_count", 0) or 0
    if available > 0:
        return "Available Now"
    if in_use > 0:
        return "Advance Booking Available"
    return "Currently Unavailable"


def _llms_cache_key(kind: str, origin: str) -> str:
    ver = get_cache_version(CATALOG_VER_KEY)
    origin_hash = hashlib.sha256(origin.encode()).hexdigest()[:16]
    return f"seo:{kind}:v{ver}:{origin_hash}"


def _build_cached_text_response(
    body_bytes: bytes, etag: str, last_modified: str
) -> HttpResponse:
    return HttpResponse(
        body_bytes,
        content_type="text/plain; charset=utf-8",
        headers={
            "Cache-Control": "public, max-age=300, stale-while-revalidate=600",
            "ETag": etag,
            "Last-Modified": last_modified,
        },
    )


@require_GET
def llms_txt(request):
    """Serve cached llmstxt.org index pointing AI systems to canonical public pages."""
    origin = get_canonical_origin(request)
    key = _llms_cache_key("llms_txt", origin)
    cached = safe_cache_get(key)
    if cached is not None:
        return _build_cached_text_response(*cached)

    biz = get_business_info()
    fleet_summary = get_fleet_summary()
    pickup_locations = get_pickup_locations()
    cars = _bookable_cars()
    latest_dt = max((c.updated_at for c in cars), default=timezone.now())

    lines: list[str] = [
        f"# {biz['name']}",
        "",
        (
            f"> {biz['name']} is a local car rental provider in {biz['address_display']}"
            f" (founded {biz['founded_year']}), offering transparent PHP-priced self-drive"
            " and with-driver (chauffeur) vehicle rentals across Bohol."
        ),
        "",
        (
            f"Operating hours: {biz['hours_display']}. Contact: {biz['email']}"
            + (f" | {biz['phone']}" if biz["phone"] else "")
            + f". Optional driver service: ₱{biz['driver_weekday_rate']:,}/day weekdays,"
            f" ₱{biz['driver_weekend_rate']:,}/day weekends. Payment: GCash/PayMongo"
            f" ({biz['online_fee_percent']} fee, {biz['online_payment_window_hours']}h window)"
            f" or Office Counter (0% fee, {biz['counter_payment_window_hours']}h window)."
        ),
        "",
        "## Core Pages",
        f"- [Vehicle Fleet & Live Rates]({origin}/): Browse all available Bohol rental cars, daily PHP prices, and filters.",
        f"- [Car Rental Services & Driver Rates]({origin}/services/): Self-drive rentals, chauffeur rates, and pickup options.",
        f"- [Frequently Asked Questions]({origin}/faq/): Answers on pricing, Bohol pickup locations, ID/license verification, payments, and policies.",
        f"- [About LCR Car Rentals]({origin}/about/): Company background in Bohol since 2020 and live fleet overview.",
        f"- [Terms & Conditions]({origin}/terms/): No-refund policy, driver's license rules, fuel, late return, and damage policies.",
        f"- [Privacy Policy]({origin}/privacy/): Account data, encrypted ID/license verification documents, and PayMongo payment security.",
        f"- [Full AI Knowledge Base]({origin}/llms-full.txt): Complete self-contained Markdown reference of fleet pricing, locations, policies, and FAQs.",
        f"- [XML Sitemap]({origin}/sitemap.xml): Machine-readable index of all public pages and vehicles.",
    ]

    if fleet_summary["categories"]:
        lines.extend(["", "## Fleet Categories"])
        for slug, label in fleet_summary["categories"]:
            lines.append(
                f"- [{label} Rentals in Bohol]({origin}/fleet/category/{slug}/)"
            )

    if fleet_summary["brands"]:
        lines.extend(["", "## Fleet Brands"])
        for slug, label in fleet_summary["brands"]:
            lines.append(
                f"- [{label} Rentals in Bohol]({origin}/fleet/brand/{slug}/)"
            )

    if cars:
        lines.extend(["", "## Active Vehicles"])
        for car in cars:
            if not car.slug:
                continue
            lines.append(
                f"- [{car.name}]({origin}/fleet/{car.slug}/): "
                f"{car.get_brand_display()} {car.get_category_display()}, "
                f"{car.get_transmission_display()}, {car.get_fuel_type_display()}, "
                f"{car.seats} seats — ₱{car.price:,.0f}/day ({_availability_label(car)})"
            )

    if pickup_locations:
        lines.extend(["", "## Bohol Pickup Locations"])
        for loc in pickup_locations:
            office_note = (
                " (Main Rental Office / Return Location)"
                if loc.is_rental_office
                else ""
            )
            if loc.google_maps_link:
                lines.append(f"- [{loc.name}{office_note}]({loc.google_maps_link})")
            else:
                lines.append(f"- {loc.name}{office_note}")

    body_bytes = ("\n".join(lines) + "\n").encode("utf-8")
    etag = f'"{hashlib.sha256(body_bytes).hexdigest()[:24]}"'
    last_modified = http_date(latest_dt.timestamp())
    safe_cache_set(key, (body_bytes, etag, last_modified), _LLMS_CACHE_TTL)
    return _build_cached_text_response(body_bytes, etag, last_modified)


@require_GET
def llms_full_txt(request):
    """Serve cached self-contained RAG-ready Markdown knowledge base (zero PII/plates)."""
    origin = get_canonical_origin(request)
    key = _llms_cache_key("llms_full_txt", origin)
    cached = safe_cache_get(key)
    if cached is not None:
        return _build_cached_text_response(*cached)

    biz = get_business_info()
    fleet_summary = get_fleet_summary()
    pickup_locations = get_pickup_locations()
    cars = _bookable_cars()
    latest_dt = max((c.updated_at for c in cars), default=timezone.now())
    faq_items = get_faq_items(
        fleet_summary=fleet_summary, pickup_locations=pickup_locations
    )

    lines: list[str] = [
        f"# {biz['name']} — Complete Knowledge Base",
        "",
        (
            f"> {biz['name']} ({biz['short_name']}) is a car rental company operating in"
            f" {biz['address_display']} since {biz['founded_year']}. This document provides"
            " verified fleet pricing in Philippine Pesos (PHP), Bohol pickup locations,"
            " chauffeur rates, verification rules, payment options, rental policies, and FAQs."
        ),
        "",
        "## Brand Identity & Disambiguation",
        f"- **Official Name:** {biz['name']} (short name: {biz['short_name']})",
        f"- **Location:** {biz['address_display']} (local Bohol car rental operator; unrelated to any LCR businesses outside Bohol, Philippines)",
        f"- **Founded:** {biz['founded_year']}",
        f"- **Website:** {origin}/",
        f"- **Business Hours:** {biz['hours_display']} ({biz['hours_schema']})",
        f"- **Contact Email:** {biz['email']}",
    ]
    if biz["phone"]:
        lines.append(f"- **Contact Phone:** {biz['phone']}")
    for social in biz["social_links"]:
        lines.append(f"- **{social['name']}:** {social['url']}")

    lines.extend(
        [
            "",
            "## Fleet & Daily Rates (PHP)",
            f"- **Active Vehicle Models:** {fleet_summary['model_count']}",
            f"- **Currently Available Units:** {fleet_summary['available_units']}",
            f"- **Total Bookable Units (Immediate + Advance):** {fleet_summary['total_bookable_units']}",
            "",
        ]
    )

    if cars:
        lines.extend(
            [
                "| Vehicle | Brand | Category | Transmission | Fuel | Seats | Daily Rate (PHP) | Driver Option | Status | URL |",
                "|---|---|---|---|---|---:|---:|---|---|---|",
            ]
        )
        for car in cars:
            driver_text = (
                f"Yes (₱{car.driver_price_per_day:,.0f} wkday / ₱{car.driver_weekend_rate:,.0f} wkend)"
                if car.driver_available
                else "Self-drive only"
            )
            car_url = f"{origin}/fleet/{car.slug}/" if car.slug else f"{origin}/"
            lines.append(
                f"| {car.name} | {car.get_brand_display()} | {car.get_category_display()} | "
                f"{car.get_transmission_display()} | {car.get_fuel_type_display()} | "
                f"{car.seats} | ₱{car.price:,.2f} | {driver_text} | "
                f"{_availability_label(car)} | {car_url} |"
            )
    else:
        lines.append("No vehicles are currently listed as bookable.")

    lines.extend(["", "## Bohol Pickup & Return Locations"])
    if pickup_locations:
        for loc in pickup_locations:
            role = (
                "Main Rental Office & Default Vehicle Return Location"
                if loc.is_rental_office
                else "Designated Pickup Point"
            )
            coords = (
                f" (Coordinates: {loc.latitude:.5f}, {loc.longitude:.5f})"
                if loc.latitude is not None and loc.longitude is not None
                else ""
            )
            map_part = f" — Map: {loc.google_maps_link}" if loc.google_maps_link else ""
            lines.append(f"- **{loc.name}** — {role}{coords}{map_part}")
    else:
        lines.append("- Tagbilaran City Main Rental Office, Bohol, Philippines")

    lines.extend(
        [
            "",
            "## Services & Optional Chauffeur Rates",
            "- **Self-Drive Rentals:** Rent by the day with valid government ID and driver's license verification.",
            f"- **With-Driver (Chauffeur) Rentals:** Optional professional driver available on eligible vehicles at **₱{biz['driver_weekday_rate']:,}/day on weekdays** and **₱{biz['driver_weekend_rate']:,}/day on weekends**, subject to driver availability.",
            f"- **Advance Bookings:** Vehicles currently on active trips can be reserved in advance with a **{biz['advance_turnaround_hours']}-hour turnaround and maintenance inspection buffer** between rentals.",
            "",
            "## Payment Methods, Fees & Payment Windows",
            f"- **Online Payment (GCash via PayMongo):** {biz['online_fee_percent']} online convenience fee; payment must be completed within **{biz['online_payment_window_hours']} hours** of booking approval.",
            f"- **Counter Payment (Bohol Rental Office):** **0% convenience fee**; payment must be completed at the rental office within **{biz['counter_payment_window_hours']} hours** during office hours ({biz['hours_display']}).",
            "",
            "## Verification & Required Documents",
            "- **Valid Government-Issued ID:** Front and back photos required for all renters (PNG/JPG, up to 5 MB).",
            "- **Valid Driver's License:** Front and back photos additionally required for self-drive rentals (PNG/JPG, up to 5 MB).",
            "- **Privacy & Security:** Identity documents are stored in restricted private storage and accessed only by authorized staff for verification.",
            "",
            "## Rental Terms & Policies",
            "1. **Strict No-Refund Policy:** Confirmed and paid bookings are non-refundable. Unpaid bookings automatically cancel if not paid within the payment window.",
            "2. **Valid Driver's License:** Self-drive renters must hold a valid, non-expired driver's license.",
            "3. **Authorized Renter Only:** Only the verified renter listed on the booking agreement may drive a self-drive vehicle.",
            "4. **Full-to-Full Fuel & Cleanliness:** Vehicles must be returned with the same fuel level as at pickup and in clean condition.",
            "5. **Extensions & Late Returns:** Extensions require availability check and prior approval. Overdue returns incur late-return penalties.",
            "6. **Damages & Accident Liability:** Renters are responsible for vehicle damages, loss, or accident liability incurred during the rental period.",
            "",
            "## Frequently Asked Questions",
        ]
    )

    for item in faq_items:
        lines.extend(
            [
                "",
                f"### {item['question']}",
                item["answer"],
            ]
        )

    body_bytes = ("\n".join(lines) + "\n").encode("utf-8")
    etag = f'"{hashlib.sha256(body_bytes).hexdigest()[:24]}"'
    last_modified = http_date(latest_dt.timestamp())
    safe_cache_set(key, (body_bytes, etag, last_modified), _LLMS_CACHE_TTL)
    return _build_cached_text_response(body_bytes, etag, last_modified)
