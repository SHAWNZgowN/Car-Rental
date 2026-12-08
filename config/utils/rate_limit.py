"""Shared cache-based rate limiting for authentication endpoints."""

import hashlib

from django.core.cache import cache


def get_client_ip(request) -> str:
    """Extract client IP from X-Forwarded-For or REMOTE_ADDR."""
    forwarded_for = request.META.get("HTTP_X_FORWARDED_FOR", "")
    if forwarded_for:
        first_ip = forwarded_for.split(",")[0].strip()
        if first_ip:
            return first_ip
    return request.META.get("REMOTE_ADDR", "unknown")


def _increment_key(key: str, period: int) -> None:
    cache.add(key, 0, period)
    try:
        cache.incr(key)
    except ValueError:
        cache.set(key, 1, period)


def is_rate_limited(
    request,
    scope: str,
    identifier: str = "",
    *,
    ip_limit: int = 10,
    id_limit: int = 5,
    period: int = 300,
) -> bool:
    """Enforce fixed-window rate limits by client IP and account identifier."""
    # ponytail: uses Django cache (LocMem in single-process dev/test); configure shared Redis cache for multi-worker enforcement.
    ip_key = f"rl:{scope}:ip:{get_client_ip(request)}"
    normalized_id = (identifier or "").strip().lower()
    id_key = (
        f"rl:{scope}:id:{hashlib.sha256(normalized_id.encode('utf-8')).hexdigest()[:32]}"
        if normalized_id
        else None
    )

    if cache.get(ip_key, 0) >= ip_limit:
        return True
    if id_key and cache.get(id_key, 0) >= id_limit:
        return True

    _increment_key(ip_key, period)
    if id_key:
        _increment_key(id_key, period)
    return False
