"""
Development settings for local development.
"""

import dj_database_url

from .base import *

DEBUG = True

# ngrok tunnels are a development-only convenience
CSRF_TRUSTED_ORIGINS = list(CSRF_TRUSTED_ORIGINS) + [
    "https://*.ngrok-free.app",
    "https://*.ngrok.io",
    "https://*.ngrok-free.dev",
]

# django_browser_reload is a local development tool only
if "django_browser_reload" not in INSTALLED_APPS:
    INSTALLED_APPS = list(INSTALLED_APPS) + ["django_browser_reload"]

if "django_browser_reload.middleware.BrowserReloadMiddleware" not in MIDDLEWARE:
    MIDDLEWARE = list(MIDDLEWARE) + [
        "django_browser_reload.middleware.BrowserReloadMiddleware"
    ]


DATABASES = {
    "default": dj_database_url.config(
        default="postgresql://shawn:151815@localhost:5432/car_rental_db",
        conn_max_age=600,
        conn_health_checks=True,
    )
}

if USE_CLOUDINARY:
    STORAGES = {
        **STORAGES,
        "default": {
            "BACKEND": "cloudinary_storage.storage.MediaCloudinaryStorage",
        },
        "private_documents": {
            "BACKEND": "apps.users.storage.PrivateCloudinaryStorage",
        },
    }

# Booking auto-cancellation for local development (5 minutes for fast iteration)
BOOKING_EXPIRY_SECONDS = 300
