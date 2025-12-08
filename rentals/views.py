# rentals/views.py

from django.contrib.auth.decorators import login_required
from django.shortcuts import render, get_object_or_404
from .models import Car, Driver
from bookings.models import PickupLocation
from django.core.paginator import Paginator, EmptyPage, PageNotAnInteger
from django.http import HttpRequest, HttpResponse 
from django.shortcuts import render, get_object_or_404, redirect
from bookings.models import Booking
from users.models import Profile
from django.contrib import messages
from django.db.models import Q

def about(request: HttpRequest) -> HttpResponse:
    """
    Renders the About Us page.
    """
    return render(request, "rentals/about.html")


@login_required
def home(request: HttpRequest) -> HttpResponse:
    """
    Displays the home page with filter options and the first page of cars
    that have at least one available instance.
    Uses optimized custom manager for better performance.
    """
    # --- Fetch filter options ---
    brand_choices = Car.Brand.choices
    category_choices = Car.Category.choices
    transmission_choices = Car.Transmission.choices
    fuel_type_choices = Car.FuelType.choices

    # --- Initial Query: Use custom manager for bookable cars (available + in_use for advance booking) ---
    car_list_qs = Car.objects.with_bookable_instances().order_by('brand', 'name')

    # --- Apply Initial Pagination ---
    paginator = Paginator(car_list_qs, 6) # 6 cars per page
    page_number = request.GET.get('page', 1) # Get page number, default to 1
    try:
        page_obj = paginator.page(page_number)
    except PageNotAnInteger:
        # If page is not an integer, deliver first page.
        page_obj = paginator.page(1)
    except EmptyPage:
        # If page is out of range (e.g. 9999), deliver last page of results.
        page_obj = paginator.page(paginator.num_pages)

    # --- Prepare context ---
    context = {
        "page_obj": page_obj, # Pass the page object, not the full list
        "brand_choices": brand_choices,
        "category_choices": category_choices,
        "transmission_choices": transmission_choices,
        "fuel_type_choices": fuel_type_choices,
    }

    return render(request, "rentals/home.html", context)

@login_required
def filter_cars(request: HttpRequest) -> HttpResponse:
    """
    Handles GET requests (from HTMX) to filter and paginate cars.
    Only shows cars that have at least one AVAILABLE instance.
    Uses optimized custom manager for better performance.
    Renders only the results partial template.
    """
    # --- Get Filter Parameters ---
    brand = request.GET.get('brand', '') # Use '' as default for "All"
    category = request.GET.get('category', '')
    transmission = request.GET.get('transmission', '')
    fuel_type = request.GET.get('fuel_type', '')
    page_number = request.GET.get('page', 1)

    # --- Build Queryset: Use custom manager for bookable cars (available + in_use) ---
    qs = Car.objects.with_bookable_instances()

    # --- Apply Filters Conditionally ---
    if brand:
        qs = qs.filter(brand=brand)
    if category:
        qs = qs.filter(category=category)
    if transmission:
        qs = qs.filter(transmission=transmission)
    if fuel_type:
        qs = qs.filter(fuel_type=fuel_type)

    # Apply ordering for consistent pagination
    qs = qs.order_by('brand', 'name')

    # --- Apply Pagination ---
    paginator = Paginator(qs, 6) # 6 cars per page
    try:
        page_obj = paginator.page(page_number)
    except PageNotAnInteger:
        page_obj = paginator.page(1)
    except EmptyPage:
        page_obj = paginator.page(paginator.num_pages)

    # --- Prepare context for the partial template ---
    # Pass the request.GET so the pagination partial can reconstruct filter query params
    context = {
        "page_obj": page_obj,
        "filter_params": request.GET
    }

    # --- Render PARTIAL Template ---
    # This template contains the loop and the pagination controls
    return render(request, "rentals/partials/_car_listing_results.html", context)


