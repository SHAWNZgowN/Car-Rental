import uuid
from django.core.paginator import Paginator, EmptyPage, PageNotAnInteger
from django.shortcuts import render, redirect
from django.contrib.auth.decorators import login_required
from decimal import Decimal
from datetime import datetime, timedelta
from .models import Booking, Payment, PickupLocation, BookingExtension
from rentals.models import Car, CarInstance, Driver
from users.models import Profile
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from config.utils.messages import add_message
from django.utils.dateparse import parse_date
from django.db import transaction
from django.views.decorators.csrf import csrf_exempt
from django.http import JsonResponse
from .services.paymongo_service import paymongo, PayMongoError
from django.conf import settings
from django.views.decorators.http import require_POST
import json
import traceback
import logging 
from django.urls import reverse
from django.utils import timezone
from django.contrib.auth.models import User
from admin_panel.models import Notification
from django.urls import reverse

logger = logging.getLogger(__name__) # Optional
from .helpers import find_available_instance, calculate_booking_costs

def format_time_24_hour(time_str_12hr):
    if not time_str_12hr:
        return ""
    try:
        # Parse the 12-hour format with AM/PM
        time_obj = datetime.strptime(time_str_12hr, "%I:%M %p").time()
        # Format back into 24-hour string HH:MM
        return time_obj.strftime("%H:%M")
    except ValueError:
        # Handle case where input string might not be in the expected format
        return "" # Or maybe return the original string?

# --- Helper function to convert 24hr HH:MM string to 12hr AM/PM string ---
def format_time_12_hour(time_str_24hr):
    if not time_str_24hr:
        return ""
    try:
        # Parse the 24-hour format
        time_obj = datetime.strptime(time_str_24hr, "%H:%M").time()
        # Format back into 12-hour string with AM/PM
        return time_obj.strftime("%I:%M %p").lstrip('0') # Remove leading zero if present
    except ValueError:
        return ""

# Create your views here.
@login_required
def booking(request):
    # Get the selected car from session
    selected_car = request.session.get("selected_car", {})
    car_id = selected_car.get("id")
    
    # If no car is selected, redirect to rentals page
    if not car_id:
        add_message(request, "warning", "Please select a car first before proceeding to booking.")
        return redirect('rentals')
    
    # Get the car object
    car = get_object_or_404(Car, id=car_id)
    
    return render(request, 'bookings/bookings.html', {'car': car})

@login_required
def booking_list(request):
        """
        Displays the list of user bookings, handling filtering by tab (recent/history)
        and pagination. Responds with full page or partial content for HTMX requests.
        """
        # Check and cancel any expired approved bookings before querying
        from .helpers import check_and_cancel_expired_bookings
        check_and_cancel_expired_bookings()
        
        # Determine the requested tab (default to 'recent')
        tab = request.GET.get('tab', 'recent')

        # Base queryset for the logged-in user with extension count annotation
        from django.db.models import Count, Q
        base_queryset = Booking.objects.filter(user=request.user).select_related('car').annotate(
            extension_count=Count(
                'extensions',
                filter=Q(extensions__status=BookingExtension.Status.PAID)
            )
        )

        # Filter based on the selected tab
        if tab == 'history':
            statuses = [Booking.Status.DECLINED, Booking.Status.COMPLETED]
            # Order by updated_at descending so most recently changed bookings appear first
            # This makes declined bookings immediately visible at the top
            queryset = base_queryset.filter(status__in=statuses).order_by('-updated_at', '-created_at')
        elif tab == 'advance':
            # NEW: Filter for Advance Bookings (waiting for return)
            statuses = [Booking.Status.PENDING_CONFIRMATION]
            queryset = base_queryset.filter(status__in=statuses).order_by('pickup_date', 'created_at')
        else: # Default to 'recent'
            tab = 'recent' # Ensure tab variable is explicitly 'recent' for context
            statuses = [Booking.Status.PENDING, Booking.Status.APPROVED, Booking.Status.PAID, Booking.Status.PENALTY]
            # Optionally filter out past approved bookings from 'recent' if desired
            # from django.utils import timezone
            # today = timezone.localdate()
            # queryset = base_queryset.filter(status__in=statuses, return_date__gte=today).order_by('pickup_date', 'created_at')
            # For simplicity now, let's keep all pending/approved in recent:
            queryset = base_queryset.filter(status__in=statuses).order_by('pickup_date', 'created_at') # Order upcoming first

        # Pagination
        paginate_by = 5 # Adjust as needed
        paginator = Paginator(queryset, paginate_by)
        page_number = request.GET.get('page')

        # Use paginator.get_page() to handle invalid page numbers gracefully
        page_obj = paginator.get_page(page_number)

        # Determine template based on request type (HTMX or full page load)
        if request.htmx:
            template_name = 'bookings/partials/_booking_list_content.html'
        else:
            template_name = 'bookings/booking-list.html'

        context = {
            'bookings': page_obj, # Pass the Page object
            'current_tab': tab,   # Pass the active tab name
            'BOOKING_EXPIRY_SECONDS': settings.BOOKING_EXPIRY_SECONDS,  # Pass expiry seconds to template
        }

        return render(request, template_name, context)

@login_required
def checkout(request, booking_id):
    booking = get_object_or_404(Booking, id=booking_id)
    
    context = {
        'booking': booking,
        'PAYMONGO_PUBLIC_KEY': settings.PAYMONGO_PUBLIC_KEY,
    }

    if booking.with_driver:
        # Initialize counts and rates
        weekday_days = 0
        weekend_days = 0
        
        # Get rates from the related car object
        driver_weekday_rate = booking.car.driver_price_per_day
        driver_weekend_rate = booking.car.driver_weekend_rate

        # Iterate through the booking date range
        current_date = booking.pickup_date
        while current_date < booking.return_date:
            # Monday is 0 and Sunday is 6
            if current_date.weekday() < 5:
                weekday_days += 1
            else:
                weekend_days += 1
            current_date += timedelta(days=1)

        # Add the calculated details to the context
        context.update({
            'weekday_days': weekday_days,
            'weekend_days': weekend_days,
            'driver_weekday_rate': driver_weekday_rate,
            'driver_weekend_rate': driver_weekend_rate,
        })

    return render(request, 'bookings/checkout.html', context)

