import importlib
from pathlib import Path

from django.apps import apps
from django.conf import settings
from django.test import SimpleTestCase


class AppsDirectoryStructureTests(SimpleTestCase):
    """Seam 1: Verify apps/ package container directory structure."""

    def test_apps_package_exists(self):
        repo_root = Path(settings.BASE_DIR)
        apps_dir = repo_root / "apps"
        self.assertTrue(apps_dir.is_dir(), "apps/ directory should exist")
        self.assertTrue(
            (apps_dir / "__init__.py").is_file(), "apps/__init__.py should exist"
        )

    def test_domain_apps_relocated_to_apps_package(self):
        repo_root = Path(settings.BASE_DIR)
        apps_dir = repo_root / "apps"
        expected_apps = ["users", "bookings", "rentals", "admin_panel"]
        for app_name in expected_apps:
            with self.subTest(app=app_name):
                self.assertTrue(
                    (apps_dir / app_name).is_dir(),
                    f"apps/{app_name} directory should exist",
                )
                self.assertFalse(
                    (repo_root / app_name).exists(),
                    f"monolith {app_name} should not exist at repo root",
                )


class AppConfigInvariantsTests(SimpleTestCase):
    """Seam 2: Verify AppConfig name is apps.<app> and label is preserved."""

    def test_app_config_attributes(self):
        app_configs = {
            "users": ("apps.users.apps.UsersConfig", "apps.users", "users"),
            "bookings": (
                "apps.bookings.apps.BookingsConfig",
                "apps.bookings",
                "bookings",
            ),
            "rentals": ("apps.rentals.apps.RentalsConfig", "apps.rentals", "rentals"),
            "admin_panel": (
                "apps.admin_panel.apps.AdminPanelConfig",
                "apps.admin_panel",
                "admin_panel",
            ),
        }
        for app_label, (
            dotted_path,
            expected_name,
            expected_label,
        ) in app_configs.items():
            with self.subTest(app=app_label):
                module_name, class_name = dotted_path.rsplit(".", 1)
                mod = importlib.import_module(module_name)
                config_cls = getattr(mod, class_name)
                self.assertEqual(config_cls.name, expected_name)
                self.assertEqual(getattr(config_cls, "label", None), expected_label)


class SettingsInstalledAppsTests(SimpleTestCase):
    """Seam 3: Verify INSTALLED_APPS and context processors in config.settings.base."""

    def test_installed_apps_references_apps_package(self):
        base_mod = importlib.import_module("config.settings.base")
        installed_apps = base_mod.INSTALLED_APPS

        for app_name in ["users", "bookings", "rentals", "admin_panel"]:
            with self.subTest(app=app_name):
                self.assertIn(f"apps.{app_name}", installed_apps)
                self.assertNotIn(app_name, installed_apps)

    def test_context_processors_references_apps_admin_panel(self):
        base_mod = importlib.import_module("config.settings.base")
        context_processors = []
        for template_engine in base_mod.TEMPLATES:
            context_processors.extend(
                template_engine.get("OPTIONS", {}).get("context_processors", [])
            )

        self.assertIn(
            "apps.admin_panel.context_processors.notifications", context_processors
        )
        self.assertNotIn(
            "admin_panel.context_processors.notifications", context_processors
        )


class RuntimeAppRegistryTests(SimpleTestCase):
    """Seam 4: Verify Django runtime app registry retains labels and updates names."""

    def test_django_apps_registry_labels_and_names(self):
        for app_label in ["users", "bookings", "rentals", "admin_panel"]:
            with self.subTest(app=app_label):
                app_config = apps.get_app_config(app_label)
                self.assertEqual(app_config.label, app_label)
                self.assertEqual(app_config.name, f"apps.{app_label}")
