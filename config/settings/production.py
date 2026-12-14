"""
Production settings for deployment.
"""

import os

import cloudinary
import dj_database_url
from django.core.exceptions import ImproperlyConfigured

from .base import *

DEBUG = False


def _required_env(name):
    value = os.environ.get(name, "").strip()
    if not value:
        raise ImproperlyConfigured(f"{name} environment variable is required in production.")
    return value


# Fail fast on missing secrets/storage/hosts instead of failing at runtime
SECRET_KEY = _required_env("SECRET_KEY")

_database_url = _required_env("DATABASE_URL")
_default_conn_max_age = 0 if "-pooler" in _database_url else 60
DATABASES = {
    "default": dj_database_url.parse(
        _database_url,
        conn_max_age=int(os.environ.get("DB_CONN_MAX_AGE", str(_default_conn_max_age))),
        conn_health_checks=True,
    )
}
DATABASES["default"]["DISABLE_SERVER_SIDE_CURSORS"] = True

CLOUDINARY_STORAGE = {
    "CLOUD_NAME": _required_env("CLOUDINARY_CLOUD_NAME"),
    "API_KEY": _required_env("CLOUDINARY_API_KEY"),
    "API_SECRET": _required_env("CLOUDINARY_API_SECRET"),
}
cloudinary.config(
    cloud_name=CLOUDINARY_STORAGE["CLOUD_NAME"],
    api_key=CLOUDINARY_STORAGE["API_KEY"],
    api_secret=CLOUDINARY_STORAGE["API_SECRET"],
    secure=True,
)

ALLOWED_HOSTS = [h.strip() for h in _required_env("ALLOWED_HOSTS").split(",") if h.strip()]
if not ALLOWED_HOSTS or any("*" in h for h in ALLOWED_HOSTS):
    raise ImproperlyConfigured("ALLOWED_HOSTS must list explicit hosts (no wildcards) in production.")

# Only explicit production domains are trusted for CSRF (no ngrok/onrender wildcards)
CSRF_TRUSTED_ORIGINS = [f"https://{h}" for h in ALLOWED_HOSTS] + [
    o.strip()
    for o in os.environ.get("CSRF_TRUSTED_ORIGINS", "").split(",")
    if o.strip() and "*" not in o
]

STORAGES = {
    **STORAGES,
    "default": {
        "BACKEND": "cloudinary_storage.storage.MediaCloudinaryStorage",
    },
    "private_documents": {
        "BACKEND": "apps.users.storage.PrivateCloudinaryStorage",
    },
    "staticfiles": {
        "BACKEND": "config.utils.storage.IgnoreMissingSourceMapStorage",
    },
}
STATICFILES_STORAGE = STORAGES["staticfiles"]["BACKEND"]
WHITENOISE_MAX_AGE = int(os.environ.get("WHITENOISE_MAX_AGE", "31536000"))

# SSL, HSTS, and Cookie Security
# Strict SSL redirect enabled by default; can be disabled via env var if required
SECURE_SSL_REDIRECT = os.environ.get("SECURE_SSL_REDIRECT", "True").lower() in (
    "true",
    "1",
    "t",
)
SECURE_REDIRECT_EXEMPT = [r"^healthz$"]

SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True

SECURE_HSTS_SECONDS = int(os.environ.get("SECURE_HSTS_SECONDS", "31536000"))
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = True

# Production Logging
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "verbose": {
            "format": "[{asctime}] {levelname} {name} {process:d} {thread:d} {message}",
            "style": "{",
        },
        "simple": {
            "format": "{levelname} {message}",
            "style": "{",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "verbose",
        },
    },
    "root": {
        "handlers": ["console"],
        "level": "INFO",
    },
    "loggers": {
        "django": {
            "handlers": ["console"],
            "level": os.environ.get("DJANGO_LOG_LEVEL", "INFO"),
            "propagate": False,
        },
    },
}

# Production booking expiry: 24 hours to give customers time to pay
BOOKING_EXPIRY_SECONDS = 86400

# Reverse proxy hop count (defaults to 1 behind Render/reverse proxy)
TRUSTED_PROXY_COUNT = int(os.environ.get("TRUSTED_PROXY_COUNT", "1"))

# Shared Redis cache & cached_db sessions when REDIS_URL is configured
REDIS_URL = os.environ.get("REDIS_URL", "").strip()
if REDIS_URL:
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.redis.RedisCache",
            "LOCATION": REDIS_URL,
            "OPTIONS": {
                "max_connections": int(os.environ.get("REDIS_MAX_CONNECTIONS", "10")),
                "socket_connect_timeout": 2,
                "socket_timeout": 2,
                "retry_on_timeout": True,
            },
        }
    }
    SESSION_ENGINE = "django.contrib.sessions.backends.cached_db"
    SESSION_CACHE_ALIAS = "default"
else:
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "car-rental-default",
        }
    }
    SESSION_ENGINE = "django.contrib.sessions.backends.db"
