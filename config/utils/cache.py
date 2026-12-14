"""Resilient cache helpers that degrade gracefully on Redis/cache errors."""

import logging

from django.core.cache import cache

logger = logging.getLogger(__name__)


def safe_cache_get(key: str, default=None):
    try:
        return cache.get(key, default)
    except Exception as exc:
        logger.warning("Cache get failed for %s: %s", key, exc)
        return default


def safe_cache_set(key: str, value, timeout: int | None) -> None:
    try:
        cache.set(key, value, timeout)
    except Exception as exc:
        logger.warning("Cache set failed for %s: %s", key, exc)


def get_cache_version(key: str) -> int:
    value = safe_cache_get(key)
    return int(value) if isinstance(value, int) else 1


def bump_cache_version(key: str) -> None:
    try:
        cache.incr(key)
    except ValueError:
        safe_cache_set(key, 2, None)
    except Exception as exc:
        logger.warning("Cache version bump failed for %s: %s", key, exc)