@login_required
def booking_step_1(request, car_id):
    # Get the car object
    car = get_object_or_404(Car, id=car_id)
    
    # Get all pickup locations (excluding rental office - that's only for return)
    pickup_locations = PickupLocation.objects.filter(is_rental_office=False).order_by('name')
    
    # Check for active rental to restrict date picker
    active_booking = Booking.objects.filter(
        user=request.user,
        status=Booking.Status.PAID,
        car_instance__status='in_use'
    ).first()
    
    active_booking_return_date = None
    if active_booking:
        active_booking_return_date = active_booking.return_date.strftime('%Y-%m-%d')
    
    context = {
        'session_details': request.session.get('booking_details', {}),
        'car': car,
        'pickup_locations': pickup_locations,
        'active_booking_return_date': active_booking_return_date,
        'driver_service_available': car.driver_available,
        'total_driver_count': Driver.objects.filter(status=Driver.Status.AVAILABLE).count(),
    }

    if request.method == "POST":
        pickup_date_str = request.POST.get("pickup_date")
        return_date_str = request.POST.get("return_date")
        pickup_time_str = request.POST.get("pickup_time")
        pickup_location = request.POST.get("pickup_location")
        payment_method = request.POST.get("payment_method")
        with_driver = request.POST.get("with_driver") == "on"  # Checkbox value handling

        context['submitted_data'] = request.POST

        pickup_dt = None
        return_dt = None
        validation_passed = True
        today = timezone.localdate() # Get today's date once

        try:
            # Attempt parsing first
            if pickup_date_str and pickup_time_str:
                pickup_dt = datetime.strptime(f"{pickup_date_str} {pickup_time_str}", "%Y-%m-%d %H:%M")
            if return_date_str:
                return_dt = datetime.strptime(return_date_str, "%Y-%m-%d")

            # --- Refined Validation Flow ---
            if not pickup_dt or not return_dt:
                 # Fail if either date/time couldn't be parsed or wasn't provided
                 add_message(request, "Please select valid pickup and return dates.", level='error')
                 validation_passed = False
            # Only proceed with comparisons if both dates are valid datetime objects
            elif pickup_dt.date() <= today: # Check if pickup date is today or in the past
                 add_message(request, "Bookings must be made at least 1 day in advance.", level='error')
                 validation_passed = False
            elif return_dt.date() < pickup_dt.date(): # Check if return is not before pickup
                add_message(request, "Return date must be on or after the pickup date.", level='error')
                validation_passed = False
            # Removed the duplicate check here

        except ValueError:
            add_message(request, "Invalid date or time format entered.", level='error')
            validation_passed = False
            # Ensure pickup_dt is None if parsing failed mid-way, although it should be already
            pickup_dt = None
            return_dt = None


        # --- Validate other fields (outside the try/except for parsing) ---
        if not pickup_location:
             add_message(request, "Please enter a pickup location.", level='error')
             validation_passed = False
        if not payment_method:
             add_message(request, "Please select a payment method.", level='error')
             validation_passed = False

        # --- Availability Check (New) ---
        if validation_passed and pickup_dt and return_dt:
            # --- NEW: Check for active rental conflict (user has ongoing booking) ---
            active_booking = Booking.objects.filter(
                user=request.user,
                status=Booking.Status.PAID,
                car_instance__status='in_use'
            ).first()
            
            if active_booking:
                # User has an active rental
                from django.conf import settings
                buffer_days = getattr(settings, 'ADVANCE_BOOKING_MAINTENANCE_BUFFER_DAYS', 2)
                
                # --- GAPLESS EXTENSION: Bypass buffer if booking the SAME car ---
                is_same_car = (active_booking.car_id == car.id)
                
                if is_same_car:
                    # User is rebooking their own car - allow pickup on or after return date (no buffer)
                    earliest_allowed = active_booking.return_date
                    if pickup_dt.date() < earliest_allowed:
                        add_message(
                            request,
                            f"You are currently renting this car until {active_booking.return_date.strftime('%b %d, %Y')}. "
                            f"You can extend or re-book starting from {earliest_allowed.strftime('%b %d, %Y')}.",
                            level='error'
                        )
                        validation_passed = False
                else:
                    # User is booking a DIFFERENT car - enforce full buffer
                    earliest_allowed = active_booking.return_date + timezone.timedelta(days=buffer_days)
                    if pickup_dt.date() < earliest_allowed:
                        add_message(
                            request,
                            f"You have an ongoing rental until {active_booking.return_date.strftime('%b %d, %Y')}. "
                            f"You can only book a new car starting from {earliest_allowed.strftime('%b %d, %Y')} "
                            f"(includes {buffer_days}-day maintenance buffer).",
                            level='error'
                        )
                        validation_passed = False
            
            # --- NEW: Global pickup-date conflict (fleet-wide) ---
            # If any booking exists with the same pickup date (any car) and an
            # active status, block this pickup date globally.
            if validation_passed:
                global_conflict = Booking.objects.filter(
                    pickup_date=pickup_dt.date(),
                    status__in=[
                        Booking.Status.PENDING,
                        Booking.Status.APPROVED,
                        Booking.Status.PAID,
                        Booking.Status.PENDING_CONFIRMATION
                    ]
                ).exclude(
                    # Exclude pickups that are already completed (car is IN_USE)
                    car_instance__status='in_use'
                ).exists()

                if global_conflict:
                    add_message(
                        request,
                        "Selected pickup date is no longer available. Another booking exists for this date across the fleet.",
                        level='error'
                    )
                    validation_passed = False

            # Check if an instance is immediately available for Standard Booking
            if validation_passed:
                # Use find_available_instance to see if we can perform a Standard Booking
                # (Requires an instance with status=AVAILABLE)
                from bookings.helpers import find_available_instance
                standard_instance = find_available_instance(
                    car, 
                    pickup_date=pickup_dt.date(),
                    return_date=return_dt.date()
                )
                
                if not standard_instance:
                    # No standard instance available (either all booked, or only IN_USE cars available)
                    # --- NEW: Check for Advance Booking eligibility ---
                    from bookings.services import AdvanceBookingService
                    advance_eligibility = AdvanceBookingService.check_advance_eligibility(
                        car=car,
                        pickup_date=pickup_dt.date(),
                        return_date=return_dt.date()
                    )
                    
                    if advance_eligibility['is_eligible']:
                        # --- NEW: Validate buffer for advance bookings ---
                        # Ensure pickup date respects the maintenance buffer after active renter's return
                        active_bookings = advance_eligibility.get('active_bookings', [])
                        if active_bookings:
                            from django.conf import settings
                            buffer_days = getattr(settings, 'ADVANCE_BOOKING_MAINTENANCE_BUFFER_DAYS', 2)
                            active_booking_obj = active_bookings[0]
                            active_return = active_booking_obj.return_date
                            
                            # --- GAPLESS EXTENSION: Check if same user is rebooking ---
                            is_same_user = (active_booking_obj.user_id == request.user.id)
                            
                            if is_same_user:
                                # Same user rebooking their own car - no buffer needed
                                earliest_allowed = active_return
                                if pickup_dt.date() < earliest_allowed:
                                    add_message(
                                        request,
                                        f"You are renting this car until {active_return.strftime('%b %d, %Y')}. "
                                        f"You can re-book starting from {earliest_allowed.strftime('%b %d, %Y')}.",
                                        level='error'
                                    )
                                    validation_passed = False
                            else:
                                # Different user - enforce full buffer
                                earliest_allowed = active_return + timezone.timedelta(days=buffer_days + 1)
                                if pickup_dt.date() <= active_return + timezone.timedelta(days=buffer_days):
                                    add_message(
                                        request,
                                        f"This car is in use until {active_return.strftime('%b %d, %Y')}. "
                                        f"Please select a pickup date on or after {earliest_allowed.strftime('%b %d, %Y')} "
                                        f"(includes {buffer_days}-day maintenance buffer).",
                                        level='error'
                                    )
                                    validation_passed = False
                        
                        # If buffer validation passed, show advance booking UI
                        if validation_passed:
                            context['is_advance_booking_possible'] = True
                            context['advance_eligible_instances'] = advance_eligibility['eligible_instances']
                            context['advance_active_bookings'] = advance_eligibility['active_bookings']
                            context['advance_earliest_available'] = advance_eligibility['earliest_available']
                            
                            # Don't fail validation, but show advance booking UI instead
                            add_message(
                                request,
                                f"This car is currently in use but will be available for your dates. "
                                f"You can request an Advance Booking.",
                                level='info'
                            )
                    else:
                        # No standard or advance availability
                        add_message(
                            request, 
                            f"Sorry, {car.name} is not available for the selected dates. "
                            "Please choose different dates or select another car.",
                            level='error'
                        )
                        validation_passed = False
            
            # --- NEW: Driver availability check ---
            if validation_passed and with_driver:
                # Check if car offers driver service
                if not car.driver_available:
                    add_message(
                        request,
                        "Driver service is not available for this vehicle.",
                        level='error'
                    )
                    validation_passed = False
                else:
                    # Check global driver pool availability
                    available_driver_count = Driver.get_available_driver_count(
                        pickup_date=pickup_dt.date(),
                        return_date=return_dt.date()
                    )
                    
                    if available_driver_count <= 0:
                        add_message(
                            request,
                            "No drivers available for the selected dates. "
                            "Please choose different dates or proceed without a driver.",
                            level='error'
                        )
                        validation_passed = False
                    
                    # Add available_driver_count to context for template display
                    context['available_driver_count'] = available_driver_count
        
        # --- Final Check and Action ---
        if not validation_passed:
            # Re-render the same partial with error messages and submitted data
            return render(request, "bookings/partials/booking_step_1.html", context)
        else:
            # --- If validation passes, save to session ---
            is_advance = context.get('is_advance_booking_possible', False)
            
            request.session["booking_details"] = {
                "pickup_date": pickup_date_str,
                "return_date": return_date_str,
                "pickup_time": format_time_12_hour(pickup_time_str),
                "pickup_time_24hr": pickup_time_str,
                "pickup_location": pickup_location,
                "payment_method": payment_method,
                "with_driver": with_driver,
                "is_advance_booking": is_advance,  # NEW: Track if this is an advance booking
            }
            request.session.modified = True

            # --- Check if user is verified ---
            user_profile = request.user.profile
            is_verified = user_profile.status == Profile.Status.VERIFIED

            if is_verified:
                # --- VERIFIED USER: Skip Step 2, go directly to Summary ---
                # Populate personal info from profile
                request.session["personal_info"] = {
                    "first_name": request.user.first_name or "",
                    "last_name": request.user.last_name or "",
                    "fb_username": user_profile.fb_username or "",
                    "phone": user_profile.phone or "",
                }
                request.session.modified = True

                # Calculate costs using helper
                costs = calculate_booking_costs(car, request.session["booking_details"])
                
                # Update session with calculated costs
                booking_details = request.session["booking_details"]
                booking_details.update({
                    "number_of_days": costs["number_of_days"],
                    "convenience_fee": float(costs["convenience_fee"]),
                    "grand_total": float(costs["grand_total"]),
                    "driver_fee": float(costs["driver_fee"]),
                    "weekday_days": costs["weekday_days"],
                    "weekend_days": costs["weekend_days"],
                    "driver_weekday_rate": float(costs["driver_weekday_rate"]),
                    "driver_weekend_rate": float(costs["driver_weekend_rate"]),
                })
                request.session["booking_details"] = booking_details
                request.session.modified = True

                # Render summary directly with verified flag
                summary_context = {
                    "car": car,
                    "booking_details": booking_details,
                    "personal_info": request.session["personal_info"],
                    "number_of_days": costs["number_of_days"],
                    "total_price": costs["total_price"],
                    "driver_fee": costs["driver_fee"],
                    "convenience_fee": costs["convenience_fee"],
                    "grand_total": costs["grand_total"],
                    "with_driver": with_driver,
                    "weekday_days": costs["weekday_days"],
                    "weekend_days": costs["weekend_days"],
                    "driver_weekday_rate": costs["driver_weekday_rate"],
                    "driver_weekend_rate": costs["driver_weekend_rate"],
                    "is_verified": True,
                    "profile": user_profile,
                    "is_advance_booking": is_advance,
                }
                return render(request, "bookings/partials/booking_summary.html", summary_context)
            else:
                # --- UNVERIFIED USER: Load Step 2 ---
                return render(request, "bookings/partials/booking_step_2.html", {
                    'session_info': request.session.get('personal_info', {}),
                    'car': car
                })

    # --- GET Request Logic (Remains the same) ---
    if 'session_details' in context and context['session_details']:
        context['session_details']['pickup_time_24hr_for_input'] = format_time_24_hour(context['session_details'].get('pickup_time'))

    return render(request, "bookings/partials/booking_step_1.html", context)

@login_required
def booking_step_2(request):
    # Get car info from session
    selected_car = request.session.get("selected_car", {})
    car_id = selected_car.get("id")
    car = None
    if car_id:
        car = get_object_or_404(Car, id=car_id)
    
    context = {
        # Pre-populate with session data if it exists (for back navigation)
        'session_info': request.session.get('personal_info', {}),
        'car': car
    }

    if request.method == "POST":
        # Get data
        first_name = request.POST.get("first_name", "").strip()
        last_name = request.POST.get("last_name", "").strip()
        fb_username = request.POST.get("fb_username", "").strip()
        phone = request.POST.get("phone", "").strip()

        # --- Store raw POST data for re-rendering form on error ---
        context['submitted_data'] = request.POST
        
        # --- Field-specific errors for inline display ---
        field_errors = {}

        # --- Server-side validation using helpers ---
        from bookings.helpers import validate_ph_phone, validate_name
        
        validation_passed = True
        
        # Validate first name
        first_valid, first_error = validate_name(first_name, "First name")
        if not first_valid:
            field_errors['first_name'] = first_error
            validation_passed = False
        
        # Validate last name
        last_valid, last_error = validate_name(last_name, "Last name")
        if not last_valid:
            field_errors['last_name'] = last_error
            validation_passed = False
        
        # Validate phone number (PH format)
        phone_valid, phone_normalized, phone_error = validate_ph_phone(phone)
        if not phone_valid:
            field_errors['phone'] = phone_error
            validation_passed = False

        # Pass field errors to template for inline display
        context['field_errors'] = field_errors

        if not validation_passed:
            # Show summary message
            add_message(request, "Please correct the errors below.", level='error')
            # Re-render the same partial with error messages and submitted data
            return render(request, "bookings/partials/booking_step_2.html", context)

        # --- If validation passes, save to session ---
        # Store NORMALIZED phone number
        request.session["personal_info"] = {
            "first_name": first_name,
            "last_name": last_name,
            "fb_username": fb_username,
            "phone": phone_normalized,  # Normalized to 09XXXXXXXXX format
        }
        request.session.modified = True

        # Trigger the booking_summary logic via HTMX response
        booking_details = request.session.get("booking_details", {})
        personal_info = request.session.get("personal_info", {})

        # --- Calculate costs using helper function ---
        costs = calculate_booking_costs(car, booking_details)
        
        # Store detailed breakdown in session
        booking_details.update({
            "number_of_days": costs["number_of_days"],
            "convenience_fee": float(costs["convenience_fee"]),
            "grand_total": float(costs["grand_total"]),
            "driver_fee": float(costs["driver_fee"]),
            "weekday_days": costs["weekday_days"],
            "weekend_days": costs["weekend_days"],
            "driver_weekday_rate": float(costs["driver_weekday_rate"]),
            "driver_weekend_rate": float(costs["driver_weekend_rate"]),
        })
        request.session["booking_details"] = booking_details
        request.session.modified = True

        summary_context = {
            "car": car,
            "booking_details": booking_details,
            "personal_info": personal_info,
            "number_of_days": costs["number_of_days"],
            "total_price": costs["total_price"],
            "driver_fee": costs["driver_fee"],
            "convenience_fee": costs["convenience_fee"],
            "grand_total": costs["grand_total"],
            "with_driver": booking_details.get("with_driver", False),
            "weekday_days": costs["weekday_days"],
            "weekend_days": costs["weekend_days"],
            "driver_weekday_rate": costs["driver_weekday_rate"],
            "driver_weekend_rate": costs["driver_weekend_rate"],
            "is_verified": False,
            "profile": request.user.profile,  # Pass profile for document validation
            "is_advance_booking": booking_details.get("is_advance_booking", False),
        }
        return render(request, "bookings/partials/booking_summary.html", summary_context)

    # --- GET Request ---
    # Render step 2, pre-populated from session if available
    return render(request, "bookings/partials/booking_step_2.html", context)

