"""XSS-safe JSON-LD structured data builders for Schema.org entities."""

from __future__ import annotations

import json
from datetime import date, timedelta
from typing import Any

from django.templatetags.static import static

from apps.rentals.templatetags.media_tags import optimize_car_image

from .business import get_business_info, get_canonical_origin

_KNOWS_ABOUT = [
    "Car Rental in Bohol",
    "Self-Drive Car Rental",
    "With-Driver Chauffeur Service",
    "Bohol-Panglao Airport Pickup & Transfers",
    "Long-Term Vehicle Lease",
]


def serialize_json_ld(data: dict[str, Any] | list[Any]) -> str:
    """Serialize structured data to RFC 8259-valid, XSS-safe JSON-LD."""
    raw = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return (
        raw.replace("</", r"<\/")
        .replace("<!--", r"\u003c!--")
        .replace("\u2028", r"\u2028")
        .replace("\u2029", r"\u2029")
    )


def _price_valid_until() -> str:
    return (date.today() + timedelta(days=90)).isoformat()


def _abs_url(origin: str, path_or_url: str) -> str:
    if not path_or_url:
        return origin
    if path_or_url.startswith(("https://", "http://")):
        return path_or_url
    if not path_or_url.startswith("/"):
        path_or_url = f"/{path_or_url}"
    return f"{origin}{path_or_url}"


def _loc_attr(loc: Any, attr: str, default: Any = None) -> Any:
    if isinstance(loc, dict):
        return loc.get(attr, default)
    return getattr(loc, attr, default)


def _car_image_url(origin: str, car: Any) -> str:
    image = getattr(car, "image", None)
    if image:
        try:
            url = image.url
        except Exception:
            url = ""
        if url:
            return _abs_url(origin, optimize_car_image(url, 1200))
    return _abs_url(origin, static("img/seo/og-default.png"))


def _car_availability_url(car: Any) -> str:
    """Resolve Schema.org ItemAvailability using annotated counts (zero DB queries)."""
    available_count = getattr(car, "available_count", None)
    in_use_count = getattr(car, "in_use_count", None)
    if available_count is not None:
        if available_count > 0:
            return "https://schema.org/InStock"
        if (in_use_count or 0) > 0:
            return "https://schema.org/PreOrder"
        return "https://schema.org/OutOfStock"
    if getattr(car, "status", "") == "available":
        return "https://schema.org/InStock"
    return "https://schema.org/PreOrder"


def _car_detail_url(origin: str, car: Any) -> str:
    slug = getattr(car, "slug", "")
    if slug:
        return f"{origin}/fleet/{slug}/"
    return f"{origin}/"


def _build_vehicle_offer(origin: str, car: Any, car_url: str) -> dict[str, Any]:
    price_str = f"{car.price:.2f}"
    return {
        "@type": "Offer",
        "priceCurrency": "PHP",
        "price": price_str,
        "priceValidUntil": _price_valid_until(),
        "availability": _car_availability_url(car),
        "url": car_url,
        "seller": {"@id": f"{origin}/#business"},
        "areaServed": "Tagbilaran City, Bohol, Philippines",
        "priceSpecification": {
            "@type": "UnitPriceSpecification",
            "price": price_str,
            "priceCurrency": "PHP",
            "unitCode": "DAY",
            "unitText": "day",
        },
    }


def _build_breadcrumbs_node(
    origin: str, breadcrumbs: list[tuple[str, str]] | None
) -> dict[str, Any] | None:
    if not breadcrumbs:
        return None
    return {
        "@type": "BreadcrumbList",
        "itemListElement": [
            {
                "@type": "ListItem",
                "position": idx,
                "name": label,
                "item": _abs_url(origin, url),
            }
            for idx, (label, url) in enumerate(breadcrumbs, start=1)
        ],
    }


