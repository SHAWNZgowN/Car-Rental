"""
URL configuration for config project.
"""

from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.http import HttpResponse
from django.urls import include, path

from apps.rentals.views import home as landing_home
from apps.users.views import logout_user
from config.seo.llms import llms_full_txt, llms_txt
from config.seo.sitemaps import sitemap_xml
from config.seo.views import (
    about_page,
    faq_page,
    favicon_ico,
    privacy_page,
    robots_txt,
    services_page,
    site_webmanifest,
    terms_page,
)


def healthz(request):
    return HttpResponse(
        "ok",
        content_type="text/plain",
        headers={"Cache-Control": "no-store"},
    )


urlpatterns = [
    path("healthz", healthz, name="healthz"),
    path("admin/", admin.site.urls),
    path("", landing_home, name="landing"),
    path("fleet/", include("apps.rentals.fleet_urls")),
    path("about/", about_page, name="about"),
    path("services/", services_page, name="services"),
    path("faq/", faq_page, name="faq"),
    path("terms/", terms_page, name="terms"),
    path("privacy/", privacy_page, name="privacy"),
    path("robots.txt", robots_txt, name="robots_txt"),
    path("sitemap.xml", sitemap_xml, name="sitemap_xml"),
    path("llms.txt", llms_txt, name="llms_txt"),
    path("llms-full.txt", llms_full_txt, name="llms_full_txt"),
    path("favicon.ico", favicon_ico, name="favicon_ico"),
    path("site.webmanifest", site_webmanifest, name="site_webmanifest"),
    # Override allauth's logout before it reaches allauth.urls.
    # Allauth 65.x requires account/logout.html (a confirmation page) which we
    # don't supply; our modal already handles confirmation on the client side.
    path("accounts/logout/", logout_user, name="account_logout"),
    path("accounts/", include("allauth.urls")),
    path("users/", include("apps.users.urls")),
    path("rentals/", include("apps.rentals.urls")),
    path("bookings/", include("apps.bookings.urls")),
    path("admin_panel/", include("apps.admin_panel.urls")),
]

if settings.DEBUG:
    urlpatterns += [
        path("__reload__/", include("django_browser_reload.urls")),
    ]

urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