@login_required
def submit_booking(request, car_id):
    # Get the actual Car object from DB
    car = get_object_or_404(Car, id=car_id)
    # Retrieve details from session (don't trust POST for these)
    booking_details = request.session.get('booking_details')
    personal_info = request.session.get('personal_info')

    # Basic check if session data exists
    if not booking_details or not personal_info:
        add_message(request, "Your session expired or booking details are missing. Please start again.", level='error')
        # Redirect to home or car list
        return redirect('home') # Make sure 'rentals:home' is correct

    if car.status == Car.Status.BOOKED:
        add_message(request, "Sorry, this car was just booked by someone else.", level='error')
        # Redirect to home or car list
        return redirect('home')

    # --- Reliable Server-Side Data ---
    try:
        pickup_date = parse_date(booking_details.get('pickup_date', ''))
        return_date = parse_date(booking_details.get('return_date', ''))
        # Use the stored 12hr format and parse it
        pickup_time_str = booking_details.get('pickup_time', '')
        pickup_time = datetime.strptime(pickup_time_str, '%I:%M %p').time() if pickup_time_str else None

        pickup_location = booking_details.get('pickup_location', '')
        payment_method = booking_details.get('payment_method', '')

        # Convert location name to PickupLocation object
        try:
            pickup_location_obj = PickupLocation.objects.get(name=pickup_location)
        except PickupLocation.DoesNotExist:
            add_message(request, "Invalid pickup location selected.", level='error')
            return redirect('home')

        # --- Validation (Robust Check) ---
        if not all([pickup_date, return_date, pickup_time, pickup_location, payment_method]):
             add_message(request, "Incomplete booking details found in session. Please restart the booking.", level='error')
             return redirect('home')

        if pickup_date > return_date: # Return date must be on or after pickup date
             add_message(request, "Return date must be on or after pickup date.", level='error')
             # Ideally redirect back to step 1? Or just fail here.
             return redirect('home') # Or redirect('bookings:booking_step_1') if possible

        # --- NEW: Double-check availability before creating booking ---
        # For advance bookings, skip standard availability check (already validated)
        is_advance_booking = booking_details.get('is_advance_booking', False)
        
        if not is_advance_booking:
            available_count = car.get_available_count_for_dates(pickup_date, return_date)
            if available_count <= 0:
                add_message(
                    request, 
                    f"Sorry, {car.name} is no longer available for the selected dates. "
                    "Please choose different dates.",
                    level='error'
                )
                return redirect('home')

        # Check for overlapping active bookings for the USER
        # (User shouldn't have multiple overlapping bookings)
        existing_user_booking = Booking.objects.filter(
            user=request.user,
            status__in=[Booking.Status.PENDING, Booking.Status.APPROVED, Booking.Status.PAID],
            pickup_date__lt=return_date, # Starts before new one ends
            return_date__gt=pickup_date # Ends after new one starts
        ).exists()

        if existing_user_booking:
             add_message(request, "You already have an active booking overlapping this period.", level='error')
             # Redirect to booking list might be better here
             return redirect('booking_list')

    except (ValueError, TypeError) as e:
         logger.error(f"Error parsing session data during submit: {e}")
         add_message(request, "There was an error processing your booking details. Please restart.", level='error')
         return redirect('home')

    # --- Server-Side Calculation (Security Fix) ---
    daily_rate = car.price # Get from the reliable Car object
    number_of_days = max((return_date - pickup_date).days, 1) # Recalculate
    
    # Check driver availability if requested
    with_driver = booking_details.get('with_driver', False)
    if with_driver:
        if not car.driver_available:
            add_message(request, "Sorry, driver service is not available for this car.", level='error')
            return redirect('home')
            
        # Check global driver pool availability
        available_driver_count = Driver.get_available_driver_count(pickup_date, return_date)
        
        if available_driver_count <= 0:
            add_message(request, "Sorry, no driver is available for the selected dates.", level='error')
            return redirect('home')

    # Let the model's save() handle total_price, convenience_fee, grand_total

    if request.method == 'POST': # Ensure it's still POST (though form submits POST)
        try:
            with transaction.atomic():
                # Update/Create Profile (Handles FILES correctly)
                user_to_update = request.user # Get the logged-in user object
                profile, created = Profile.objects.get_or_create(user=user_to_update)

                # --- Update User First/Last Name (from session) ---
                # Only update if the values from the form are not empty
                first_name_from_session = personal_info.get('first_name')
                last_name_from_session = personal_info.get('last_name')
                user_updated = False
                if first_name_from_session and user_to_update.first_name != first_name_from_session:
                    user_to_update.first_name = first_name_from_session
                    user_updated = True
                if last_name_from_session and user_to_update.last_name != last_name_from_session:
                    user_to_update.last_name = last_name_from_session
                    user_updated = True
                # Save the User model ONLY if changes were made
                if user_updated:
                    user_to_update.save(update_fields=['first_name', 'last_name'])
                    logger.info(f"Updated User names for {user_to_update.username}")
                # --- End User Update ---

                # --- Update Profile (from session & FILES) ---
                # For verified users: Update if new file uploaded, keep existing if not
                # For unverified users: Same behavior (update if present)
                profile.fb_username = personal_info.get('fb_username')
                profile.phone = personal_info.get('phone')
                
                # Valid ID - Update only if new file provided
                if 'valid_id_front' in request.FILES:
                    profile.valid_id_front = request.FILES['valid_id_front']
                if 'valid_id_back' in request.FILES:
                    profile.valid_id_back = request.FILES['valid_id_back']
                
                # Driver's License - Update only if new file provided (and not with_driver)
                if not with_driver:
                    if 'drivers_license_front' in request.FILES:
                        profile.drivers_license_front = request.FILES['drivers_license_front']
                    if 'drivers_license_back' in request.FILES:
                        profile.drivers_license_back = request.FILES['drivers_license_back']

                profile.save()

                # --- Document Validation: Check required documents before creating booking ---
                # Valid ID (Front & Back) is ALWAYS required for all bookings
                missing_docs = []
                if not profile.valid_id_front:
                    missing_docs.append("Valid ID (Front)")
                if not profile.valid_id_back:
                    missing_docs.append("Valid ID (Back)")
                
                # Driver's License (Front & Back) is required for Self-Drive bookings only
                if not with_driver:
                    if not profile.drivers_license_front:
                        missing_docs.append("Driver's License (Front)")
                    if not profile.drivers_license_back:
                        missing_docs.append("Driver's License (Back)")
                
                if missing_docs:
                    # Build error message listing missing documents
                    missing_list = ", ".join(missing_docs)
                    error_msg = f"Required documents are missing: {missing_list}. Please upload the required documents to proceed with your booking."
                    add_message(request, error_msg, level='error')
                    # Redirect to booking list so user can try again
                    return redirect('booking_list')
                # --- End Document Validation ---

                # Create Booking (using server-side calculations where needed)
                # We'll attempt to reserve a CarInstance immediately (atomic)
                
                # Determine status based on whether this is an advance booking
                booking_status = Booking.Status.PENDING_CONFIRMATION if is_advance_booking else Booking.Status.PENDING
                
                booking = Booking.objects.create(
                    user=user_to_update, # Use the potentially updated user object
                    car=car,
                    car_instance=None,
                    pickup_date=pickup_date,
                    return_date=return_date,
                    pickup_time=pickup_time,
                    pickup_location=pickup_location_obj,
                    payment_method=payment_method,
                    with_driver=with_driver,
                    daily_rate=daily_rate,
                    number_of_days=number_of_days,
                    status=booking_status,
                    is_advance_booking=is_advance_booking,  # NEW: Track advance booking flag
                )

                if is_advance_booking:
                    # --- ADVANCE BOOKING: Use shadow locking ---
                    # Find an instance that will be available by pickup_date (currently IN_USE)
                    from bookings.services import AdvanceBookingService
                    from datetime import timedelta
                    
                    eligibility = AdvanceBookingService.check_advance_eligibility(
                        car=car,
                        pickup_date=pickup_date,
                        return_date=return_date
                    )
                    
                    if eligibility['is_eligible'] and eligibility['eligible_instances']:
                        # Lock the instance with select_for_update
                        target_instance = CarInstance.objects.select_for_update(skip_locked=True).filter(
                            pk=eligibility['eligible_instances'][0].pk
                        ).first()
                        
                        if target_instance:
                            # Shadow lock: Set blocks_car_instance but DON'T change instance status
                            booking.blocks_car_instance = target_instance
                            
                            # Set grace period (default 48 hours from settings)
                            grace_hours = getattr(settings, 'ADVANCE_BOOKING_GRACE_HOURS', 48)
                            booking.grace_period_expires = timezone.now() + timedelta(hours=grace_hours)
                            
                            # Link to the active booking being waited on
                            if eligibility['active_bookings']:
                                booking.conflicting_with_active_booking = eligibility['active_bookings'][0]
                            
                            booking.save(update_fields=[
                                'blocks_car_instance', 'grace_period_expires', 
                                'conflicting_with_active_booking', 'updated_at'
                            ])
                            
                            # Create audit trail
                            from bookings.models import AdvanceBookingRequest
                            AdvanceBookingRequest.objects.create(
                                booking=booking,
                                active_renter_booking=eligibility['active_bookings'][0] if eligibility['active_bookings'] else None,
                                status=AdvanceBookingRequest.Status.PENDING
                            )
                            
                            logger.info(
                                f"Created advance booking #{booking.id} for user {user_to_update.username}, "
                                f"shadow locking instance {target_instance.plate_number} for {pickup_date} - {return_date}"
                            )
                        else:
                            raise Exception("Could not lock the target instance for advance booking. Please try again.")
                    else:
                        raise Exception("No eligible instances for advance booking. Please try different dates.")
                else:
                    # --- STANDARD BOOKING: Reserve instance immediately ---
                    # find_available_instance supports overlap checks to respect shadow locks
                    instance = find_available_instance(
                        car, 
                        for_update=True,
                        pickup_date=pickup_date,
                        return_date=return_date
                    )
                    if instance:
                        # mark instance as booked and attach to booking
                        booking.car_instance = instance
                        booking.save(update_fields=['car_instance', 'updated_at'])
                        instance.status = CarInstance.Status.BOOKED
                        instance.save(update_fields=['status', 'updated_at'])
                    else:
                        # No instance available despite earlier availability check — abort
                        raise Exception("No available car instance to reserve. Please try different dates or a different car.")
                # The model's save() method will be called automatically by create()

                # --- Create Notification for Admins ---
                admins = User.objects.filter(is_staff=True)
                for admin in admins:
                    Notification.objects.create(
                        user=admin,
                        message=f"New booking #{booking.id} from {booking.user.username} requires approval.",
                        link=f"/admin_panel/adminBookings/?tab=bookings&highlight={booking.id}"
                    )
                # --- End Notification ---

                # NOTE: Car status is no longer updated here - status is now per-instance
                # Car remains AVAILABLE - specific instance will be marked BOOKED when assigned

                # Clear session data after successful booking
                request.session.pop('booking_details', None)
                request.session.pop('personal_info', None)
                request.session.pop('selected_car', None)

                add_message(request, "Booking submitted successfully! Awaiting confirmation or payment.", level='success')

                # Redirect based on payment method
                if booking.payment_method == Booking.PaymentMethod.ONLINE_PAYMENT:
                    # Redirect to checkout page to initiate payment
                    return redirect('booking_list')
                else:
                    # Redirect to booking list or a confirmation page for pay-on-pickup
                    return redirect('booking_list')

        except Exception as e:
            logger.error(f"Error during booking submission transaction: {e}", exc_info=True)
            add_message(request, f"An unexpected error occurred while saving your booking: {str(e)}. Please try again.", level='error')
            # Don't redirect to car_list, maybe back to summary or home?
            # Consider rendering the summary page again with an error message.
            # For now, redirect home
            return redirect('home')

    # Should not happen if form uses POST, but as a fallback
    add_message(request, "Invalid request method for submitting booking.", level='error')
    return redirect('home')

