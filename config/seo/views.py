"""Public technical SEO and informational page views."""

from __future__ import annotations

import json
from pathlib import Path

from django.conf import settings
from django.contrib.staticfiles import finders
from django.http import HttpResponse
from django.shortcuts import render
from django.templatetags.static import static
from django.views.decorators.http import require_GET

from .business import (
    build_canonical_url,
    get_business_info,
    get_canonical_origin,
    get_faq_items,
    get_fleet_summary,
    get_pickup_locations,
)
from .schema import build_faq_json_ld, build_services_json_ld, build_webpage_json_ld

_AI_AND_SEARCH_BOTS = (
    "Googlebot",
    "Bingbot",
    "OAI-SearchBot",
    "ChatGPT-User",
    "GPTBot",
    "PerplexityBot",
    "Perplexity-User",
    "ClaudeBot",
    "Claude-SearchBot",
    "Applebot",
    "Applebot-Extended",
    "DuckDuckBot",
)

_DISALLOW_PATHS = (
    "/admin/",
    "/admin_panel/",
    "/accounts/",
    "/users/profile/",
    "/users/documents/",
    "/users/notifications/",
    "/bookings/",
    "/rentals/filter-cars/",
    "/rentals/search-cars/",
    "/rentals/book-car/",
    "/rentals/drivers/",
    "/healthz",
)

_FAVICON_BYTES: bytes | None = None


def _load_favicon_bytes() -> bytes:
    global _FAVICON_BYTES
    if _FAVICON_BYTES is not None:
        return _FAVICON_BYTES

    found = finders.find("img/seo/favicon.ico")
    path = (
        Path(found)
        if found
        else settings.BASE_DIR / "static" / "img" / "seo" / "favicon.ico"
    )
    _FAVICON_BYTES = path.read_bytes() if path.exists() else b""
    return _FAVICON_BYTES


@require_GET
def robots_txt(request):
    """Serve robots.txt explicitly allowing search & AI bots on public routes."""
    origin = get_canonical_origin(request)
    disallow_lines = [f"Disallow: {p}" for p in _DISALLOW_PATHS]

    blocks: list[str] = []
    for bot in _AI_AND_SEARCH_BOTS:
        blocks.append("\n".join([f"User-agent: {bot}", "Allow: /", *disallow_lines]))

    blocks.append("\n".join(["User-agent: *", "Allow: /", *disallow_lines]))
    blocks.append(
        "\n".join(
            [
                f"Sitemap: {origin}/sitemap.xml",
                f"# LLMs.txt: {origin}/llms.txt",
                f"# LLMs-Full: {origin}/llms-full.txt",
            ]
        )
    )

    return HttpResponse(
        "\n\n".join(blocks) + "\n",
        content_type="text/plain; charset=utf-8",
        headers={"Cache-Control": "public, max-age=3600"},
    )


@require_GET
def favicon_ico(request):
    """Serve root /favicon.ico with long-lived public cache headers."""
    data = _load_favicon_bytes()
    return HttpResponse(
        data,
        content_type="image/x-icon",
        headers={"Cache-Control": "public, max-age=86400"},
    )


@require_GET
def site_webmanifest(request):
    """Serve Web App Manifest referencing branded PNG icons."""
    biz = get_business_info()
    manifest = {
        "name": biz["name"],
        "short_name": biz["short_name"],
        "description": biz["tagline"],
        "start_url": "/",
        "display": "standalone",
        "background_color": "#ffffff",
        "theme_color": "#2563eb",
        "icons": [
            {
                "src": static("img/seo/icon-192.png"),
                "sizes": "192x192",
                "type": "image/png",
            },
            {
                "src": static("img/seo/icon-512.png"),
                "sizes": "512x512",
                "type": "image/png",
                "purpose": "any maskable",
            },
        ],
    }
    return HttpResponse(
        json.dumps(manifest, indent=2),
        content_type="application/manifest+json; charset=utf-8",
        headers={"Cache-Control": "public, max-age=86400"},
    )


@require_GET
def about_page(request):
    """Public canonical About Us page for LCR Car Rentals Cebu City."""
    pickup_locations = get_pickup_locations()
    fleet_summary = get_fleet_summary()
    canonical_url = build_canonical_url(request, "/about/")
    page_title = "About LCR Car Rentals | Trusted Car Rental in Cebu City Since 2020"
    meta_description = (
        "Learn about LCR Car Rentals in Cebu City, Philippines — serving locals, business"
        " travelers, and tourists since 2020 with self-drive and with-driver vehicles."
    )
    breadcrumbs = [("Home", "/"), ("About Us", "/about/")]
    return render(
        request,
        "seo/about.html",
        {
            "pickup_locations": pickup_locations,
            "fleet_summary": fleet_summary,
            "breadcrumbs": breadcrumbs,
            "page_title": page_title,
            "meta_description": meta_description,
            "canonical_url": canonical_url,
            "seo_json_ld": build_webpage_json_ld(
                request,
                "AboutPage",
                page_title,
                meta_description,
                canonical_url,
                breadcrumbs,
                pickup_locations=pickup_locations,
                fleet_summary=fleet_summary,
            ),
        },
    )