@login_required
def search_cars(request: HttpRequest) -> HttpResponse:
    """
    Handles GET requests (from HTMX) to search and paginate cars based on search query.
    Only shows cars that have at least one AVAILABLE instance.
    Combines search with existing filters.
    Renders only the results partial template.
    """
    # --- Get Search Query ---
    search_query = request.GET.get('search', '').strip()
    page_number = request.GET.get('page', 1)

    # --- Build Base Queryset: Use custom manager for bookable cars ---
    qs = Car.objects.with_bookable_instances()

    # --- Apply Search Filter ---
    if search_query:
        # Search across multiple fields: name, brand
        qs = qs.filter(
            Q(name__icontains=search_query) |
            Q(brand__icontains=search_query)
        )

    # --- Apply Additional Filters from Filter Form ---
    brand = request.GET.get('brand', '')
    category = request.GET.get('category', '')
    transmission = request.GET.get('transmission', '')
    fuel_type = request.GET.get('fuel_type', '')

    if brand:
        qs = qs.filter(brand=brand)
    if category:
        qs = qs.filter(category=category)
    if transmission:
        qs = qs.filter(transmission=transmission)
    if fuel_type:
        qs = qs.filter(fuel_type=fuel_type)

    # Apply ordering for consistent pagination
    qs = qs.order_by('brand', 'name')

    # --- Apply Pagination ---
    paginator = Paginator(qs, 6)  # 6 cars per page
    try:
        page_obj = paginator.page(page_number)
    except PageNotAnInteger:
        page_obj = paginator.page(1)
    except EmptyPage:
        page_obj = paginator.page(paginator.num_pages)

    # --- Prepare context for the partial template ---
    context = {
        "page_obj": page_obj,
        "filter_params": request.GET
    }

    # --- Render PARTIAL Template ---
    return render(request, "rentals/partials/_car_listing_results.html", context)


@login_required
def book_car(request, car_id):
    """
    Checks for existing active bookings, then stores selected car details
    in session and renders the initial booking page.
    Requires user to be logged in.
    """
    car = get_object_or_404(Car, id=car_id)

    # --- Check for existing in-progress bookings ---
    if not request.user.profile.can_book():
        messages.error(
            request,
            "You cannot make a new booking at this time. "
            "Please complete your existing booking or verify your account."
        )
        return redirect('booking_list')
    # --- End Check ---

    # --- If no active booking, proceed with clearing old session data ---
    request.session.pop('booking_details', None)
    request.session.pop('personal_info', None)
    # request.session.pop('selected_car', None) # Don't clear selected_car here

    # --- Store new selected car details ---
    request.session["selected_car"] = {
        "id": car.id,
        "name": car.name,
        "brand": car.get_brand_display(),
        "fuel_type": car.get_fuel_type_display(),
        "transmission": car.get_transmission_display(),
        "category": car.get_category_display(),
        "mileage": car.mileage,
        "seats": car.seats,
        "price": str(car.price),
        "image_url": car.image.url if car.image else "",
    }
    request.session.modified = True

    # --- Get all pickup locations (excluding rental office - that's only for return) ---
    pickup_locations = PickupLocation.objects.filter(is_rental_office=False).order_by('name')

    # --- Check for active rental to restrict date picker ---
    from bookings.models import Booking
    active_booking = Booking.objects.filter(
        user=request.user,
        status=Booking.Status.PAID,
        car_instance__status='in_use'
    ).first()
    
    active_booking_return_date = None
    if active_booking:
        active_booking_return_date = active_booking.return_date.strftime('%Y-%m-%d')

    # --- Prepare context for the main booking template ---
    context = {
        "car": car,
        "session_details": {}, # Provide the expected key for the partial
        "pickup_locations": pickup_locations,
        "active_booking_return_date": active_booking_return_date
    }
    # Driver service context required by booking_step_1.html
    try:
        total_driver_count = Driver.objects.filter(status=Driver.Status.AVAILABLE).count()
    except Exception:
        # Fallback: if Driver model or status not available, assume zero
        total_driver_count = 0

    driver_service_available = bool(getattr(car, 'driver_available', False))

    context.update({
        "total_driver_count": total_driver_count,
        "driver_service_available": driver_service_available,
    })

    # --- Render the initial booking form ---
    return render(request, "bookings/bookings.html", context)