@require_POST # Only allow POST requests for actions that change data
@login_required # Ensure user is logged in
def cancel_booking(request, booking_id):
    """
    Handles the cancellation of a booking by changing its status
    and making the associated car available again.
    """
    try:
        # Get the booking, ensuring it belongs to the current user
        booking = get_object_or_404(Booking, id=booking_id, user=request.user)

        # --- Business Logic: Check if cancellation is allowed ---
        # Example: Allow cancellation only for 'pending' or 'approved' bookings
        # You might add more rules, e.g., not allowed within 24 hours of pickup
        if booking.status not in [Booking.Status.PENDING, Booking.Status.APPROVED, Booking.Status.PENDING_CONFIRMATION]:
            add_message(request, f"Booking #{booking.id} cannot be cancelled because its status is '{booking.get_status_display()}'.", level='error')
            return redirect('booking_list') # Use your booking list URL name

        # --- Perform cancellation within a database transaction ---
        with transaction.atomic():
            # 1. Update Booking status
            booking.status = Booking.Status.CANCELED
            booking.save(update_fields=['status']) # Save only the status field
            
            # 1.5 Clear shadow lock for advance bookings
            if booking.blocks_car_instance:
                booking.blocks_car_instance = None
                booking.save(update_fields=['blocks_car_instance'])
                logger.info(f"Cleared shadow lock for cancelled advance booking #{booking.id}")

            # --- Create Notification for Admins ---
            admins = User.objects.filter(is_staff=True)
            for admin in admins:
                Notification.objects.create(
                    user=admin,
                    message=f"Booking #{booking.id} was cancelled by {booking.user.username}.",
                    link=f"/admin_panel/adminBookings/?tab=bookings&status=canceled&highlight={booking.id}"
                )
            # --- End Notification ---

            # 2. Free the assigned car instance (if any)
            if booking.car_instance:
                booking.car_instance.status = CarInstance.Status.AVAILABLE
                booking.car_instance.save(update_fields=['status'])
                logger.info(f"Freed CarInstance {booking.car_instance.plate_number} from cancelled booking {booking.id}")
            
            # 3. Free the assigned driver (if any)
            if booking.driver:
                try:
                    booking.driver.status = Driver.Status.AVAILABLE
                    booking.driver.save(update_fields=['status'])
                except Exception:
                    logger.exception("Failed to free driver for cancelled booking %s", booking.id)
                
        add_message(request, f"Booking has been successfully cancelled.", level='success')

    except Booking.DoesNotExist:
        # This case is handled by get_object_or_404, but good practice
        add_message(request, "Booking not found.", level='error')
    except Exception as e:
        # Catch unexpected errors during the process
        logger.error(f"Error cancelling booking {booking_id}: {e}", exc_info=True)
        add_message(request, "An unexpected error occurred while trying to cancel the booking. Please try again.", level='error')

    return redirect('booking_list') # Redirect back to the list


@csrf_exempt # Keep csrf_exempt if requests are coming directly from JS without a form
@require_POST # Ensure this view only accepts POST requests
def create_payment_intent(request, booking_id):
    try:
        booking = get_object_or_404(Booking, pk=booking_id, user=request.user) # Add user check for security

        if booking.payment_method != Booking.PaymentMethod.ONLINE_PAYMENT:
            logger.warning(f"Attempt to create PI for non-online payment booking: {booking_id}")
            return JsonResponse({"error": "Booking is not for online payment."}, status=400)

        # Check if a payment intent already exists for this booking? (Optional but good practice)
        existing_payment = Payment.objects.filter(booking=booking).first()
        if existing_payment and existing_payment.status != Payment.PaymentStatus.FAILED:
             # Decide how to handle: maybe retrieve existing PI or block creation
             logger.info(f"Payment Intent already exists for booking {booking_id}: {existing_payment.payment_intent_id}")
             # For simplicity now, let's allow creating a new one, but consider this logic
             # return JsonResponse({"error": "Payment already initiated."}, status=400)


        amount = int(booking.grand_total * 100) # Ensure grand_total is calculated correctly and > 0
        if amount <= 0:
             logger.error(f"Invalid amount calculated for booking {booking_id}: {amount}")
             return JsonResponse({"error": "Invalid payment amount."}, status=400)

        logger.info(f"Attempting to create PaymentIntent with amount: {amount}, booking ID: {booking.id}")
        # logger.debug(f"Using PayMongo Key: {settings.PAYMONGO_SECRET_KEY[:10]}...")

        intent_result = paymongo.create_payment_intent(
            amount=amount,
            description=f"Rental Booking #{booking.id} - {booking.car.name}",
            payment_methods=['gcash'],
            statement_descriptor='YourRentalCoName',
            metadata={
                'booking_id': str(booking.id),
                'user_id': str(request.user.id),
                'car_id': str(booking.car.id),
            }
        )

        # Access result attributes from dict
        payment_intent_id = intent_result['id']
        client_key = intent_result['client_key']
        next_action = intent_result.get('next_action')
        status = intent_result.get('status', 'unknown')

        logger.info(f"PaymentIntent created successfully: ID={payment_intent_id}, Status={status}, ClientKey={client_key}")
        if next_action:
            logger.debug(f"Next Action details: {next_action}")

        # Store the initial Payment record (optional, but good for tracking)
        Payment.objects.update_or_create(
            booking=booking,
            defaults={
                'amount': booking.grand_total,
                'status': status, # Store initial status
                'payment_intent_id': payment_intent_id,
                # payment_method_id will be updated later if needed
                'raw_response': None # Or store initial intent_object if needed (careful with size)
            }
        )

        return JsonResponse({
            "payment_intent_id": payment_intent_id,
            "client_key": client_key,
            "next_action": next_action, # Pass the whole next_action object/dict
        })

    except Booking.DoesNotExist:
        logger.error(f"Booking not found for ID: {booking_id} or user mismatch.")
        return JsonResponse({"error": "Booking not found or access denied."}, status=404)
    except PayMongoError as e:
        # Log PayMongo specific errors
        logger.error(f"PayMongo API Error creating intent for booking {booking_id}: {e}", exc_info=True)
        return JsonResponse({"error": f"Payment Gateway Error: {e.message}"}, status=400)
    except Exception as e:
        # Log any other unexpected errors
        logger.error(f"Unexpected Error creating intent for booking {booking_id}: {e}", exc_info=True)
        traceback.print_exc() # Print the full traceback to console during development
        return JsonResponse({"error": "An internal server error occurred while initiating payment."}, status=500)

@csrf_exempt
@require_POST
def attach_payment_method(request):
    try:
        # Add logging for the raw request body
        raw_body = request.body.decode('utf-8')
        logger.debug(f"Attach request raw body: {raw_body}")

        data = json.loads(raw_body)
        payment_intent_id = data.get('payment_intent_id')
        payment_method_id = data.get('payment_method_id')

        # Validate input
        if not payment_intent_id or not payment_method_id:
            logger.error("Missing payment_intent_id or payment_method_id in attach request")
            return JsonResponse({"error": "Missing required payment identifiers."}, status=400)

        # --- DETERMINE RETURN URL (Booking vs Extension) ---
        # Check if this is an extension payment
        is_extension = BookingExtension.objects.filter(payment_intent_id=payment_intent_id).exists()
        
        if is_extension:
            return_url = request.build_absolute_uri(reverse('extension_payment_success'))
        else:
            return_url = request.build_absolute_uri(reverse('payment_confirmation'))
        
        logger.info(f"Using return URL: {return_url} (is_extension={is_extension})")
        # --- END RETURN URL LOGIC ---

        logger.info(f"Attempting to attach PM {payment_method_id} to PI {payment_intent_id}")

        attach_result = paymongo.attach_payment_method(
            payment_intent_id=payment_intent_id,
            payment_method_id=payment_method_id,
            return_url=return_url
        )

        # Access result attributes from dict
        next_action = attach_result.get('next_action')
        status = attach_result.get('status', 'unknown')

        logger.info(f"Attach successful for PI {payment_intent_id}. Status: {status}")
        if next_action:
             logger.debug(f"Attach Next Action details: {next_action}")

        # Update the Payment record in the database (skip for extensions)
        if not is_extension:
            try:
                payment = Payment.objects.get(payment_intent_id=payment_intent_id)
                payment.payment_method_id = payment_method_id # Store the PM used
                payment.status = status # Update status after attach
                payment.save()
                logger.info(f"Updated Payment record {payment.id} for PI {payment_intent_id}")
            except Payment.DoesNotExist:
                 logger.warning(f"Payment record not found for PI {payment_intent_id} during attach update.")
            except Exception as db_err:
                 logger.error(f"DB Error updating payment during attach for PI {payment_intent_id}: {db_err}", exc_info=True)

        # Return the status and next_action for the frontend JS
        return JsonResponse({
            "status": status,
            "next_action": next_action # Send the next_action object/dict
        })

    except json.JSONDecodeError:
        logger.error("Invalid JSON received in attach_payment_method request body", exc_info=True)
        return JsonResponse({"error": "Invalid request data format."}, status=400)
    except PayMongoError as e:
        # Log PayMongo specific errors
        logger.error(f"PayMongo API Error attaching PM to PI {payment_intent_id}: {e}", exc_info=True)
        return JsonResponse({"error": f"Payment Gateway Error: {e.message}"}, status=400)
    except Exception as e:
        # Log any other unexpected errors
        logger.error(f"Unexpected Error in attach_payment_method for PI {payment_intent_id}: {e}", exc_info=True)
        traceback.print_exc() # Print traceback for dev debugging
        # Return the specific Python error message to help JS debugging
        return JsonResponse({"error": str(e)}, status=500)

