"""
Test database settings - imports from main settings and overrides database to use test DB.
"""
from .settings import *

# Override database to use test database
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': 'car_rental_db_test',  # Test database
        'USER': 'shawn',
        'PASSWORD': '151815',
        'HOST': 'localhost',
        'PORT': '5432',
    }
}

print(f"⚠️  USING TEST DATABASE: {DATABASES['default']['NAME']}")
