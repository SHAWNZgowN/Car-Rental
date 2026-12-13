"""
Test settings for running unit and integration tests.
"""

import os

from .base import *

DEBUG = False

# Fast password hashers for faster test execution
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.MD5PasswordHasher",
]

# Dedicated test database
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ.get("TEST_DB_NAME", "car_rental_db_test"),
        "USER": os.environ.get("DB_USER", "shawn"),
        "PASSWORD": os.environ.get("DB_PASSWORD", "151815"),
        "HOST": os.environ.get("DB_HOST", "localhost"),
        "PORT": os.environ.get("DB_PORT", "5432"),
    }
}

STORAGES = {
    **STORAGES,
    "private_documents": {
        "BACKEND": "django.core.files.storage.InMemoryStorage",
        "OPTIONS": {"base_url": None},
    },
}

BOOKING_EXPIRY_SECONDS = 300
