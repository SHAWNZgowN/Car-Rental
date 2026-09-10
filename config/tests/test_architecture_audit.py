import os
import subprocess
import sys
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase


class ArchitectureLayoutAuditTests(SimpleTestCase):
    """Verify monolith file structure adheres to django-patterns."""

    def setUp(self):
        self.repo_root = Path(settings.BASE_DIR)
        self.apps_dir = self.repo_root / "apps"

    def test_apps_container_structure(self):
        """Verify apps/ container contains all domain applications."""
        expected_apps = ["users", "rentals", "bookings", "admin_panel"]
        for app in expected_apps:
            app_path = self.apps_dir / app
            with self.subTest(app=app):
                self.assertTrue(app_path.is_dir(), f"apps/{app} directory must exist")
                self.assertTrue(
                    (app_path / "__init__.py").is_file(),
                    f"apps/{app}/__init__.py must exist",
                )

    def test_split_settings_structure(self):
        """Verify split settings exist under config/settings/."""
        settings_dir = self.repo_root / "config" / "settings"
        expected_settings = [
            "__init__.py",
            "base.py",
            "development.py",
            "production.py",
            "test.py",
        ]
        for filename in expected_settings:
            with self.subTest(file=filename):
                self.assertTrue(
                    (settings_dir / filename).is_file(),
                    f"config/settings/{filename} must exist",
                )

    def test_dedicated_middleware_structure(self):
        """Verify dedicated middleware directory exists with middleware modules."""
        middleware_dir = self.repo_root / "middleware"
        self.assertTrue(middleware_dir.is_dir(), "middleware/ directory must exist")
        self.assertTrue(
            (middleware_dir / "htmx_messages.py").is_file(),
            "middleware/htmx_messages.py must exist",
        )


class DatabaseMigrationIntegrityTests(SimpleTestCase):
    """Verify database migrations integrity in an isolated execution."""

    def _get_dev_env(self):
        env = dict(os.environ)
        env["DJANGO_SETTINGS_MODULE"] = "config.settings.development"
        return env

    def test_database_migrations_check(self):
        """Run python manage.py migrate --check to ensure no pending migrations."""
        result = subprocess.run(
            [sys.executable, "manage.py", "migrate", "--check"],
            cwd=settings.BASE_DIR,
            env=self._get_dev_env(),
            capture_output=True,
            text=True,
        )
        self.assertEqual(
            result.returncode,
            0,
            f"migrate --check failed:\nSTDOUT: {result.stdout}\nSTDERR: {result.stderr}",
        )

    def test_no_uncreated_migrations(self):
        """Run python manage.py makemigrations --check --dry-run to ensure schema is in sync."""
        result = subprocess.run(
            [sys.executable, "manage.py", "makemigrations", "--check", "--dry-run"],
            cwd=settings.BASE_DIR,
            env=self._get_dev_env(),
            capture_output=True,
            text=True,
        )
        self.assertEqual(
            result.returncode,
            0,
            f"makemigrations --check --dry-run failed:\nSTDOUT: {result.stdout}\nSTDERR: {result.stderr}",
        )


class LineCountAuditTests(SimpleTestCase):
    """Enforce strict line-count ceiling (<300 lines) across models, views, services, and admin."""

    MAX_LINES = 300

    def setUp(self):
        self.repo_root = Path(settings.BASE_DIR)
        self.apps_dir = self.repo_root / "apps"

    def _collect_category_files(self):
        categories = {"models", "views", "services", "admin"}
        target_files = []
        for py_file in self.apps_dir.rglob("*.py"):
            if py_file.name.startswith("."):
                continue
            parts = py_file.relative_to(self.apps_dir).parts
            if len(parts) < 2:
                continue
            file_stem = py_file.stem
            dir_segments = set(parts[1:-1])
            if file_stem in categories or bool(dir_segments & categories):
                target_files.append(py_file)
        return target_files

    def test_no_files_exceed_300_lines_in_target_domains(self):
        """Ensure every file in services, views, models, or admin is <= 300 lines."""
        files_to_check = self._collect_category_files()
        self.assertGreater(
            len(files_to_check),
            50,
            "Expected at least 50 domain files to be checked",
        )

        violations = []
        for file_path in files_to_check:
            line_count = len(file_path.read_text(encoding="utf-8").splitlines())
            if line_count > self.MAX_LINES:
                rel_path = file_path.relative_to(self.repo_root)
                violations.append(f"{rel_path} ({line_count} lines > {self.MAX_LINES})")

        self.assertEqual(
            violations,
            [],
            f"Files exceeding {self.MAX_LINES} lines found:\n" + "\n".join(violations),
        )


class SettingsConfigurationIntegrityTests(SimpleTestCase):
    """Verify both development and production configurations run without errors in isolated processes."""

    def test_development_configuration_runs_without_errors(self):
        """Run isolated system check for development configuration."""
        result = subprocess.run(
            [
                sys.executable,
                "manage.py",
                "check",
                "--settings=config.settings.development",
            ],
            cwd=settings.BASE_DIR,
            capture_output=True,
            text=True,
        )
        self.assertEqual(
            result.returncode,
            0,
            f"Development configuration check failed:\nSTDOUT: {result.stdout}\nSTDERR: {result.stderr}",
        )
        self.assertIn("System check identified no issues", result.stdout)

    def test_production_configuration_runs_without_errors(self):
        """Run isolated system check for production configuration."""
        result = subprocess.run(
            [
                sys.executable,
                "manage.py",
                "check",
                "--settings=config.settings.production",
            ],
            cwd=settings.BASE_DIR,
            capture_output=True,
            text=True,
        )
        self.assertEqual(
            result.returncode,
            0,
            f"Production configuration check failed:\nSTDOUT: {result.stdout}\nSTDERR: {result.stderr}",
        )
        self.assertIn("System check identified no issues", result.stdout)