def payment_success(request):
    payment_intent_id = request.GET.get("payment_intent_id")
    logger.info(f"Payment confirmation requested for PI: {payment_intent_id}")

    if not payment_intent_id:
        logger.warning("Payment confirmation page accessed without payment_intent_id.")
        add_message(request, "Payment information missing. Cannot confirm status.", level='error')
        return render(request, "bookings/payment_failed.html", {
            "message": "Missing payment intent ID."
        })

    payment = None # Initialize payment variable
    booking = None # Initialize booking variable

    try:
        # 🔍 Retrieve the payment intent from PayMongo
        logger.info(f"Retrieving Payment Intent {payment_intent_id} from PayMongo.")
        intent_result = paymongo.retrieve_payment_intent(payment_intent_id)
        status = intent_result['status']
        logger.info(f"Retrieved PI {payment_intent_id} status: {status}")

        # 🔍 Get or update the payment object locally
        payment, created = Payment.objects.update_or_create(
            payment_intent_id=payment_intent_id,
            defaults={'status': status}
        )
        if created:
             logger.warning(f"Created new Payment record for PI {payment_intent_id} during confirmation. Booking link might be missing.")
        else:
             logger.info(f"Updated Payment record {payment.id} with status {status}")

        # Assign booking from payment if available
        booking = payment.booking if payment else None


        if status == "succeeded":
            if booking:
                 # --- Generate Receipt Number if needed ---
                 if not payment.receipt_number:
                     payment.receipt_number = uuid.uuid4()
                     payment.save(update_fields=['receipt_number', 'status']) # Save both receipt and updated status
                     logger.info(f"Generated receipt number {payment.receipt_number} for Payment {payment.id}.")
                 else:
                     # If receipt exists, just ensure status is saved (update_or_create already did this)
                     logger.info(f"Receipt number {payment.receipt_number} already exists for Payment {payment.id}.")
                 # --- End Receipt Number Generation ---

                 # --- Assign CarInstance if not already assigned ---
                 if not booking.car_instance:
                     from bookings.helpers import assign_car_instance_to_booking
                     
                     success, message = assign_car_instance_to_booking(booking)
                     if success:
                         logger.info(f"Assigned car instance to booking {booking.id}: {message}")
                     else:
                         logger.error(f"Failed to assign car instance to booking {booking.id}: {message}")
                         add_message(request, f"Payment successful but instance assignment failed: {message}. Please contact support.", level='error')
                         return render(request, "bookings/partials/payment_failed.html", {
                             "message": f"Payment succeeded but instance assignment failed: {message}",
                             "payment": payment,
                             "booking": booking
                         })
                 # --- End CarInstance Assignment ---

                 # Mark the booking as PAID (only if not already)
                 if booking.status != Booking.Status.PAID:
                     booking.status = Booking.Status.PAID
                     booking.save(update_fields=['status'])
                     logger.info(f"Booking {booking.id} marked as PAID for successful payment PI {payment_intent_id}.")

                     # --- Create Notification for Admins ---
                     admins = User.objects.filter(is_staff=True)
                     for admin in admins:
                         Notification.objects.create(
                             user=admin,
                             message=f"Payment for booking #{booking.id} was successful.",
                             link=f"/admin_panel/adminBookings/?tab=pickups&highlight={booking.id}"
                         )
                     # --- End Notification ---

                 else:
                     logger.info(f"Booking {booking.id} was already PAID.")

                 add_message(request, "Payment successful! Your booking is confirmed.", level='success')
                 
                 # Calculate total extension cost
                 total_extension_cost = Decimal('0.00')
                 if booking.extensions.exists():
                     for extension in booking.extensions.filter(status='paid'):
                         total_extension_cost += extension.total
                 
                 context = {
                    "payment": payment,
                    "booking": booking,
                    "total_extension_cost": total_extension_cost,
                 }

                 if booking.with_driver:
                    weekday_days = 0
                    weekend_days = 0
                    driver_weekday_rate = booking.car.driver_price_per_day
                    driver_weekend_rate = booking.car.driver_weekend_rate
                    current_date = booking.pickup_date
                    while current_date < booking.return_date:
                        if current_date.weekday() < 5:
                            weekday_days += 1
                        else:
                            weekend_days += 1
                        current_date += timedelta(days=1)
                    context.update({
                        'weekday_days': weekday_days,
                        'weekend_days': weekend_days,
                        'driver_weekday_rate': driver_weekday_rate,
                        'driver_weekend_rate': driver_weekend_rate,
                    })
                 # Pass necessary objects to the template
                 return render(request, "bookings/partials/payment_success.html", context)
            else:
                 logger.error(f"Payment record {payment.id} for PI {payment_intent_id} has no associated booking.")
                 add_message(request, "Payment succeeded but could not link to booking.", level='error')
                 return render(request, "bookings/payment_failed.html", {
                    "message": "Payment verification error. Please contact support.",
                    "payment": payment # Pass payment even if booking link failed
                 })

        elif status in ["processing", "awaiting_payment_method", "awaiting_next_action"]:
            logger.info(f"Payment PI {payment_intent_id} is still pending with status: {status}")

            # Prepare context data for the template
            context = {
                'title': "Payment Processing", # Set a title for the template
                'message': "Your payment is currently being processed.",
                'details': f"The current status is '{status}'. This might take a moment. Please wait or check your booking details page later for the final status.",
                'payment_intent_id': payment_intent_id,
                # Add the booking object if your 'payment_failed.html' template uses it
                # 'booking': booking, # Make sure 'booking' is available in this scope
                'is_pending_status': True, # Add a flag to differentiate from actual failures
            }

            # Remove the messages.info if the template handles the display
            add_message(request, f"Payment is still processing (status: {status}). Please wait or check back.", level='error')

            # Render the specific template instead of redirecting
            # Ensure the template path is correct relative to your template directories
            return render(request, 'bookings/partials/payment_failed.html', context)


        else: # Failed, cancelled, etc.
             logger.warning(f"Payment PI {payment_intent_id} failed or was cancelled. Status: {status}")
             # Optionally update Booking status
             # if booking and booking.status == Booking.Status.PENDING:
             #      booking.status = Booking.Status.CANCELED
             #      booking.save(update_fields=['status'])
             add_message(request, f"Payment was not successful (status: {status}).", level='error')
             return render(request, "bookings/partials/payment_failed.html", {
                 "message": f"Payment not successful. Status: {status}",
                 "payment": payment,
                 "booking": booking
             })

    # --- Keep existing except blocks, but ensure context is passed ---
    except Payment.DoesNotExist:
         logger.error(f"Local Payment record not found for PI {payment_intent_id} upon confirmation.")
         add_message(request, "Could not find payment record to confirm status.", level='error')
         return render(request, "bookings/partials/payment_failed.html", {
            "message": "Payment record not found."
         })
    except PayMongoError as e:
        # Handle PayMongo API errors (includes not found, validation errors, etc.)
        logger.error(f"PayMongo Error retrieving PI {payment_intent_id}: {e}", exc_info=True)
        add_message(request, f"Error verifying payment: {e.message}", level='error')
        return render(request, "bookings/partials/payment_failed.html", {
            "message": f"Error from Payment Gateway: {e.message}",
            "payment": payment
        })
    except Exception as e:
        logger.error(f"Unexpected Error in payment_success for PI {payment_intent_id}: {e}", exc_info=True)
        add_message(request, "An unexpected error occurred while verifying your payment.", level='error')
        # Try to render failed page even on unexpected error
        return render(request, "bookings/partials/payment_failed.html", {
            "message": "An internal error occurred.",
            "payment": payment,
            "booking": booking
        })
    
@login_required
def user_booking_detail_modal(request, booking_id):
    """
    Displays booking details modal for the logged-in user.
    Ensures the booking belongs to the current user.
    """
    booking = get_object_or_404(
        Booking.objects.select_related(
            'user',
            'car',
            'user__profile',
            'pickup_location',
            'payment'  # Add this to include payment data
        ),
        id=booking_id,
        user=request.user  # Ensure user can only view their own bookings
    )

    context = {'booking': booking}
    return render(request, 'admin_panel/partials/_booking_detail_modal.html', context)

@login_required
def user_declined_booking_modal(request, pk):
    """
    Displays declined booking details modal with car availability check.
    Shows "Book This Car Again" button based on car availability and user's active bookings.
    """
    booking = get_object_or_404(
        Booking.objects.select_related(
            'user',
            'car',
            'declined_by'
        ),
        id=pk,
        user=request.user,
        status=Booking.Status.DECLINED
    )
    
    # Check if car has available instances
    car_available = booking.car.instances.filter(status='available').exists()
    
    # Check if user has any active bookings (PENDING, APPROVED, or PAID)
    has_active_booking = Booking.objects.filter(
        user=request.user,
        status__in=[Booking.Status.PENDING, Booking.Status.APPROVED, Booking.Status.PAID]
    ).exists()
    
    # Determine if button should be disabled
    button_disabled = not car_available or has_active_booking
    
    # Prepare disable reason message
    disable_reason = ""
    if not car_available:
        disable_reason = "Car is currently unavailable"
    elif has_active_booking:
        disable_reason = "You have an active booking"
    
    # Prepare decline reasons for display
    decline_reasons = []
    if booking.decline_reasons:
        decline_reasons = booking.decline_reasons
    
    context = {
        'booking': booking,
        'car_available': car_available,
        'has_active_booking': has_active_booking,
        'button_disabled': button_disabled,
        'disable_reason': disable_reason,
        'decline_reasons': decline_reasons,
    }
    
    return render(request, 'bookings/partials/_user_declined_booking_modal.html', context)

@login_required
def view_booking_receipt(request, booking_id):
    """
    Displays the receipt details for a specific booking.
    Ensures the booking belongs to the user and has been paid (has a receipt number).
    """
    try:
        booking = get_object_or_404(
            Booking.objects.select_related('payment', 'car').prefetch_related('extensions'),
            id=booking_id,
            user=request.user
        )

        if not hasattr(booking, 'payment') or not booking.payment.receipt_number:
            logger.warning(f"Attempt to view receipt for booking {booking_id} without payment/receipt by user {request.user.id}")
            add_message(request, "Receipt details are not available for this booking.", level='error')
            return redirect('booking_list')

        payment = booking.payment
        
        # Calculate extension totals
        paid_extensions = booking.extensions.filter(status=BookingExtension.Status.PAID)
        total_extension_cost = sum(ext.total for ext in paid_extensions)

        context = {
            'booking': booking,
            'payment': payment,
            'total_extension_cost': total_extension_cost,
        }

        if booking.with_driver:
            weekday_days = 0
            weekend_days = 0
            driver_weekday_rate = booking.car.driver_price_per_day
            driver_weekend_rate = booking.car.driver_weekend_rate
            current_date = booking.pickup_date
            while current_date < booking.return_date:
                if current_date.weekday() < 5:
                    weekday_days += 1
                else:
                    weekend_days += 1
                current_date += timedelta(days=1)
            context.update({
                'weekday_days': weekday_days,
                'weekend_days': weekend_days,
                'driver_weekday_rate': driver_weekday_rate,
                'driver_weekend_rate': driver_weekend_rate,
            })

        return render(request, 'bookings/partials/payment_success.html', context)

    except Booking.DoesNotExist:
        add_message(request, "Booking not found.", level='error')
        return redirect('booking_list')
    except Exception as e:
        logger.error(f"Error viewing receipt for booking {booking_id}: {e}", exc_info=True)
        add_message(request, "An unexpected error occurred while trying to view the receipt.", level='error')
        return redirect('booking_list')


@login_required
def locate_return(request, booking_id):
    """
    Redirect the user to the rental office (return location) Google Maps link.
    Only the booking owner may access this. Falls back to booking list with an error
    if the rental office is not configured.
    """
    booking = get_object_or_404(Booking, id=booking_id, user=request.user)
    office = PickupLocation.get_rental_office()
    if office and office.google_maps_link:
        # Use absolute external link (Google Maps) - open in new tab by client
        return redirect(office.google_maps_link)
    add_message(request, "Rental office location is not configured. Please contact support.", level='error')
    return redirect('booking_list')


