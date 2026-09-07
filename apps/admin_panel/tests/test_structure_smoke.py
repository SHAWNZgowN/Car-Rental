from django.test import SimpleTestCase
from django.urls import resolve

import apps.admin_panel.urls as admin_urls
from apps.admin_panel import views


class AdminPanelStructureSmokeTests(SimpleTestCase):
    def test_urls_resolve_to_views_package_exports(self):
        for pattern in admin_urls.urlpatterns:
            callback = pattern.callback
            self.assertTrue(hasattr(views, callback.__name__))
            self.assertIs(getattr(views, callback.__name__), callback)

    def test_root_admin_panel_url_resolves(self):
        self.assertIs(resolve("/admin_panel/").func, views.adminLogin)

    def test_admin_report_url_resolves(self):
        self.assertIs(resolve("/admin_panel/adminReport/").func, views.adminReport)
