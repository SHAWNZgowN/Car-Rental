import importlib
import os
import re
import sys
from pathlib import Path
from unittest.mock import patch

from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase

ROOT = Path(__file__).resolve().parent.parent.parent
PROD_ENV = {
    "SECRET_KEY": "test-secret",
    "DATABASE_URL": "postgres://u:p@localhost:5432/db",
    "CLOUDINARY_CLOUD_NAME": "cloud",
    "CLOUDINARY_API_KEY": "key",
    "CLOUDINARY_API_SECRET": "secret",
    "ALLOWED_HOSTS": "example.com",
}


def load_production(env=None):
    """Import config.settings.production fresh under the given environment."""
    sys.modules.pop("config.settings.production", None)
    with patch.dict(os.environ, PROD_ENV if env is None else env, clear=True):
        return importlib.import_module("config.settings.production")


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
        mod = load_production()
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
        prod = load_production()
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
        self.assertEqual(prod.TRUSTED_PROXY_COUNT, 1)
        self.assertEqual(
            prod.CACHES["default"]["BACKEND"],
            "django.core.cache.backends.locmem.LocMemCache",
        )
        self.assertEqual(prod.SESSION_ENGINE, "django.contrib.sessions.backends.db")

    def test_production_redis_cache_and_cached_db_sessions_when_redis_url_set(self):
        for url in (
            "redis://localhost:6379/1",
            "rediss://default:secret@fake.upstash.io:6379",
        ):
            with self.subTest(url=url):
                prod = load_production({**PROD_ENV, "REDIS_URL": url})
                self.assertEqual(
                    prod.CACHES["default"]["BACKEND"],
                    "django.core.cache.backends.redis.RedisCache",
                )
                self.assertEqual(prod.CACHES["default"]["LOCATION"], url)
                opts = prod.CACHES["default"]["OPTIONS"]
                self.assertEqual(opts["max_connections"], 10)
                self.assertEqual(opts["socket_connect_timeout"], 2)
                self.assertEqual(opts["socket_timeout"], 2)
                self.assertTrue(opts["retry_on_timeout"])
                self.assertEqual(
                    prod.SESSION_ENGINE, "django.contrib.sessions.backends.cached_db"
                )
                self.assertEqual(prod.SESSION_CACHE_ALIAS, "default")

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


