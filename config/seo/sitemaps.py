"""Dynamic XML sitemap with image extensions for public pages and active fleet."""

from __future__ import annotations

import hashlib
import xml.etree.ElementTree as ET
from datetime import date

from django.http import HttpResponse
from django.utils import timezone
from django.utils.http import http_date
from django.views.decorators.http import require_GET

from apps.rentals.models import Car
from apps.rentals.templatetags.media_tags import optimize_car_image
from config.utils.cache import get_cache_version, safe_cache_get, safe_cache_set

from .business import CATALOG_VER_KEY, get_canonical_origin

_SITEMAP_NS = "http://www.sitemaps.org/schemas/sitemap/0.9"
_IMAGE_NS = "http://www.google.com/schemas/sitemap-image/1.1"
_SITEMAP_CACHE_TTL = 300

ET.register_namespace("", _SITEMAP_NS)
ET.register_namespace("image", _IMAGE_NS)

_STATIC_ENTRIES = (
    ("/", "daily", "1.0"),
    ("/services/", "weekly", "0.8"),
    ("/faq/", "weekly", "0.8"),
    ("/about/", "monthly", "0.7"),
    ("/terms/", "monthly", "0.4"),
    ("/privacy/", "monthly", "0.4"),
)


def _abs_image_url(origin: str, car: Car) -> str:
    if not car.image:
        return ""
    try:
        url = car.image.url
    except Exception:
        return ""
    if not url:
        return ""
    optimized = optimize_car_image(url, 1200)
    if optimized.startswith(("https://", "http://")):
        return optimized
    if not optimized.startswith("/"):
        optimized = f"/{optimized}"
    return f"{origin}{optimized}"


def _add_url(
    urlset: ET.Element,
    loc: str,
    *,
    lastmod: str | None = None,
    changefreq: str | None = None,
    priority: str | None = None,
    image_url: str = "",
    image_title: str = "",
) -> None:
    url_el = ET.SubElement(urlset, f"{{{_SITEMAP_NS}}}url")
    ET.SubElement(url_el, f"{{{_SITEMAP_NS}}}loc").text = loc
    if lastmod:
        ET.SubElement(url_el, f"{{{_SITEMAP_NS}}}lastmod").text = lastmod
    if changefreq:
        ET.SubElement(url_el, f"{{{_SITEMAP_NS}}}changefreq").text = changefreq
    if priority:
        ET.SubElement(url_el, f"{{{_SITEMAP_NS}}}priority").text = priority
    if image_url:
        img_el = ET.SubElement(url_el, f"{{{_IMAGE_NS}}}image")
        ET.SubElement(img_el, f"{{{_IMAGE_NS}}}loc").text = image_url
        if image_title:
            ET.SubElement(img_el, f"{{{_IMAGE_NS}}}title").text = image_title


def _cache_key(origin: str) -> str:
    ver = get_cache_version(CATALOG_VER_KEY)
    origin_hash = hashlib.sha256(origin.encode()).hexdigest()[:16]
    return f"seo:sitemap:v{ver}:{origin_hash}"


@require_GET
def sitemap_xml(request):
    """Serve cached XML sitemap with ETag and Last-Modified headers."""
    origin = get_canonical_origin(request)
    key = _cache_key(origin)
    cached = safe_cache_get(key)
    if cached is not None:
        xml_bytes, etag, last_modified = cached
    else:
        cars = list(
            Car.objects.with_bookable_instances()
            .only(
                "id",
                "slug",
                "name",
                "brand",
                "category",
                "image",
                "updated_at",
            )
            .order_by("brand", "name")
        )

        latest_dt = max((c.updated_at for c in cars), default=timezone.now())
        latest_lastmod = (
            latest_dt.strftime("%Y-%m-%d") if cars else date.today().isoformat()
        )
        last_modified = http_date(latest_dt.timestamp())

        urlset = ET.Element(f"{{{_SITEMAP_NS}}}urlset")

        for path, freq, prio in _STATIC_ENTRIES:
            _add_url(
                urlset,
                f"{origin}{path}",
                lastmod=latest_lastmod if path == "/" else None,
                changefreq=freq,
                priority=prio,
            )

        category_lastmods: dict[str, str] = {}
        brand_lastmods: dict[str, str] = {}
        for car in cars:
            lm = car.updated_at.strftime("%Y-%m-%d")
            if car.category:
                category_lastmods[car.category] = max(
                    category_lastmods.get(car.category, lm), lm
                )
            if car.brand:
                brand_lastmods[car.brand] = max(brand_lastmods.get(car.brand, lm), lm)

        for cat_slug in sorted(category_lastmods):
            _add_url(
                urlset,
                f"{origin}/fleet/category/{cat_slug}/",
                lastmod=category_lastmods[cat_slug],
                changefreq="daily",
                priority="0.8",
            )

        for brand_slug in sorted(brand_lastmods):
            _add_url(
                urlset,
                f"{origin}/fleet/brand/{brand_slug}/",
                lastmod=brand_lastmods[brand_slug],
                changefreq="daily",
                priority="0.8",
            )

        for car in cars:
            if not car.slug:
                continue
            _add_url(
                urlset,
                f"{origin}/fleet/{car.slug}/",
                lastmod=car.updated_at.strftime("%Y-%m-%d"),
                changefreq="daily",
                priority="0.9",
                image_url=_abs_image_url(origin, car),
                image_title=f"{car.name} — {car.get_brand_display()} Rental in Cebu City",
            )

        xml_bytes = ET.tostring(urlset, encoding="utf-8", xml_declaration=True)
        etag = f'"{hashlib.sha256(xml_bytes).hexdigest()[:24]}"'
        safe_cache_set(key, (xml_bytes, etag, last_modified), _SITEMAP_CACHE_TTL)

    return HttpResponse(
        xml_bytes,
        content_type="application/xml; charset=utf-8",
        headers={
            "Cache-Control": "public, max-age=300, stale-while-revalidate=600",
            "ETag": etag,
            "Last-Modified": last_modified,
        },
    )