def _build_business_node(
    origin: str,
    pickup_locations: list[Any] | None = None,
    fleet_summary: dict[str, Any] | None = None,
) -> dict[str, Any]:
    biz = get_business_info()
    logo_url = _abs_url(origin, static("img/seo/icon-512.png"))
    og_url = _abs_url(origin, static("img/seo/og-default.png"))

    price_range = "₱₱"
    if fleet_summary and fleet_summary.get("min_price") is not None:
        min_p = int(fleet_summary["min_price"])
        max_p = int(fleet_summary["max_price"])
        price_range = f"₱{min_p:,}–₱{max_p:,}/day"

    node: dict[str, Any] = {
        "@type": "AutoRental",
        "@id": f"{origin}/#business",
        "name": biz["name"],
        "alternateName": biz["short_name"],
        "url": f"{origin}/",
        "description": biz["tagline"],
        "slogan": biz["tagline"],
        "foundingDate": str(biz["founded_year"]),
        "email": biz["email"],
        "currenciesAccepted": biz["currency"],
        "paymentAccepted": "GCash, PayMongo, Cash",
        "priceRange": price_range,
        "knowsAbout": _KNOWS_ABOUT,
        "logo": logo_url,
        "image": og_url,
        "openingHours": [biz["hours_schema"]],
        "openingHoursSpecification": [
            {
                "@type": "OpeningHoursSpecification",
                "dayOfWeek": [
                    "Monday",
                    "Tuesday",
                    "Wednesday",
                    "Thursday",
                    "Friday",
                    "Saturday",
                ],
                "opens": "08:00",
                "closes": "18:00",
            }
        ],
        "address": {
            "@type": "PostalAddress",
            "addressLocality": biz["city"],
            "addressRegion": biz["region"],
            "addressCountry": biz["country_code"],
        },
        "areaServed": {
            "@type": "City",
            "name": f"{biz['city']}, {biz['region']}, {biz['country']}",
        },
    }

    if biz["phone"]:
        node["telephone"] = biz["phone"]

    same_as = [item["url"] for item in biz["social_links"] if item.get("url")]
    if same_as:
        node["sameAs"] = same_as

    if pickup_locations:
        office = next(
            (loc for loc in pickup_locations if _loc_attr(loc, "is_rental_office")),
            pickup_locations[0],
        )
        lat = _loc_attr(office, "latitude")
        lng = _loc_attr(office, "longitude")
        if lat is not None and lng is not None:
            node["geo"] = {
                "@type": "GeoCoordinates",
                "latitude": lat,
                "longitude": lng,
            }
        maps_link = _loc_attr(office, "google_maps_link")
        if maps_link and str(maps_link).startswith(("https://", "http://")):
            node["hasMap"] = maps_link

    return node


def _build_website_node(origin: str) -> dict[str, Any]:
    biz = get_business_info()
    return {
        "@type": "WebSite",
        "@id": f"{origin}/#website",
        "url": f"{origin}/",
        "name": biz["name"],
        "inLanguage": "en-PH",
        "publisher": {"@id": f"{origin}/#business"},
        "potentialAction": {
            "@type": "SearchAction",
            "target": {
                "@type": "EntryPoint",
                "urlTemplate": f"{origin}/?search={{search_term_string}}",
            },
            "query-input": "required name=search_term_string",
        },
    }


