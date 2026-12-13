"""Shared cache-based rate limiting for authentication endpoints."""

import hashlib

from django.conf import settings
from django.core.cache import cache


def get_client_ip(request) -> str:
    """Extract client IP using trusted rightmost X-Forwarded-For hops, or REMOTE_ADDR."""
    trusted_hops = int(getattr(settings, "TRUSTED_PROXY_COUNT", 0) or 0)
    if trusted_hops > 0:
        forwarded_for = request.META.get("HTTP_X_FORWARDED_FOR", "")
        hops = [ip.strip() for ip in forwarded_for.split(",") if ip.strip()]
        if len(hops) >= trusted_hops:
            return hops[-trusted_hops]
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
    """Enforce fixed-window rate limits by IP, (IP, identifier) pair, and distinct-IP spread."""
    client_ip = get_client_ip(request)
    ip_key = f"rl:{scope}:ip:{client_ip}"
    normalized_id = (identifier or "").strip().lower()
    id_hash = (
        hashlib.sha256(normalized_id.encode("utf-8")).hexdigest()[:32]
        if normalized_id
        else ""
    )
    pair_key = f"rl:{scope}:pair:{client_ip}:{id_hash}" if id_hash else None
    global_id_key = f"rl:{scope}:id:{id_hash}" if id_hash else None

    if cache.get(ip_key, 0) >= ip_limit:
        return True
    if pair_key and cache.get(pair_key, 0) >= id_limit:
        return True
    if global_id_key and cache.get(global_id_key, 0) >= id_limit:
        return True

    _increment_key(ip_key, period)
    if pair_key and global_id_key:
        # Atomically track whether this IP has already touched this identifier in the window
        # so one attacker IP can never increment global_id_key past 1 (preventing global lockout DoS).
        is_new_pair = cache.add(pair_key, 0, period)
        try:
            cache.incr(pair_key)
        except ValueError:
            cache.set(pair_key, 1, period)
        if is_new_pair:
            _increment_key(global_id_key, period)
    return False
