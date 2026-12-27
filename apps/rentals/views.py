"""
Views for the rentals app.
"""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from apps.bookings.models import Booking
from apps.rentals.fleet_helpers import (
    build_absolute_og_image,
    build_brand_description,
    build_category_description,
    build_clean_filter_querystring,
    build_home_canonical_url,
    build_pagination_rel_urls,
    build_related_cars,
    get_active_brand_links,
    get_active_category_links,
    get_collection_stats,
    get_public_car_queryset,
    has_active_catalog_filters,
    resolve_choice_or_404,
)
from apps.rentals.models import Car, Driver
from apps.rentals.services import (
    CarCatalogService,
    build_booking_entry_context,
    user_can_start_booking,
)
from apps.users.storage import build_private_document_response
from config.seo.business import (
    get_canonical_origin,
    get_fleet_summary,
    get_pickup_locations,
)
from config.seo.schema import (
    build_car_detail_json_ld,
    build_collection_json_ld,
    build_home_json_ld,
)
from config.utils.permissions import is_staff_member

DRIVER_LICENSE_FIELDS = frozenset({"license_front", "license_back"})


def about(request: HttpRequest) -> HttpResponse:
    """Redirect legacy /rentals/about/ permanently to canonical /about/."""
    return redirect("about", permanent=True)


def home(request: HttpRequest) -> HttpResponse:
    """Render the public Cebu City car rental storefront and fleet catalog."""
    filters = CarCatalogService.build_catalog_filters(request.GET, include_search=True)
    page_obj = CarCatalogService.build_paginated_catalog_page(filters)
    can_book = user_can_start_booking(request.user)
    clean_query = build_clean_filter_querystring(request.GET)
    pickup_locations = get_pickup_locations()
    fleet_summary = get_fleet_summary()
    canonical_url = build_home_canonical_url(request, filters, page_obj)
    prev_page_url, next_page_url = build_pagination_rel_urls(request, filters, page_obj)

    context = CarCatalogService.build_home_context(
        page_obj,
        user_can_book=can_book,
        clean_filter_query=clean_query,
    )
    context.update(
        {
            "active_filters": filters,
            "has_active_filters": has_active_catalog_filters(filters),
            "prev_page_url": prev_page_url,
            "next_page_url": next_page_url,
            "category_links": get_active_category_links(fleet_summary),
            "brand_links": get_active_brand_links(fleet_summary),
            "pickup_locations": pickup_locations,
            "fleet_summary": fleet_summary,
            "seo_summary_stats": fleet_summary,
            "canonical_url": canonical_url,
            "seo_json_ld": build_home_json_ld(
                request,
                page_obj.object_list,
                pickup_locations,
                fleet_summary=fleet_summary,
            ),
        }
    )
    return render(request, "rentals/home.html", context)


def filter_cars(request: HttpRequest) -> HttpResponse:
    """Public HTMX endpoint returning filtered fleet listing cards."""
    filters = CarCatalogService.build_catalog_filters(request.GET, include_search=True)
    page_obj = CarCatalogService.build_paginated_catalog_page(filters)
    context = CarCatalogService.build_listing_context(
        page_obj,
        request.GET,
        user_can_book=user_can_start_booking(request.user),
        clean_filter_query=build_clean_filter_querystring(request.GET),
    )
    return render(request, "rentals/partials/_car_listing_results.html", context)


def search_cars(request: HttpRequest) -> HttpResponse:
    """Public HTMX endpoint returning searched fleet listing cards."""
    filters = CarCatalogService.build_catalog_filters(request.GET, include_search=True)
    page_obj = CarCatalogService.build_paginated_catalog_page(filters)
    context = CarCatalogService.build_listing_context(
        page_obj,
        request.GET,
        user_can_book=user_can_start_booking(request.user),
        clean_filter_query=build_clean_filter_querystring(request.GET),
    )
    return render(request, "rentals/partials/_car_listing_results.html", context)


