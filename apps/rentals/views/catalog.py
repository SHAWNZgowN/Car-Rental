from django.contrib.auth.decorators import login_required
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render

from apps.rentals.services.catalog import (
    build_catalog_filters,
    build_home_context,
    build_listing_context,
    build_paginated_catalog_page,
)


def about(request: HttpRequest) -> HttpResponse:
    """Render the About page."""
    return render(request, "rentals/about.html")


@login_required
def home(request: HttpRequest) -> HttpResponse:
    page_obj = build_paginated_catalog_page(build_catalog_filters(request.GET))
    return render(request, "rentals/home.html", build_home_context(page_obj))


@login_required
def filter_cars(request: HttpRequest) -> HttpResponse:
    filters = build_catalog_filters(request.GET)
    page_obj = build_paginated_catalog_page(filters)
    context = build_listing_context(page_obj, request.GET)
    return render(request, "rentals/partials/_car_listing_results.html", context)


@login_required
def search_cars(request: HttpRequest) -> HttpResponse:
    filters = build_catalog_filters(request.GET, include_search=True)
    page_obj = build_paginated_catalog_page(filters)
    context = build_listing_context(page_obj, request.GET)
    return render(request, "rentals/partials/_car_listing_results.html", context)
