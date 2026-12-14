"""
URL configuration for config project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/5.1/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""

from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.http import HttpResponse
from django.urls import include, path

from apps.users.views import logout_user, signUp


def healthz(request):
    return HttpResponse(
        "ok",
        content_type="text/plain",
        headers={"Cache-Control": "no-store"},
    )

urlpatterns = [
    path("healthz", healthz, name="healthz"),
    path("admin/", admin.site.urls),
    path("", signUp),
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