@login_required
def extension_modal(request, booking_id):
    """
    Loads the extension request modal for a specific booking.
    Only allows extension for PAID bookings with IN_USE car instances.
    """
    booking = get_object_or_404(
        Booking.objects.select_related('car', 'car_instance'),
        id=booking_id,
        user=request.user
    )
    
    # Check if extension is allowed
    if booking.status != Booking.Status.PAID:
        return JsonResponse({
            'error': 'Only paid bookings can be extended'
        }, status=400)
    
    if not booking.car_instance or booking.car_instance.status != CarInstance.Status.IN_USE:
        return JsonResponse({
            'error': 'Car must be in use to extend booking'
        }, status=400)
    
    context = {
        'booking': booking,
        'PAYMONGO_PUBLIC_KEY': settings.PAYMONGO_PUBLIC_KEY
    }
    return render(request, 'bookings/partials/_extension_modal.html', context)


@login_required
def user_booking_extensions(request, booking_id):
    """
    Displays extension history for a customer's booking.
    Shows all PAID extensions in chronological order.
    """
    booking = get_object_or_404(
        Booking.objects.prefetch_related('extensions'),
        id=booking_id,
        user=request.user
    )
    
    extensions = booking.extensions.filter(
        status=BookingExtension.Status.PAID
    ).order_by('created_at')
    
    # Calculate totals
    total_extension_cost = sum(ext.total for ext in extensions)
    total_days_added = sum(ext.number_of_days for ext in extensions)
    
    context = {
        'booking': booking,
        'extensions': extensions,
        'total_extension_cost': total_extension_cost,
        'total_days_added': total_days_added,
    }
    return render(request, 'bookings/partials/_extension_history_modal.html', context)


# ============================================================
# BOOKING EXTENSION FEATURE - BACKEND LOGIC
# ============================================================

def check_extension_feasibility(booking, new_return_date):
    """
    Validates if a booking extension is allowed.
    
    Returns:
        tuple: (allowed: bool, reason: str|None)
        
    Checks:
        1. Booking state (PAID, car IN_USE)
        2. Date validity (future, after current return)
        3. Car-level availability
        4. Instance-level conflict (same car_instance)
        5. Reserved extensions counting
    """
    # State checks
    if booking.status != Booking.Status.PAID:
        return False, "Booking must be in PAID status to extend."
    
    if not booking.car_instance:
        return False, "No vehicle assigned to this booking."
    
    if booking.car_instance.status != CarInstance.Status.IN_USE:
        return False, "Assigned vehicle is not currently in use."
    
    # Date checks
    today = timezone.localdate()
    if new_return_date <= booking.return_date:
        return False, "New return date must be after your current return date."
    
    if new_return_date < today:
        return False, "Return date cannot be in the past."
    
    # Car-level availability (exclude current booking)
    available_count = booking.car.get_available_count_for_dates(
        booking.return_date, 
        new_return_date, 
        exclude_booking_pk=booking.pk
    )
    
    # Subtract RESERVED extensions that overlap (only count non-expired, exclude this booking's extensions)
    reserved_extensions = BookingExtension.objects.filter(
        booking__car=booking.car,
        status=BookingExtension.Status.RESERVED,
        previous_return_date__lt=new_return_date,
        new_return_date__gt=booking.return_date,
        reserved_until__gt=timezone.now()  # Only count non-expired reservations
    ).exclude(booking=booking).count()  # Exclude this booking's own extensions
    
    if available_count - reserved_extensions <= 0:
        return False, "No availability for the selected extension period."
    
    # Instance-level conflict check (same physical car must be available)
    overlapping_bookings = Booking.objects.filter(
        car=booking.car,
        car_instance=booking.car_instance,
        pickup_date__lt=new_return_date,
        return_date__gt=booking.return_date,
        status__in=[Booking.Status.PENDING, Booking.Status.APPROVED, Booking.Status.PAID]
    ).exclude(pk=booking.pk).exists()
    
    if overlapping_bookings:
        return False, "Your assigned vehicle is already reserved for another booking during this period."
    
    # --- NEW: Check for Advance Booking Shadow Locks (WITH BUFFER) ---
    # An advance booking may have "reserved" this specific car instance via blocks_car_instance
    # even though car_instance is still None (waiting for active rental to complete).
    # We must prevent the active renter from extending into the period promised to the waiting customer,
    # INCLUDING the mandatory turnaround buffer for cleaning/prep.
    from django.conf import settings
    turnaround_hours = getattr(settings, 'ADVANCE_BOOKING_TURNAROUND_HOURS', 24)
    buffer_delta = timedelta(hours=turnaround_hours)
    
    # Calculate the "Buffered Return" - the date when the car would actually be ready after extension
    # For date objects, we convert hours to days (24h = 1 day)
    buffer_days = turnaround_hours // 24
    buffered_return = new_return_date + timedelta(days=buffer_days)
    
    shadow_lock_conflict = Booking.objects.filter(
        blocks_car_instance=booking.car_instance,  # Shadow Lock on THIS instance
        pickup_date__lte=buffered_return,          # Their pickup is ON or BEFORE our buffered return
        return_date__gt=booking.return_date,       # Their return is after our current return (overlap)
        status__in=[
            Booking.Status.PENDING_CONFIRMATION,   # Waiting for active rental to complete
            Booking.Status.PENDING,                # Already woken up, waiting for assignment
            Booking.Status.APPROVED                # Approved and waiting
        ]
    ).exclude(pk=booking.pk).exists()
    
    if shadow_lock_conflict:
        return False, f"Another customer has reserved this vehicle. You must return by {(new_return_date - timedelta(days=buffer_days + 1)).strftime('%b %d')} to allow for vehicle preparation."
    
    return True, None


@login_required
@require_POST
def request_extension(request, booking_id):
    """
    Step 1: Validate extension request and create RESERVED extension.
    Returns price breakdown JSON for modal display.
    """
    booking = get_object_or_404(
        Booking.objects.select_related('car', 'car_instance'),
        pk=booking_id,
        user=request.user
    )
    
    # Read from JSON body
    try:
        import json
        data = json.loads(request.body)
        new_return_str = data.get("new_return_date")
    except (json.JSONDecodeError, AttributeError):
        # Fallback to POST data
        new_return_str = request.POST.get("new_return_date")
    
    try:
        new_return_date = parse_date(new_return_str)
        if not new_return_date:
            raise ValueError("Invalid date format")
    except Exception:
        return JsonResponse({"error": "Invalid date format."}, status=400)
    
    # Validate feasibility
    allowed, reason = check_extension_feasibility(booking, new_return_date)
    if not allowed:
        return JsonResponse({"error": reason}, status=400)
    
    # Cancel any existing RESERVED extensions for this booking (user changed their mind)
    BookingExtension.objects.filter(
        booking=booking,
        status=BookingExtension.Status.RESERVED
    ).update(status=BookingExtension.Status.CANCELLED)
    
    # Calculate extension costs
    extension_days = (new_return_date - booking.return_date).days
    daily_rate = booking.car.price
    subtotal = (daily_rate * Decimal(extension_days)).quantize(Decimal('0.01'))
    
    # Driver fee calculation (if with_driver)
    driver_fee = Decimal('0.00')
    driver_weekday_days = 0
    driver_weekend_days = 0
    driver_weekday_rate = Decimal('0.00')
    driver_weekend_rate = Decimal('0.00')
    
    if booking.with_driver:
        current_date = booking.return_date
        
        for i in range(extension_days):
            check_date = current_date + timedelta(days=i)
            if check_date.weekday() >= 5:  # Sat/Sun (5=Saturday, 6=Sunday)
                driver_weekend_days += 1
            else:
                driver_weekday_days += 1
        
        driver_weekday_rate = booking.car.driver_price_per_day or Decimal('1500.00')
        driver_weekend_rate = booking.car.driver_weekend_rate or Decimal('2000.00')
        driver_fee = (
            Decimal(driver_weekday_days) * driver_weekday_rate + 
            Decimal(driver_weekend_days) * driver_weekend_rate
        ).quantize(Decimal('0.01'))
    
    # Convenience fee (2.6%)
    base_for_fee = subtotal + driver_fee
    convenience_fee = (base_for_fee * Decimal('0.026')).quantize(Decimal('0.01'))
    total = (base_for_fee + convenience_fee).quantize(Decimal('0.01'))
    
    # Create RESERVED extension (15 min TTL)
    extension = BookingExtension.objects.create(
        booking=booking,
        previous_return_date=booking.return_date,
        new_return_date=new_return_date,
        number_of_days=extension_days,
        subtotal=subtotal,
        driver_fee=driver_fee,
        convenience_fee=convenience_fee,
        total=total,
        status=BookingExtension.Status.RESERVED,
        reserved_until=timezone.now() + timedelta(minutes=15)
    )
    
    logger.info(f"Extension #{extension.id} reserved for Booking #{booking.pk} by user {request.user.username}")
    
    # Return breakdown for confirmation modal
    return JsonResponse({
        "success": True,
        "extension_id": extension.id,
        "days": extension_days,
        "subtotal": str(subtotal),
        "driver_fee": str(driver_fee),
        "driver_fee_breakdown": {
            "weekday_days": driver_weekday_days,
            "weekend_days": driver_weekend_days,
            "weekday_rate": str(driver_weekday_rate),
            "weekend_rate": str(driver_weekend_rate),
        } if booking.with_driver else None,
        "convenience_fee": str(convenience_fee),
        "total": str(total),
        "new_return_date": new_return_date.strftime("%B %d, %Y"),
        "expires_at": extension.reserved_until.isoformat()
    })


@csrf_exempt
@require_POST
def create_extension_payment_intent(request, extension_id):
    """
    Step 2: Create PayMongo payment intent for extension.
    Similar to create_payment_intent but for BookingExtension.
    """
    try:
        extension = get_object_or_404(
            BookingExtension.objects.select_related('booking__user'),
            pk=extension_id,
            booking__user=request.user
        )
        
        # Check if reservation expired
        if extension.is_reservation_expired():
            extension.status = BookingExtension.Status.CANCELLED
            extension.save(update_fields=['status', 'updated_at'])
            return JsonResponse({
                "error": "Reservation expired. Please request extension again."
            }, status=400)
        
        if extension.status != BookingExtension.Status.RESERVED:
            return JsonResponse({"error": "Invalid extension status."}, status=400)
        
        # Convert to centavos
        amount_centavos = int(extension.total * 100)
        
        try:
            # Create payment intent using service
            intent_result = paymongo.create_payment_intent(
                amount=amount_centavos,
                description=f"Booking Extension #{extension.id} - {extension.number_of_days} days",
                payment_methods=['gcash', 'paymaya', 'card'],
                statement_descriptor='Car Rental Extension',
                metadata={
                    'extension_id': str(extension.id),
                    'booking_id': str(extension.booking.id),
                    'user_id': str(request.user.id),
                }
            )
            
            # Store payment_intent_id
            extension.payment_intent_id = intent_result['id']
            extension.save(update_fields=['payment_intent_id', 'updated_at'])
            
            logger.info(f"Payment intent {intent_result['id']} created for Extension #{extension.id}")
            
            return JsonResponse({
                "success": True,
                "client_key": intent_result['client_key'],
                "payment_intent_id": intent_result['id'],
            })
            
        except PayMongoError as e:
            logger.error(f"PayMongo extension payment intent error: {e}")
            return JsonResponse({"error": f"Payment initialization failed: {e.message}"}, status=500)
            
    except Exception as e:
        logger.error(f"Error creating extension payment intent: {e}", exc_info=True)
        return JsonResponse({"error": "An error occurred."}, status=500)