@require_GET
def services_page(request):
    """Public Services & Chauffeur Rates page with Service + OfferCatalog JSON-LD."""
    pickup_locations = get_pickup_locations()
    fleet_summary = get_fleet_summary()
    canonical_url = build_canonical_url(request, "/services/")
    page_title = "Car Rental Services in Cebu City | Self-Drive & With-Driver | LCR"
    meta_description = (
        "Explore LCR Car Rentals services in Cebu City: self-drive rentals, optional"
        " chauffeur service (₱1,500/day weekday, ₱2,000/day weekend), and Cebu pickup points."
    )
    breadcrumbs = [("Home", "/"), ("Services", "/services/")]
    return render(
        request,
        "seo/services.html",
        {
            "pickup_locations": pickup_locations,
            "fleet_summary": fleet_summary,
            "breadcrumbs": breadcrumbs,
            "page_title": page_title,
            "meta_description": meta_description,
            "canonical_url": canonical_url,
            "seo_json_ld": build_services_json_ld(
                request,
                pickup_locations=pickup_locations,
                fleet_summary=fleet_summary,
                breadcrumbs=breadcrumbs,
            ),
        },
    )


@require_GET
def faq_page(request):
    """Public Cebu Car Rental FAQ page with FAQPage JSON-LD."""
    pickup_locations = get_pickup_locations()
    fleet_summary = get_fleet_summary()
    faq_items = get_faq_items(
        fleet_summary=fleet_summary, pickup_locations=pickup_locations
    )
    canonical_url = build_canonical_url(request, "/faq/")
    page_title = "Cebu Car Rental FAQ | Rates, Requirements & Policies | LCR Car Rentals"
    meta_description = (
        "Answers to frequently asked questions about renting a car in Cebu City with LCR"
        " Car Rentals: PHP daily rates, driver fees, valid IDs, GCash/counter payment, and policies."
    )
    breadcrumbs = [("Home", "/"), ("FAQ", "/faq/")]
    return render(
        request,
        "seo/faq.html",
        {
            "pickup_locations": pickup_locations,
            "fleet_summary": fleet_summary,
            "faq_items": faq_items,
            "breadcrumbs": breadcrumbs,
            "page_title": page_title,
            "meta_description": meta_description,
            "canonical_url": canonical_url,
            "seo_json_ld": build_faq_json_ld(
                request,
                faq_items,
                breadcrumbs,
                pickup_locations=pickup_locations,
                fleet_summary=fleet_summary,
            ),
        },
    )


@require_GET
def terms_page(request):
    """Public Terms & Conditions page matching checkout rental rules."""
    pickup_locations = get_pickup_locations()
    fleet_summary = get_fleet_summary()
    canonical_url = build_canonical_url(request, "/terms/")
    page_title = "Terms & Conditions | LCR Car Rentals Cebu City"
    meta_description = (
        "Read LCR Car Rentals Terms & Conditions covering our no-refund policy, valid"
        " driver's license requirements, full-to-full fuel rules, late returns, and damages."
    )
    breadcrumbs = [("Home", "/"), ("Terms & Conditions", "/terms/")]
    return render(
        request,
        "seo/terms.html",
        {
            "pickup_locations": pickup_locations,
            "fleet_summary": fleet_summary,
            "breadcrumbs": breadcrumbs,
            "page_title": page_title,
            "meta_description": meta_description,
            "canonical_url": canonical_url,
            "seo_json_ld": build_webpage_json_ld(
                request,
                "WebPage",
                page_title,
                meta_description,
                canonical_url,
                breadcrumbs,
                pickup_locations=pickup_locations,
                fleet_summary=fleet_summary,
            ),
        },
    )


@require_GET
def privacy_page(request):
    """Public Privacy Policy page covering accounts, private ID docs, and PayMongo."""
    pickup_locations = get_pickup_locations()
    fleet_summary = get_fleet_summary()
    canonical_url = build_canonical_url(request, "/privacy/")
    page_title = "Privacy Policy | LCR Car Rentals Cebu City"
    meta_description = (
        "Learn how LCR Car Rentals protects your account information, government ID and"
        " driver's license verification documents, and PayMongo payment records."
    )
    breadcrumbs = [("Home", "/"), ("Privacy Policy", "/privacy/")]
    return render(
        request,
        "seo/privacy.html",
        {
            "pickup_locations": pickup_locations,
            "fleet_summary": fleet_summary,
            "breadcrumbs": breadcrumbs,
            "page_title": page_title,
            "meta_description": meta_description,
            "canonical_url": canonical_url,
            "seo_json_ld": build_webpage_json_ld(
                request,
                "WebPage",
                page_title,
                meta_description,
                canonical_url,
                breadcrumbs,
                pickup_locations=pickup_locations,
                fleet_summary=fleet_summary,
            ),
        },
    )