def car_detail(request: HttpRequest, slug: str) -> HttpResponse:
    """Render a public SEO-optimized vehicle detail page for an active car."""
    car = get_object_or_404(get_public_car_queryset(), slug=slug)
    pickup_locations = get_pickup_locations()
    related_cars = build_related_cars(car, limit=3)
    origin = get_canonical_origin(request).rstrip("/")
    canonical_url = f"{origin}{car.get_absolute_url()}"
    category_url = reverse("fleet_category", kwargs={"category_slug": car.category})
    brand_url = reverse("fleet_brand", kwargs={"brand_slug": car.brand})

    breadcrumbs = [
        ("Home", reverse("landing")),
        (f"{car.get_category_display()} Rentals", category_url),
        (car.name, car.get_absolute_url()),
    ]
    page_title = (
        f"Rent {car.name} in Cebu City — ₱{car.price:,.0f}/day | LCR Car Rentals"
    )
    meta_description = (
        f"Rent the {car.get_brand_display()} {car.name} ({car.get_category_display()}, "
        f"{car.get_transmission_display()}, {car.get_fuel_type_display()}, "
        f"{car.seats} seats) in Cebu City for ₱{car.price:,.0f}/day. "
        "Self-drive or with-driver service from LCR Car Rentals."
    )
    context = {
        "car": car,
        "related_cars": related_cars,
        "pickup_locations": pickup_locations,
        "user_can_book": user_can_start_booking(request.user),
        "category_url": category_url,
        "brand_url": brand_url,
        "breadcrumbs": breadcrumbs,
        "page_title": page_title,
        "meta_description": meta_description,
        "canonical_url": canonical_url,
        "og_image": build_absolute_og_image(request, car),
        "seo_json_ld": build_car_detail_json_ld(request, car, pickup_locations),
    }
    return render(request, "rentals/car_detail.html", context)


def _render_fleet_collection(
    request: HttpRequest,
    *,
    collection_type: str,
    slug_value: str,
    label: str,
    url_name: str,
    url_kwarg: str,
    title: str,
    description: str,
    cars: list[Car],
) -> HttpResponse:
    """Shared renderer for category and brand SEO fleet collection pages."""
    origin = get_canonical_origin(request).rstrip("/")
    path = reverse(url_name, kwargs={url_kwarg: slug_value})
    canonical_url = f"{origin}{path}"
    breadcrumbs = [("Home", reverse("landing")), (f"{label} Rentals", path)]
    pickup_locations = get_pickup_locations()
    fleet_summary = get_fleet_summary()
    context = {
        "collection_type": collection_type,
        "active_slug": slug_value,
        "collection_label": label,
        "heading": f"{label} Car Rentals in Cebu City",
        "intro_copy": description,
        "cars": cars,
        "collection_stats": get_collection_stats(cars),
        "category_links": get_active_category_links(fleet_summary),
        "brand_links": get_active_brand_links(fleet_summary),
        "pickup_locations": pickup_locations,
        "user_can_book": user_can_start_booking(request.user),
        "breadcrumbs": breadcrumbs,
        "page_title": title,
        "meta_description": description,
        "canonical_url": canonical_url,
        "seo_json_ld": build_collection_json_ld(
            request,
            title,
            description,
            canonical_url,
            cars,
            breadcrumbs,
            pickup_locations=pickup_locations,
            fleet_summary=fleet_summary,
        ),
    }
    return render(request, "rentals/fleet_collection.html", context)


def fleet_category(request: HttpRequest, category_slug: str) -> HttpResponse:
    """Render a public SEO collection page for a vehicle category."""
    category_value, category_label = resolve_choice_or_404(Car.Category, category_slug)
    cars = list(
        CarCatalogService.get_bookable_cars()
        .filter(category=category_value)
        .order_by("price", "name")
    )
    return _render_fleet_collection(
        request,
        collection_type="category",
        slug_value=category_value,
        label=category_label,
        url_name="fleet_category",
        url_kwarg="category_slug",
        title=f"{category_label} Rentals in Cebu City | LCR Car Rentals",
        description=build_category_description(category_value, category_label),
        cars=cars,
    )


def fleet_brand(request: HttpRequest, brand_slug: str) -> HttpResponse:
    """Render a public SEO collection page for a vehicle brand."""
    brand_value, brand_label = resolve_choice_or_404(Car.Brand, brand_slug)
    cars = list(
        CarCatalogService.get_bookable_cars()
        .filter(brand=brand_value)
        .order_by("price", "name")
    )
    return _render_fleet_collection(
        request,
        collection_type="brand",
        slug_value=brand_value,
        label=brand_label,
        url_name="fleet_brand",
        url_kwarg="brand_slug",
        title=f"{brand_label} Car Rentals in Cebu City | LCR Car Rentals",
        description=build_brand_description(brand_label),
        cars=cars,
    )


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
