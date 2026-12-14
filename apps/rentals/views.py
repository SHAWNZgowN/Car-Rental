"""
Views for the rentals app.
"""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render

from apps.bookings.models import Booking
from apps.rentals.models import Car, Driver
from apps.rentals.services import (
    CarCatalogService,
    build_booking_entry_context,
    user_can_start_booking,
)
from apps.users.storage import build_private_document_response
from config.utils.permissions import is_staff_member

DRIVER_LICENSE_FIELDS = frozenset({"license_front", "license_back"})


def about(request: HttpRequest) -> HttpResponse:
    """Render the About page."""
    return render(request, "rentals/about.html")


@login_required
def home(request: HttpRequest) -> HttpResponse:
    page_obj = CarCatalogService.build_paginated_catalog_page(
        CarCatalogService.build_catalog_filters(request.GET)
    )
    can_book = user_can_start_booking(request.user)
    return render(
        request,
        "rentals/home.html",
        CarCatalogService.build_home_context(page_obj, user_can_book=can_book),
    )


@login_required
def filter_cars(request: HttpRequest) -> HttpResponse:
    filters = CarCatalogService.build_catalog_filters(request.GET)
    page_obj = CarCatalogService.build_paginated_catalog_page(filters)
    context = CarCatalogService.build_listing_context(
        page_obj, request.GET, user_can_book=user_can_start_booking(request.user)
    )
    return render(request, "rentals/partials/_car_listing_results.html", context)


@login_required
def search_cars(request: HttpRequest) -> HttpResponse:
    filters = CarCatalogService.build_catalog_filters(request.GET, include_search=True)
    page_obj = CarCatalogService.build_paginated_catalog_page(filters)
    context = CarCatalogService.build_listing_context(
        page_obj, request.GET, user_can_book=user_can_start_booking(request.user)
    )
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


@login_required
def serve_driver_license(
    request: HttpRequest, driver_id: int, field_name: str
) -> HttpResponse:
    """Serve a private driver's license image only to staff or assigned booking customers."""
    if field_name not in DRIVER_LICENSE_FIELDS:
        raise Http404

    driver = get_object_or_404(Driver, pk=driver_id)
    is_authorized = (
        is_staff_member(request.user)
        or Booking.objects.filter(user=request.user, driver=driver)
        .exclude(status__in=[Booking.Status.CANCELED, Booking.Status.DECLINED])
        .exists()
    )
    if not is_authorized:
        return HttpResponseForbidden(
            "You do not have permission to access this document."
        )

    return build_private_document_response(getattr(driver, field_name, None))