@transaction.atomic
def finalize_extension(extension_id, payment_intent_id):
    """
    Step 3: Apply paid extension to booking atomically.
    Called after payment success webhook/confirmation.
    
    CRITICAL: Uses select_for_update() to prevent race conditions.
    """
    # Lock extension row (fetch related data separately to avoid outer join with FOR UPDATE)
    extension = BookingExtension.objects.select_for_update().get(pk=extension_id)
    
    # Idempotency check
    if extension.status == BookingExtension.Status.PAID:
        logger.info(f"Extension #{extension_id} already marked as PAID (idempotent)")
        return extension
    
    # Lock booking row ONLY (no select_related to avoid outer join with FOR UPDATE)
    booking = Booking.objects.select_for_update().get(pk=extension.booking_id)
    
    # Access car and car_instance separately (Django will fetch them automatically)
    # This triggers separate queries but avoids the outer join locking issue
    car = booking.car
    car_instance = booking.car_instance
    
    # Re-validate feasibility inside transaction (defensive check)
    allowed, reason = check_extension_feasibility(booking, extension.new_return_date)
    if not allowed:
        extension.status = BookingExtension.Status.FAILED
        extension.save(update_fields=['status', 'updated_at'])
        logger.error(f"Extension #{extension_id} failed validation: {reason}")
        raise ValueError(f"Extension conflict: {reason}")
    
    # Mark extension as paid
    extension.mark_paid(payment_intent_id)
    
    # Apply extension to booking (INCREMENT fields, don't recalculate)
    booking.return_date = extension.new_return_date
    booking.number_of_days += extension.number_of_days
    booking.total_price = (booking.total_price + extension.subtotal).quantize(Decimal('0.01'))
    booking.driver_fee = (booking.driver_fee + extension.driver_fee).quantize(Decimal('0.01'))
    booking.convenience_fee = (booking.convenience_fee + extension.convenience_fee).quantize(Decimal('0.01'))
    booking.grand_total = (booking.grand_total + extension.total).quantize(Decimal('0.01'))
    
    # Use skip_driver_validation=True since driver is already assigned to this booking
    # and we pre-validated availability in check_extension_feasibility
    booking.save(
        update_fields=[
            'return_date', 'number_of_days', 'total_price',
            'driver_fee', 'convenience_fee', 'grand_total', 'updated_at'
        ],
        skip_driver_validation=True
    )
    
    # Notify all staff
    staff_users = User.objects.filter(is_staff=True)
    for staff in staff_users:
        Notification.objects.create(
            user=staff,
            audience=Notification.Audience.STAFF,
            notification_type=Notification.NotificationType.BOOKING_PAID,
            title=f"Booking #{booking.pk} Extended",
            message=f"{booking.user.get_full_name() or booking.user.username} extended booking to {booking.return_date.strftime('%b %d, %Y')}. New total: ₱{booking.grand_total:,.2f}",
            link=f"/admin_panel/adminBookings/?tab=returns&highlight={booking.pk}",
            related_booking_id=booking.pk,
            icon="fa-calendar-plus",
            color="blue",
            priority=1
        )
    
    logger.info(f"Extension #{extension.id} finalized for Booking #{booking.pk}. New return: {booking.return_date}, New total: ₱{booking.grand_total}")
    
    return extension


@csrf_exempt
def extension_payment_success(request):
    """
    Step 4: Handle payment success redirect/webhook.
    """
    payment_intent_id = request.GET.get("payment_intent_id")
    
    if not payment_intent_id:
        add_message(request, "Missing payment information.", level='error')
        return redirect('booking_list')
    
    try:
        extension = BookingExtension.objects.select_related('booking').get(
            payment_intent_id=payment_intent_id
        )
        
        if extension.status == BookingExtension.Status.PAID:
            # Already processed (idempotent)
            add_message(request, "Extension payment already confirmed!", level='error')
            return redirect('booking_list')
        
        # Verify with PayMongo
        logger.info(f"Retrieving Payment Intent {payment_intent_id} for extension #{extension.id}")
        intent_result = paymongo.retrieve_payment_intent(payment_intent_id)
        status = intent_result['status']
        logger.info(f"Extension PI {payment_intent_id} status: {status}")
        
        if status == 'succeeded':
            finalized_extension = finalize_extension(extension.id, payment_intent_id)
            
            add_message(
                request,
                f"Booking extended successfully! New return date: {finalized_extension.new_return_date.strftime('%B %d, %Y')}",
                level='success'
            )
            return redirect('booking_list')
        else:
            add_message(request, f"Payment status is '{status}'. Please wait for confirmation.", level='error')
            return redirect('booking_list')
            
    except BookingExtension.DoesNotExist:
        add_message(request, "Extension record not found.", level='error')
        return redirect('booking_list')
    except PayMongoError as e:
        logger.error(f"PayMongo error verifying extension payment: {e}", exc_info=True)
        add_message(request, f"Payment verification error: {e.message}. Please contact support.", level='error')
        return redirect('booking_list')
    except Exception as e:
        logger.error(f"Extension payment confirmation error: {e}", exc_info=True)
        add_message(request, "An error occurred. Please contact support if payment was deducted.", level='error')
        return redirect('booking_list')


# =============================================================================
# PAYMONGO WEBHOOK ENDPOINT
# =============================================================================

from django.http import HttpResponse

@csrf_exempt
@require_POST
def paymongo_webhook(request):
    """
    PayMongo webhook endpoint.
    
    Handles events:
    - payment.paid: Update payment and booking status
    - payment.failed: Log and update payment status
    
    SECURITY: Verifies webhook signature before processing.
    IDEMPOTENT: Safe to receive duplicate events.
    """
    # Get signature header and raw body
    signature_header = request.headers.get('Paymongo-Signature', '')
    raw_body = request.body
    
    # Debug logging
    logger.info(f"Webhook received - Signature header: {signature_header[:100]}...")
    logger.info(f"Webhook received - Body length: {len(raw_body)} bytes")
    
    # Verify signature
    try:
        paymongo.verify_webhook_signature(
            payload=raw_body,
            signature_header=signature_header,
            webhook_secret=settings.PAYMONGO_WEBHOOK_SECRET
        )
    except PayMongoError as e:
        logger.warning(f"Webhook signature verification failed: {e}")
        return HttpResponse(status=401)
    
    # Parse the event
    try:
        event_data = json.loads(raw_body)
        event_type = event_data.get('data', {}).get('attributes', {}).get('type')
        event_id = event_data.get('data', {}).get('id')
        
        # Extract payment data
        payment_data = event_data.get('data', {}).get('attributes', {}).get('data', {})
        payment_attributes = payment_data.get('attributes', {})
        payment_intent_id = payment_attributes.get('payment_intent_id')
        payment_status = payment_attributes.get('status')
        
        logger.info(f"Webhook received: {event_type} (event_id={event_id}, pi={payment_intent_id})")
        
        if not payment_intent_id:
            logger.warning(f"Webhook event {event_id} has no payment_intent_id, skipping")
            return HttpResponse(status=200)
        
        # Handle different event types
        if event_type == 'payment.paid':
            _handle_payment_paid(payment_intent_id, payment_attributes)
        elif event_type == 'payment.failed':
            _handle_payment_failed(payment_intent_id, payment_attributes)
        else:
            logger.info(f"Unhandled webhook event type: {event_type}")
        
        # Always return 200 to acknowledge receipt
        return HttpResponse(status=200)
        
    except json.JSONDecodeError as e:
        logger.error(f"Webhook JSON parse error: {e}")
        return HttpResponse(status=400)
    except Exception as e:
        logger.error(f"Webhook processing error: {e}", exc_info=True)
        # Return 200 anyway to prevent PayMongo from retrying
        return HttpResponse(status=200)


def _handle_payment_paid(payment_intent_id: str, payment_attributes: dict):
    """
    Handle payment.paid webhook event.
    Updates Payment and Booking status to reflect successful payment.
    """
    logger.info(f"Processing payment.paid for PI: {payment_intent_id}")
    
    # Check if this is a booking payment or extension payment
    try:
        # Try booking payment first
        payment = Payment.objects.select_related('booking').get(
            payment_intent_id=payment_intent_id
        )
        
        # Idempotency check
        if payment.status == Payment.PaymentStatus.SUCCEEDED:
            logger.info(f"Payment {payment.id} already succeeded, skipping")
            return
        
        with transaction.atomic():
            # Update payment status
            payment.status = Payment.PaymentStatus.SUCCEEDED
            payment.receipt_number = uuid.uuid4()
            payment.save(update_fields=['status', 'receipt_number', 'updated_at'])
            
            # Update booking status
            booking = payment.booking
            if booking.status != Booking.Status.PAID:
                booking.status = Booking.Status.PAID
                booking.save(update_fields=['status', 'updated_at'])
                
                # Create notification for admins
                admin_users = User.objects.filter(is_staff=True)
                for admin in admin_users:
                    Notification.objects.create(
                        user=admin,
                        notification_type='booking_paid',
                        message=f"Payment confirmed for Booking #{booking.id} (via webhook)",
                        link=reverse('adminBookings')
                    )
                
                logger.info(f"Booking {booking.id} updated to PAID via webhook")
        
        return
        
    except Payment.DoesNotExist:
        pass  # Try extension payment
    
    # Try extension payment
    try:
        extension = BookingExtension.objects.get(payment_intent_id=payment_intent_id)
        
        # Idempotency check
        if extension.status == BookingExtension.Status.PAID:
            logger.info(f"Extension {extension.id} already paid, skipping")
            return
        
        # Finalize extension
        from .views import finalize_extension
        finalize_extension(extension.id, payment_intent_id)
        logger.info(f"Extension {extension.id} finalized via webhook")
        
    except BookingExtension.DoesNotExist:
        logger.warning(f"No Payment or Extension found for PI: {payment_intent_id}")


def _handle_payment_failed(payment_intent_id: str, payment_attributes: dict):
    """
    Handle payment.failed webhook event.
    Updates Payment status to failed.
    """
    logger.info(f"Processing payment.failed for PI: {payment_intent_id}")
    
    try:
        payment = Payment.objects.get(payment_intent_id=payment_intent_id)
        
        if payment.status != Payment.PaymentStatus.FAILED:
            payment.status = Payment.PaymentStatus.FAILED
            payment.save(update_fields=['status', 'updated_at'])
            logger.info(f"Payment {payment.id} marked as FAILED via webhook")
        
    except Payment.DoesNotExist:
        logger.warning(f"No Payment found for failed PI: {payment_intent_id}")
    
    # Also check for extensions
    try:
        extension = BookingExtension.objects.get(payment_intent_id=payment_intent_id)
        if extension.status != BookingExtension.Status.FAILED:
            extension.status = BookingExtension.Status.FAILED
            extension.save(update_fields=['status', 'updated_at'])
            logger.info(f"Extension {extension.id} marked as FAILED via webhook")
    except BookingExtension.DoesNotExist:
        pass


