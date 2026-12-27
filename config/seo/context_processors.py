"""Template context processor exposing lightweight, zero-DB-query SEO defaults."""

from __future__ import annotations

from typing import Any

from django.templatetags.static import static

from .business import build_canonical_url, get_business_info, get_canonical_origin
from .schema import build_base_graph


def seo_defaults(request) -> dict[str, Any]:
    """Provide default SEO context to all templates with zero DB queries."""
    origin = get_canonical_origin(request)
    og_path = static("img/seo/og-default.png")
    default_og_image = (
        og_path
        if og_path.startswith(("https://", "http://"))
        else f"{origin}{og_path if og_path.startswith('/') else '/' + og_path}"
    )

    return {
        "seo_business": get_business_info(),
        "seo_canonical_origin": origin,
        "seo_canonical_url": build_canonical_url(request),
        "seo_default_og_image": default_og_image,
        "seo_base_json_ld": build_base_graph(request),
    }