class ProductionFailFastTests(SimpleTestCase):
    """Production settings must refuse to start with missing/unsafe config."""

    def test_missing_required_env_raises(self):
        for name in (
            "SECRET_KEY",
            "DATABASE_URL",
            "CLOUDINARY_CLOUD_NAME",
            "CLOUDINARY_API_KEY",
            "CLOUDINARY_API_SECRET",
            "ALLOWED_HOSTS",
        ):
            env = {k: v for k, v in PROD_ENV.items() if k != name}
            with self.subTest(missing=name), self.assertRaises(ImproperlyConfigured):
                load_production(env)

    def test_wildcard_allowed_hosts_raises(self):
        for hosts in ("*", "*.example.com", "example.com,*"):
            with self.subTest(hosts=hosts), self.assertRaises(ImproperlyConfigured):
                load_production({**PROD_ENV, "ALLOWED_HOSTS": hosts})

    def test_csrf_origins_are_explicit_only(self):
        prod = load_production(
            {**PROD_ENV, "CSRF_TRUSTED_ORIGINS": "https://*.ngrok.io,https://extra.com"}
        )
        self.assertEqual(
            prod.CSRF_TRUSTED_ORIGINS, ["https://example.com", "https://extra.com"]
        )

    def test_ngrok_origins_only_in_development(self):
        dev = importlib.import_module("config.settings.development")
        base = importlib.import_module("config.settings.base")
        self.assertIn("https://*.ngrok.io", dev.CSRF_TRUSTED_ORIGINS)
        self.assertFalse(any("*" in o for o in base.CSRF_TRUSTED_ORIGINS))

    def test_build_script_defaults_to_production_settings(self):
        script = (ROOT / "build.sh").read_text(encoding="utf-8")
        self.assertIn(
            'export DJANGO_SETTINGS_MODULE="${DJANGO_SETTINGS_MODULE:-config.settings.production}"',
            script,
        )
        self.assertLess(
            script.index("DJANGO_SETTINGS_MODULE"), script.index("manage.py")
        )

    def test_base_template_cdn_assets_pinned_with_sri(self):
        html = (ROOT / "templates" / "base.html").read_text(encoding="utf-8")
        tags = re.findall(r"<(?:script|link)\b[^>]*https://[^>]*>", html)
        self.assertTrue(tags)
        for tag in tags:
            with self.subTest(tag=tag):
                self.assertNotIn("@latest", tag)
                self.assertRegex(tag, r"@\d+\.\d+\.\d+|/\d+\.\d+\.\d+/")
                self.assertIn('integrity="sha384-', tag)
                self.assertIn('crossorigin="anonymous"', tag)

    def test_admin_report_fullcalendar_cdn_pinned_with_sri(self):
        html = (
            ROOT
            / "apps"
            / "admin_panel"
            / "templates"
            / "admin_panel"
            / "adminReport.html"
        ).read_text(encoding="utf-8")
        tags = re.findall(r"<script\b[^>]*fullcalendar[^>]*>", html)
        self.assertEqual(len(tags), 1)
        self.assertIn('integrity="sha384-', tags[0])
        self.assertIn('crossorigin="anonymous"', tags[0])

    def test_production_whitenoise_storage_build_script_and_neon_pooling(self):
        prod = load_production()
        self.assertEqual(
            prod.STORAGES["staticfiles"]["BACKEND"],
            "config.utils.storage.IgnoreMissingSourceMapStorage",
        )
        self.assertEqual(
            prod.STATICFILES_STORAGE,
            "config.utils.storage.IgnoreMissingSourceMapStorage",
        )
        self.assertTrue(prod.DATABASES["default"]["DISABLE_SERVER_SIDE_CURSORS"])
        self.assertTrue(prod.DATABASES["default"]["CONN_HEALTH_CHECKS"])

        pooler_prod = load_production(
            {
                **PROD_ENV,
                "DATABASE_URL": "postgres://u:p@ep-cool-123-pooler.us-east-2.aws.neon.tech/neondb",
            }
        )
        self.assertEqual(pooler_prod.DATABASES["default"]["CONN_MAX_AGE"], 0)
        self.assertTrue(pooler_prod.DATABASES["default"]["DISABLE_SERVER_SIDE_CURSORS"])

        script = (ROOT / "build.sh").read_text(encoding="utf-8")
        self.assertIn("collectstatic --no-input --clear", script)
        self.assertNotIn("--upload-unhashed-files", script)
        self.assertLess(
            prod.INSTALLED_APPS.index("django.contrib.staticfiles"),
            prod.INSTALLED_APPS.index("cloudinary_storage"),
        )

    def test_production_collectstatic_succeeds_with_jazzmin_missing_sourcemaps(self):
        import tempfile

        from django.core.management import call_command
        from django.test import override_settings

        with tempfile.TemporaryDirectory() as tmpdir:
            with override_settings(
                STATIC_ROOT=tmpdir,
                STORAGES={
                    "staticfiles": {
                        "BACKEND": "config.utils.storage.IgnoreMissingSourceMapStorage",
                    },
                },
            ):
                call_command("collectstatic", "--no-input", "--clear", verbosity=0)
                manifest = Path(tmpdir) / "staticfiles.json"
                self.assertTrue(manifest.exists())
                self.assertIn("vendor/adminlte/css/adminlte.min.css", manifest.read_text(encoding="utf-8"))
                self.assertTrue(list(Path(tmpdir).rglob("*.gz")))
                self.assertTrue(list(Path(tmpdir).rglob("*.br")))

    def test_whitenoise_max_age_and_healthz_ssl_exempt(self):
        prod = load_production()
        self.assertEqual(prod.WHITENOISE_MAX_AGE, 31536000)
        self.assertIn(r"^healthz$", prod.SECURE_REDIRECT_EXEMPT)

    def test_gunicorn_config_defaults_and_overrides(self):
        import importlib.util

        def _load_gunicorn(env):
            spec = importlib.util.spec_from_file_location(
                "gunicorn_conf_test", ROOT / "gunicorn.conf.py"
            )
            mod = importlib.util.module_from_spec(spec)
            with patch.dict(os.environ, env, clear=True):
                spec.loader.exec_module(mod)
            return mod

        no_redis = _load_gunicorn({})
        self.assertEqual(no_redis.worker_class, "gthread")
        self.assertEqual(no_redis.workers, 1)
        self.assertEqual(no_redis.threads, 6)
        self.assertFalse(no_redis.preload_app)

        with_redis = _load_gunicorn({"REDIS_URL": "redis://localhost:6379/0"})
        self.assertEqual(with_redis.workers, 2)
        self.assertEqual(with_redis.threads, 4)
        self.assertTrue(with_redis.preload_app)

        override = _load_gunicorn({"WEB_CONCURRENCY": "1", "GUNICORN_THREADS": "8"})
        self.assertEqual(override.workers, 1)
        self.assertEqual(override.threads, 8)

    def test_notification_bell_polling_interval_relaxed(self):
        html = (
            ROOT / "templates" / "partials" / "_notification_bell_customer.html"
        ).read_text(encoding="utf-8")
        match = re.search(r"every\s+(\d+)s", html)
        self.assertIsNotNone(match)
        self.assertGreaterEqual(int(match.group(1)), 60)

    def test_exports_module_lazy_imports_openpyxl(self):
        saved = {k: v for k, v in sys.modules.items() if k == "openpyxl" or k.startswith("openpyxl.")}
        for k in saved:
            sys.modules.pop(k, None)
        sys.modules.pop("apps.admin_panel.services.exports", None)
        try:
            importlib.import_module("apps.admin_panel.services.exports")
            self.assertNotIn("openpyxl", sys.modules)
        finally:
            sys.modules.update(saved)

    def test_frontend_scripts_scoped_deferred_and_images_lazy_loaded(self):
        base_html = (ROOT / "templates" / "base.html").read_text(encoding="utf-8")
        head = base_html.split("</head>")[0]
        self.assertNotIn("apexcharts", head.lower())
        self.assertNotIn("flatpickr", head.lower())
        for script_tag in re.findall(r"<script\b[^>]*>", head):
            if 'type="application/ld+json"' in script_tag:
                continue
            self.assertIn("defer", script_tag)

        report_html = (
            ROOT / "apps" / "admin_panel" / "templates" / "admin_panel" / "adminReport.html"
        ).read_text(encoding="utf-8")
        self.assertIn("apexcharts@3.54.1", report_html)
        self.assertNotIn("flatpickr", report_html.lower())

        for tpl_rel in (
            Path("apps/bookings/templates/bookings/bookings.html"),
            Path("apps/admin_panel/templates/admin_panel/adminPOS.html"),
        ):
            tpl_html = (ROOT / tpl_rel).read_text(encoding="utf-8")
            self.assertIn("flatpickr@4.6.13", tpl_html)
            self.assertNotIn("apexcharts", tpl_html.lower())

        for card_rel in (
            Path("apps/rentals/templates/rentals/partials/_car_card.html"),
            Path("apps/admin_panel/templates/admin_panel/partials/_car_staff_card.html"),
            Path("apps/admin_panel/templates/admin_panel/partials/_pos_car_grid.html"),
            Path("apps/rentals/templates/rentals/home.html"),
        ):
            self.assertIn('loading="lazy"', (ROOT / card_rel).read_text(encoding="utf-8"))


class EntryPointSettingsDefaultsTests(SimpleTestCase):
    """Seam 3: manage.py defaults to development; wsgi.py/asgi.py default to production."""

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

    def test_wsgi_py_defaults_to_production_settings(self):
        wsgi_py_path = Path(__file__).resolve().parent.parent / "wsgi.py"
        content = wsgi_py_path.read_text(encoding="utf-8")
        self.assertTrue(
            "os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.production')"
            in content
            or 'os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.production")'
            in content,
        )

    def test_asgi_py_defaults_to_production_settings(self):
        asgi_py_path = Path(__file__).resolve().parent.parent / "asgi.py"
        content = asgi_py_path.read_text(encoding="utf-8")
        self.assertTrue(
            "os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.production')"
            in content
            or 'os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.production")'
            in content,
        )