def get_occupied_dates(request, car_id):
    """
    API endpoint that returns occupied dates for the date picker.
    
    IMPLEMENTS SERIAL BOOKING LOGIC:
    - Finds the booking with the LATEST return date.
    - Blocks ALL dates before (Latest Return + Buffer).
    - Prevents backfilling gaps.
    """
    from django.conf import settings
    from datetime import timedelta, date
    
    try:
        car = Car.objects.get(pk=car_id)
    except Car.DoesNotExist:
        return JsonResponse({'success': False, 'error': 'Car not found'}, status=404)
    
    try:
        buffer_days = getattr(settings, 'ADVANCE_BOOKING_MAINTENANCE_BUFFER_DAYS', 2)
        today = date.today()
        
        # --- 1. Determine Total Inventory Supply ---
        # Count only valid instances (exclude those in indefinite maintenance)
        # We include AVAILABLE, IN_USE, and BOOKED as valid inventory sources
        total_inventory = car.instances.exclude(
            status=CarInstance.Status.MAINTENANCE
        ).count()
        
        if total_inventory == 0:
            # If no cars exist or all are broken, everything is blocked
            # We'll just return a flag or block a large range
            # For now, let's treat it as no availability
            return JsonResponse({
                'success': True,
                'blocked_ranges': [],
                'blocked_dates': [], # Front-end might interpret empty as all open? No. 
                # If total_inventory is 0, we should probably signal "Sold Out" via blocked dates or earliest.
                # Let's handle this by blocking the next 365 days effectively.
                'earliest_available': None, 
                'is_in_use': False,
                'buffer_days': buffer_days,
                'total_blocked_days': 365,
                'error': 'No operational vehicles available'
            })

        # --- 2. Query ALL active bookings ---
        active_bookings = Booking.objects.filter(
            car=car,
            status__in=[
                Booking.Status.PENDING,
                Booking.Status.APPROVED,
                Booking.Status.PAID,
                Booking.Status.PENDING_CONFIRMATION
            ],
            return_date__gte=today
        ).order_by('pickup_date')
        
        # --- 3. Calculate Daily Usage (Inventory Consumption) ---
        daily_usage = {} # { "2023-12-25": 1, "2023-12-26": 2 }
        blocked_ranges = [] # Keep for UI tooltips (visualizing specific consumptions)
        
        for booking in active_bookings:
            # Determine effective block range for this single booking
            # (Rental Period + Turnaround Buffer)
            start_date = booking.pickup_date
            # Check if this booking is already active (started in past)
            if start_date < today:
                start_date = today # Only care about future impact
            
            # --- GAPLESS EXTENSION: Personalize buffer per user ---
            # If this booking belongs to the current user (and they're authenticated),
            # don't add the buffer - they can rebook immediately after their own return
            is_own_booking = (
                request.user.is_authenticated and 
                booking.user_id == request.user.id
            )
            
            if is_own_booking:
                # User's own booking - no buffer needed (gapless rebooking allowed)
                end_date_with_buffer = booking.return_date
            else:
                # Other user's booking - apply full buffer
                end_date_with_buffer = booking.return_date + timedelta(days=buffer_days)
            
            # Record the usage range
            blocked_ranges.append({
                'from': booking.pickup_date.strftime('%Y-%m-%d'),
                'to': end_date_with_buffer.strftime('%Y-%m-%d'),
                'booking_id': booking.id,
                'status': booking.status,
                'type': 'booking_with_buffer' if not is_own_booking else 'own_booking'
            })
            
            # Increment daily counters
            current = start_date
            while current <= end_date_with_buffer:
                date_str = current.strftime('%Y-%m-%d')
                daily_usage[date_str] = daily_usage.get(date_str, 0) + 1
                current += timedelta(days=1)
                
        # --- 4. Determine Blocked Dates (Demand >= Supply) ---
        blocked_dates_list = []
        
        for date_str, usage_count in daily_usage.items():
            if usage_count >= total_inventory:
                blocked_dates_list.append(date_str)
                
        # --- NEW: Global Pickup Date Conflict (Fleet-Wide) ---
        # Block dates where ANY car in the fleet has a pickup scheduled
        # This matches the validation rule: "One vehicle pickup per day"
        global_pickup_dates = Booking.objects.filter(
            status__in=[
                Booking.Status.PENDING,
                Booking.Status.APPROVED, 
                Booking.Status.PAID,
                Booking.Status.PENDING_CONFIRMATION
            ],
            pickup_date__gte=today
        ).exclude(
            # Exclude pickups that are already completed (car is IN_USE)
            car_instance__status='in_use'
        ).values_list('pickup_date', flat=True)
        
        for p_date in global_pickup_dates:
            p_date_str = p_date.strftime('%Y-%m-%d')
            if p_date_str not in blocked_dates_list:
                blocked_dates_list.append(p_date_str)
        
        blocked_dates_list.sort() # Ensure chronological order
        
        # --- 5. Determine Earliest Available Date ---
        # Find the first date starting from tomorrow that is NOT in blocked_dates_list
        # We iterate for a reasonable lookahead (e.g., 90 days)
        earliest_available = None
        check_date = today + timedelta(days=1) # Start checking from TOMORROW
        lookahead_limit = 90 # Look 3 months ahead max
        
        for _ in range(lookahead_limit):
             # Logic is: if check_date is NOT blocked, it's available.
             # Wait, DatePicker disables "today" often by default? 
             # Let's assume user wants to book from tomorrow usually, or today if allowed.
             # Assuming we scan from today.
             check_str = check_date.strftime('%Y-%m-%d')
             
             if check_str not in blocked_dates_list:
                 # Also need to check if we have active running rental for CURRENT USER?
                 # Handled by frontend usually, but here we just return pure inventory availability
                 earliest_available = check_str
                 break
             
             check_date += timedelta(days=1)
            
        # Check in-use status for UI banner (Legacy check, maybe less relevant now but keeping)
        in_use_booking = Booking.objects.filter(
            car=car,
            status=Booking.Status.PAID,
            car_instance__status='in_use'
        ).first()
        is_in_use = in_use_booking is not None
        
        return JsonResponse({
            'success': True,
            'blocked_ranges': blocked_ranges, # Frontend uses this for tooltips
            'blocked_dates': blocked_dates_list, # Frontend disables these specific days
            'is_in_use': is_in_use,
            'earliest_available': earliest_available,
            'buffer_days': buffer_days,
            'total_blocked_days': len(blocked_dates_list),
            'total_inventory': total_inventory # Helpful debug info
        })
        
    except Exception as e:
        logger.error(f"Error fetching occupied dates for car {car_id}: {e}", exc_info=True)
        return JsonResponse({
            'success': False,
            'error': 'Failed to fetch occupied dates',
            'blocked_dates': []
        }, status=500)


@login_required
def get_extension_limit(request, booking_id):
    """
    API endpoint: Returns the maximum date a user can extend their booking.
    
    Logic:
    1. Find the earliest "blocking" constraint on the car instance:
       - Advance Bookings (PENDING_CONFIRMATION, PENDING, APPROVED)
       - Future standard bookings on the same instance
    2. Subtract the maintenance buffer (ADVANCE_BOOKING_TURNAROUND_HOURS).
    3. Return `max_date` = blocking_pickup - buffer - 1 day.
    
    Response:
        {
            "can_extend": true/false,
            "max_date": "YYYY-MM-DD" or null,
            "reason": "string",
            "next_booking_start": "YYYY-MM-DD" or null,
            "buffer_days": int
        }
    """
    try:
        booking = get_object_or_404(
            Booking.objects.select_related('car', 'car_instance'),
            pk=booking_id,
            user=request.user
        )
        
        # Basic eligibility check
        if booking.status != Booking.Status.PAID:
            return JsonResponse({
                'can_extend': False,
                'max_date': None,
                'reason': 'Booking must be in PAID status to extend.',
                'next_booking_start': None,
                'buffer_days': 0
            })
        
        if not booking.car_instance:
            return JsonResponse({
                'can_extend': False,
                'max_date': None,
                'reason': 'No vehicle assigned to this booking.',
                'next_booking_start': None,
                'buffer_days': 0
            })
        
        # Get buffer settings
        turnaround_hours = getattr(settings, 'ADVANCE_BOOKING_TURNAROUND_HOURS', 24)
        buffer_days = turnaround_hours // 24
        
        # Find the earliest blocking booking on this specific car instance
        # This includes:
        # 1. Advance Bookings that have "shadow locked" this instance
        # 2. Future standard bookings assigned to this instance
        blocking_bookings = Booking.objects.filter(
            # Shadow locks on this specific instance
            blocks_car_instance=booking.car_instance,
            pickup_date__gt=booking.return_date,
            status__in=[
                Booking.Status.PENDING_CONFIRMATION,
                Booking.Status.PENDING,
                Booking.Status.APPROVED
            ]
        ).exclude(pk=booking.pk).order_by('pickup_date')
        
        # Also check for regular future bookings on this instance
        regular_future_bookings = Booking.objects.filter(
            car_instance=booking.car_instance,
            pickup_date__gt=booking.return_date,
            status__in=[
                Booking.Status.PENDING,
                Booking.Status.APPROVED,
                Booking.Status.PAID
            ]
        ).exclude(pk=booking.pk).order_by('pickup_date')
        
        # Find the earliest constraint
        earliest_blocking = None
        blocking_type = None
        
        if blocking_bookings.exists():
            earliest_blocking = blocking_bookings.first().pickup_date
            blocking_type = 'advance_booking'
        
        if regular_future_bookings.exists():
            regular_first = regular_future_bookings.first().pickup_date
            if earliest_blocking is None or regular_first < earliest_blocking:
                earliest_blocking = regular_first
                blocking_type = 'future_booking'
        
        # Calculate max_date
        if earliest_blocking:
            # max_date = pickup_date - buffer - 1 (last day user can have the car)
            max_date = earliest_blocking - timedelta(days=buffer_days + 1)
            
            # Check if max_date is before or on current return date (blocked immediately)
            if max_date <= booking.return_date:
                return JsonResponse({
                    'can_extend': False,
                    'max_date': None,
                    'reason': 'This vehicle is reserved for another customer immediately after your return.',
                    'next_booking_start': earliest_blocking.strftime('%Y-%m-%d'),
                    'buffer_days': buffer_days,
                    'blocked': True
                })
            
            return JsonResponse({
                'can_extend': True,
                'max_date': max_date.strftime('%Y-%m-%d'),
                'reason': f'Limited availability. Vehicle reserved starting {earliest_blocking.strftime("%b %d")}.',
                'next_booking_start': earliest_blocking.strftime('%Y-%m-%d'),
                'buffer_days': buffer_days,
                'limited': True
            })
        
        # No blocking bookings found - user can extend freely (up to reasonable limit)
        # Default to 30 days from current return date
        default_max_days = getattr(settings, 'MAX_EXTENSION_DAYS', 30)
        max_date = booking.return_date + timedelta(days=default_max_days)
        
        return JsonResponse({
            'can_extend': True,
            'max_date': max_date.strftime('%Y-%m-%d'),
            'reason': None,
            'next_booking_start': None,
            'buffer_days': buffer_days,
            'unlimited': True
        })
        
    except Exception as e:
        logger.error(f"Error in get_extension_limit for booking {booking_id}: {e}", exc_info=True)
        return JsonResponse({
            'can_extend': False,
            'max_date': None,
            'reason': 'An error occurred while checking extension availability.',
            'next_booking_start': None,
            'buffer_days': 0
        }, status=500)
