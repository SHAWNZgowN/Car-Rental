"""SEO response headers, canonical-host redirect, and anonymous public cache policy."""

from __future__ import annotations

import os

from django.http import HttpResponsePermanentRedirect

from .business import get_canonical_origin

_NOINDEX_NOFOLLOW_PREFIXES = (
    "/admin/",
    "/admin_panel/",
    "/accounts/",
    "/users/",
    "/bookings/",
    "/rentals/book-car/",
    "/rentals/drivers/",
)
_NOINDEX_NOFOLLOW_EXACT = {"/healthz"}
_NOINDEX_FOLLOW_PREFIXES = (
    "/rentals/filter-cars/",
    "/rentals/search-cars/",
)
_PUBLIC_CACHEABLE_EXACT = {
    "/",
    "/about/",
    "/services/",
    "/faq/",
    "/terms/",
    "/privacy/",
    "/robots.txt",
    "/sitemap.xml",
    "/llms.txt",
    "/llms-full.txt",
    "/site.webmanifest",
}
_PUBLIC_CACHEABLE_PREFIXES = ("/fleet/",)
_REDIRECT_STATUSES = {301, 302, 303, 307, 308}


def _normalize_host(raw: str) -> str:
    host = raw.strip().lower()
    for scheme in ("https://", "http://"):
        if host.startswith(scheme):
            host = host[len(scheme) :]
    return host.split("/", 1)[0]


class SEOMiddleware:
    """Apply canonical-host redirects, X-Robots-Tag headers, and public Cache-Control."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        path = request.path

        if path != "/healthz":
            canonical_host = _normalize_host(os.environ.get("CANONICAL_HOST", ""))
            if canonical_host:
                current_host = request.get_host().strip().lower()
                if current_host != canonical_host:
                    target = f"{request.scheme}://{canonical_host}{request.get_full_path()}"
                    return HttpResponsePermanentRedirect(target)

        response = self.get_response(request)

        if response.status_code not in _REDIRECT_STATUSES:
            if path in _NOINDEX_NOFOLLOW_EXACT or path.startswith(
                _NOINDEX_NOFOLLOW_PREFIXES
            ):
                response.setdefault("X-Robots-Tag", "noindex, nofollow")
            elif path.startswith(_NOINDEX_FOLLOW_PREFIXES):
                response.setdefault("X-Robots-Tag", "noindex, follow")

        if path == "/" and response.status_code == 200:
            origin = get_canonical_origin(request)
            response.setdefault(
                "Link", f'<{origin}/llms.txt>; rel="alternate"; type="text/plain"'
            )

        if (
            request.method == "GET"
            and response.status_code == 200
            and "Cache-Control" not in response
            and "Set-Cookie" not in response
            and (
                path in _PUBLIC_CACHEABLE_EXACT
                or path.startswith(_PUBLIC_CACHEABLE_PREFIXES)
            )
        ):
            user = getattr(request, "user", None)
            if not (user is not None and user.is_authenticated):
                response["Cache-Control"] = (
                    "public, max-age=300, stale-while-revalidate=600"
                )

        return response
