"""
Views for the rentals app.
"""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render

from apps.rentals.models import Car
from apps.rentals.services import (
    CarCatalogService,
    build_booking_entry_context,
    user_can_start_booking,
)


def about(request: HttpRequest) -> HttpResponse:
    """Render the About page."""
    return render(request, "rentals/about.html")


@login_required
def home(request: HttpRequest) -> HttpResponse:
    page_obj = CarCatalogService.build_paginated_catalog_page(
        CarCatalogService.build_catalog_filters(request.GET)
    )
    return render(
        request, "rentals/home.html", CarCatalogService.build_home_context(page_obj)
    )


@login_required
def filter_cars(request: HttpRequest) -> HttpResponse:
    filters = CarCatalogService.build_catalog_filters(request.GET)
    page_obj = CarCatalogService.build_paginated_catalog_page(filters)
    context = CarCatalogService.build_listing_context(page_obj, request.GET)
    return render(request, "rentals/partials/_car_listing_results.html", context)


@login_required
def search_cars(request: HttpRequest) -> HttpResponse:
    filters = CarCatalogService.build_catalog_filters(request.GET, include_search=True)
    page_obj = CarCatalogService.build_paginated_catalog_page(filters)
    context = CarCatalogService.build_listing_context(page_obj, request.GET)
    return render(request, "rentals/partials/_car_listing_results.html", context)


@login_required
def book_car(request: HttpRequest, car_id: int) -> HttpResponse:
    """
    Checks for existing active bookings, then stores selected car details
    in session and renders the initial booking page.
    Requires user to be logged in.
    """
    car = get_object_or_404(Car, id=car_id)

    if not user_can_start_booking(request.user):
        messages.error(
            request,
            "You cannot make a new booking at this time. "
            "Please complete your existing booking or verify your account.",
        )
        return redirect("booking_list")

    context = build_booking_entry_context(request, car)
    return render(request, "bookings/bookings.html", context)
