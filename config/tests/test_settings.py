import importlib
from pathlib import Path

from django.test import SimpleTestCase


class SettingsModulesAndBaseDirTests(SimpleTestCase):
    """Seam 1: Verify split settings modules exist and resolve BASE_DIR to repo root."""

    def test_base_settings_module_exists_and_resolves_base_dir(self):
        mod = importlib.import_module("config.settings.base")
        self.assertTrue(hasattr(mod, "BASE_DIR"))
        self.assertIsInstance(mod.BASE_DIR, Path)
        self.assertTrue((mod.BASE_DIR / "manage.py").exists())
        self.assertTrue((mod.BASE_DIR / "config").is_dir())

    def test_development_settings_resolves_base_dir(self):
        mod = importlib.import_module("config.settings.development")
        self.assertTrue(hasattr(mod, "BASE_DIR"))
        self.assertTrue((mod.BASE_DIR / "manage.py").exists())

    def test_production_settings_resolves_base_dir(self):
        mod = importlib.import_module("config.settings.production")
        self.assertTrue(hasattr(mod, "BASE_DIR"))
        self.assertTrue((mod.BASE_DIR / "manage.py").exists())

    def test_test_settings_resolves_base_dir(self):
        mod = importlib.import_module("config.settings.test")
        self.assertTrue(hasattr(mod, "BASE_DIR"))
        self.assertTrue((mod.BASE_DIR / "manage.py").exists())


class EnvironmentSettingsInvariantsTests(SimpleTestCase):
    """Seam 2: Verify environment-specific settings invariants."""

    def test_development_invariants(self):
        dev = importlib.import_module("config.settings.development")
        self.assertTrue(dev.DEBUG)
        self.assertIn("django_browser_reload", dev.INSTALLED_APPS)
        self.assertIn(
            "django_browser_reload.middleware.BrowserReloadMiddleware", dev.MIDDLEWARE
        )
        self.assertEqual(dev.BOOKING_EXPIRY_SECONDS, 300)

    def test_production_invariants(self):
        prod = importlib.import_module("config.settings.production")
        self.assertFalse(prod.DEBUG)
        self.assertNotIn("django_browser_reload", prod.INSTALLED_APPS)
        self.assertNotIn(
            "django_browser_reload.middleware.BrowserReloadMiddleware", prod.MIDDLEWARE
        )
        self.assertTrue(prod.SECURE_SSL_REDIRECT)
        self.assertTrue(prod.SESSION_COOKIE_SECURE)
        self.assertTrue(prod.CSRF_COOKIE_SECURE)
        self.assertGreater(prod.SECURE_HSTS_SECONDS, 0)
        self.assertTrue(prod.SECURE_HSTS_INCLUDE_SUBDOMAINS)
        self.assertTrue(prod.SECURE_HSTS_PRELOAD)
        self.assertIn("console", prod.LOGGING["handlers"])
        self.assertEqual(prod.BOOKING_EXPIRY_SECONDS, 86400)

    def test_test_invariants(self):
        test = importlib.import_module("config.settings.test")
        self.assertFalse(test.DEBUG)
        self.assertIn(
            "django.contrib.auth.hashers.MD5PasswordHasher", test.PASSWORD_HASHERS
        )
        self.assertNotIn("django_browser_reload", test.INSTALLED_APPS)
        self.assertNotIn(
            "django_browser_reload.middleware.BrowserReloadMiddleware", test.MIDDLEWARE
        )
        self.assertEqual(
            test.STORAGES["default"]["BACKEND"],
            "django.core.files.storage.FileSystemStorage",
        )
        self.assertIn("car_rental_db_test", test.DATABASES["default"]["NAME"])


class EntryPointSettingsDefaultsTests(SimpleTestCase):
    """Seam 3: Verify manage.py, wsgi.py, and asgi.py default to config.settings.development."""

    def test_manage_py_defaults_to_development_settings(self):
        manage_py_path = Path(__file__).resolve().parent.parent.parent / "manage.py"
        content = manage_py_path.read_text(encoding="utf-8")
        self.assertTrue(
            "os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.development')"
            in content
            or 'os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.development")'
            in content,
        )

    def test_manage_py_routes_test_command_to_test_settings(self):
        manage_py_path = Path(__file__).resolve().parent.parent.parent / "manage.py"
        content = manage_py_path.read_text(encoding="utf-8")
        self.assertTrue(
            "os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.test')"
            in content
            or 'os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.test")'
            in content,
        )

    def test_wsgi_py_defaults_to_development_settings(self):
        wsgi_py_path = Path(__file__).resolve().parent.parent / "wsgi.py"
        content = wsgi_py_path.read_text(encoding="utf-8")
        self.assertTrue(
            "os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.development')"
            in content
            or 'os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.development")'
            in content,
        )

    def test_asgi_py_defaults_to_development_settings(self):
        asgi_py_path = Path(__file__).resolve().parent.parent / "asgi.py"
        content = asgi_py_path.read_text(encoding="utf-8")
        self.assertTrue(
            "os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.development')"
            in content
            or 'os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.development")'
            in content,
        )