def _base_nodes(
    origin: str,
    pickup_locations: list[Any] | None = None,
    fleet_summary: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    return [
        _build_business_node(
            origin, pickup_locations=pickup_locations, fleet_summary=fleet_summary
        ),
        _build_website_node(origin),
    ]


def _build_car_list_node(
    origin: str, cars: list[Any], list_name: str
) -> dict[str, Any]:
    elements = []
    for idx, car in enumerate(cars, start=1):
        car_url = _car_detail_url(origin, car)
        elements.append(
            {
                "@type": "ListItem",
                "position": idx,
                "url": car_url,
                "name": car.name,
                "item": {
                    "@type": ["Car", "Product"],
                    "name": car.name,
                    "url": car_url,
                    "image": _car_image_url(origin, car),
                    "brand": {"@type": "Brand", "name": car.get_brand_display()},
                    "bodyType": car.get_category_display(),
                    "vehicleTransmission": car.get_transmission_display(),
                    "fuelType": car.get_fuel_type_display(),
                    "vehicleSeatingCapacity": car.seats,
                    "offers": _build_vehicle_offer(origin, car, car_url),
                },
            }
        )
    return {
        "@type": "ItemList",
        "name": list_name,
        "numberOfItems": len(elements),
        "itemListElement": elements,
    }


def build_base_graph(
    request,
    pickup_locations: list[Any] | None = None,
    fleet_summary: dict[str, Any] | None = None,
) -> str:
    """Build baseline AutoRental + WebSite JSON-LD graph with zero DB queries."""
    origin = get_canonical_origin(request)
    graph = _base_nodes(
        origin, pickup_locations=pickup_locations, fleet_summary=fleet_summary
    )
    return serialize_json_ld({"@context": "https://schema.org", "@graph": graph})


def build_home_json_ld(
    request,
    cars: list[Any],
    pickup_locations: list[Any] | None = None,
    fleet_summary: dict[str, Any] | None = None,
) -> str:
    """Build homepage JSON-LD with AutoRental, WebSite SearchAction, and fleet ItemList."""
    origin = get_canonical_origin(request)
    graph = _base_nodes(
        origin, pickup_locations=pickup_locations, fleet_summary=fleet_summary
    )
    car_list = list(cars) if cars else []
    if car_list:
        graph.append(
            _build_car_list_node(
                origin, car_list, "LCR Car Rentals Available Fleet in Bohol"
            )
        )
    return serialize_json_ld({"@context": "https://schema.org", "@graph": graph})


def build_car_detail_json_ld(
    request,
    car: Any,
    pickup_locations: list[Any] | None = None,
    fleet_summary: dict[str, Any] | None = None,
) -> str:
    """Build Car+Product Offer JSON-LD and BreadcrumbList for a vehicle detail page."""
    origin = get_canonical_origin(request)
    car_url = _car_detail_url(origin, car)
    brand_label = car.get_brand_display()
    category_label = car.get_category_display()
    trans_label = car.get_transmission_display()
    fuel_label = car.get_fuel_type_display()

    description = (
        f"Rent the {car.name} ({brand_label} {category_label}, {trans_label}, {fuel_label},"
        f" {car.seats} seats) in Bohol for ₱{car.price:,.0f}/day with LCR Car Rentals."
    )
    if car.driver_available:
        description += (
            f" Self-drive or optional driver service (₱{car.driver_price_per_day:,.0f}/day"
            f" weekdays, ₱{car.driver_weekend_rate:,.0f}/day weekends)."
        )

    vehicle_node: dict[str, Any] = {
        "@type": ["Car", "Product"],
        "@id": f"{car_url}#vehicle",
        "name": car.name,
        "url": car_url,
        "description": description,
        "image": _car_image_url(origin, car),
        "brand": {"@type": "Brand", "name": brand_label},
        "bodyType": category_label,
        "vehicleTransmission": trans_label,
        "fuelType": fuel_label,
        "vehicleSeatingCapacity": car.seats,
        "offers": _build_vehicle_offer(origin, car, car_url),
    }

    if car.driver_available:
        vehicle_node["additionalProperty"] = [
            {
                "@type": "PropertyValue",
                "name": "Driver Service Weekday Rate",
                "value": f"₱{car.driver_price_per_day:,.2f}/day",
            },
            {
                "@type": "PropertyValue",
                "name": "Driver Service Weekend Rate",
                "value": f"₱{car.driver_weekend_rate:,.2f}/day",
            },
        ]

    breadcrumbs = [
        ("Home", "/"),
        (f"{category_label} Rentals", f"/fleet/category/{car.category}/"),
        (car.name, f"/fleet/{car.slug}/"),
    ]
    graph = _base_nodes(
        origin, pickup_locations=pickup_locations, fleet_summary=fleet_summary
    )
    graph.append(vehicle_node)
    bc_node = _build_breadcrumbs_node(origin, breadcrumbs)
    if bc_node:
        graph.append(bc_node)
    return serialize_json_ld({"@context": "https://schema.org", "@graph": graph})


def build_collection_json_ld(
    request,
    title: str,
    description: str,
    canonical_url: str,
    cars: list[Any],
    breadcrumbs: list[tuple[str, str]] | None = None,
    pickup_locations: list[Any] | None = None,
    fleet_summary: dict[str, Any] | None = None,
) -> str:
    """Build CollectionPage + ItemList + BreadcrumbList JSON-LD for category/brand pages."""
    origin = get_canonical_origin(request)
    car_list = list(cars) if cars else []
    graph = _base_nodes(
        origin, pickup_locations=pickup_locations, fleet_summary=fleet_summary
    )
    graph.append(
        {
            "@type": "CollectionPage",
            "name": title,
            "description": description,
            "url": _abs_url(origin, canonical_url),
            "isPartOf": {"@id": f"{origin}/#website"},
            "about": {"@id": f"{origin}/#business"},
        }
    )
    if car_list:
        graph.append(_build_car_list_node(origin, car_list, title))
    bc_node = _build_breadcrumbs_node(origin, breadcrumbs)
    if bc_node:
        graph.append(bc_node)
    return serialize_json_ld({"@context": "https://schema.org", "@graph": graph})


def build_services_json_ld(
    request,
    pickup_locations: list[Any] | None = None,
    fleet_summary: dict[str, Any] | None = None,
    breadcrumbs: list[tuple[str, str]] | None = None,
) -> str:
    """Build Service + OfferCatalog JSON-LD for the /services/ page."""
    origin = get_canonical_origin(request)
    biz = get_business_info()
    valid_until = _price_valid_until()

    self_drive_offer: dict[str, Any] = {
        "@type": "Offer",
        "name": "Self-Drive Car Rental in Bohol",
        "description": (
            "Daily self-drive rentals across Sedans, SUVs, Vans, and Trucks with"
            " valid government ID and driver's license verification."
        ),
        "priceCurrency": "PHP",
        "priceValidUntil": valid_until,
        "seller": {"@id": f"{origin}/#business"},
        "url": f"{origin}/",
    }
    if fleet_summary and fleet_summary.get("min_price") is not None:
        min_price_str = f"{fleet_summary['min_price']:.2f}"
        self_drive_offer["price"] = min_price_str
        self_drive_offer["priceSpecification"] = {
            "@type": "UnitPriceSpecification",
            "minPrice": min_price_str,
            "maxPrice": f"{fleet_summary['max_price']:.2f}",
            "priceCurrency": "PHP",
            "unitCode": "DAY",
            "unitText": "day",
        }

    weekday_str = f"{biz['driver_weekday_rate']:.2f}"
    weekend_str = f"{biz['driver_weekend_rate']:.2f}"
    chauffeur_weekday_offer = {
        "@type": "Offer",
        "name": "With-Driver (Chauffeur) Service — Weekday",
        "description": (
            f"Optional professional driver add-on in Bohol at"
            f" ₱{biz['driver_weekday_rate']:,}/day on weekdays."
        ),
        "price": weekday_str,
        "priceCurrency": "PHP",
        "priceValidUntil": valid_until,
        "seller": {"@id": f"{origin}/#business"},
        "url": f"{origin}/services/",
        "priceSpecification": {
            "@type": "UnitPriceSpecification",
            "price": weekday_str,
            "priceCurrency": "PHP",
            "unitCode": "DAY",
            "unitText": "day",
        },
    }
    chauffeur_weekend_offer = {
        "@type": "Offer",
        "name": "With-Driver (Chauffeur) Service — Weekend",
        "description": (
            f"Optional professional driver add-on in Bohol at"
            f" ₱{biz['driver_weekend_rate']:,}/day on weekends."
        ),
        "price": weekend_str,
        "priceCurrency": "PHP",
        "priceValidUntil": valid_until,
        "seller": {"@id": f"{origin}/#business"},
        "url": f"{origin}/services/",
        "priceSpecification": {
            "@type": "UnitPriceSpecification",
            "price": weekend_str,
            "priceCurrency": "PHP",
            "unitCode": "DAY",
            "unitText": "day",
        },
    }
    long_term_offer = {
        "@type": "Offer",
        "name": "Long-Term Rentals & Bohol-Panglao Airport / Tagbilaran Pickup",
        "description": (
            "Extended multi-day rentals and scheduled pickups at designated Tagbilaran,"
            " Dauis, Panglao, and airport pickup locations with return at our main Bohol rental office."
        ),
        "priceCurrency": "PHP",
        "priceValidUntil": valid_until,
        "seller": {"@id": f"{origin}/#business"},
        "url": f"{origin}/services/",
    }

    graph = _base_nodes(
        origin, pickup_locations=pickup_locations, fleet_summary=fleet_summary
    )
    graph.extend(
        [
            {
                "@type": "WebPage",
                "name": "Car Rental Services in Bohol | Self-Drive & With-Driver | LCR",
                "url": f"{origin}/services/",
                "isPartOf": {"@id": f"{origin}/#website"},
                "about": {"@id": f"{origin}/#business"},
            },
            {
                "@type": "Service",
                "@id": f"{origin}/services/#service",
                "name": "LCR Car Rentals — Self-Drive & Chauffeur Services",
                "serviceType": "Car Rental Service",
                "provider": {"@id": f"{origin}/#business"},
                "areaServed": {
                    "@type": "City",
                    "name": f"{biz['city']}, {biz['region']}, {biz['country']}",
                },
                "hasOfferCatalog": {
                    "@type": "OfferCatalog",
                    "name": "LCR Car Rentals Service Catalog",
                    "itemListElement": [
                        self_drive_offer,
                        chauffeur_weekday_offer,
                        chauffeur_weekend_offer,
                        long_term_offer,
                    ],
                },
            },
        ]
    )
    bc_node = _build_breadcrumbs_node(
        origin, breadcrumbs or [("Home", "/"), ("Services", "/services/")]
    )
    if bc_node:
        graph.append(bc_node)
    return serialize_json_ld({"@context": "https://schema.org", "@graph": graph})


def build_faq_json_ld(
    request,
    faq_items: list[dict[str, str]],
    breadcrumbs: list[tuple[str, str]] | None = None,
    pickup_locations: list[Any] | None = None,
    fleet_summary: dict[str, Any] | None = None,
) -> str:
    """Build FAQPage + AutoRental + WebSite + BreadcrumbList JSON-LD."""
    origin = get_canonical_origin(request)
    graph = _base_nodes(
        origin, pickup_locations=pickup_locations, fleet_summary=fleet_summary
    )
    graph.append(
        {
            "@type": "FAQPage",
            "url": f"{origin}/faq/",
            "isPartOf": {"@id": f"{origin}/#website"},
            "about": {"@id": f"{origin}/#business"},
            "mainEntity": [
                {
                    "@type": "Question",
                    "name": item["question"],
                    "acceptedAnswer": {
                        "@type": "Answer",
                        "text": item["answer"],
                    },
                }
                for item in faq_items
            ],
        }
    )
    bc_node = _build_breadcrumbs_node(origin, breadcrumbs)
    if bc_node:
        graph.append(bc_node)
    return serialize_json_ld({"@context": "https://schema.org", "@graph": graph})


def build_webpage_json_ld(
    request,
    page_type: str,
    title: str,
    description: str,
    canonical_url: str,
    breadcrumbs: list[tuple[str, str]] | None = None,
    pickup_locations: list[Any] | None = None,
    fleet_summary: dict[str, Any] | None = None,
) -> str:
    """Build WebPage / AboutPage JSON-LD with complete base graph and breadcrumbs."""
    origin = get_canonical_origin(request)
    graph = _base_nodes(
        origin, pickup_locations=pickup_locations, fleet_summary=fleet_summary
    )
    graph.append(
        {
            "@type": page_type or "WebPage",
            "name": title,
            "description": description,
            "url": _abs_url(origin, canonical_url),
            "isPartOf": {"@id": f"{origin}/#website"},
            "about": {"@id": f"{origin}/#business"},
        }
    )
    bc_node = _build_breadcrumbs_node(origin, breadcrumbs)
    if bc_node:
        graph.append(bc_node)
    return serialize_json_ld({"@context": "https://schema.org", "@graph": graph})
