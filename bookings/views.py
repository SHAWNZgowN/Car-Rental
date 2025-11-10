import uuid
from django.core.paginator import Paginator, EmptyPage, PageNotAnInteger
from django.shortcuts import render, redirect
from django.contrib.auth.decorators import login_required
from decimal import Decimal
from datetime import datetime, timedelta
from .models import Booking, Payment, PickupLocation
from rentals.models import Car
from users.models import Profile
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.utils.dateparse import parse_date
from django.db import transaction
from django.views.decorators.csrf import csrf_exempt
from django.http import JsonResponse
import paymongo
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
    return render(request, 'bookings/bookings.html')

@login_required
def booking_list(request):
        """
        Displays the list of user bookings, handling filtering by tab (recent/history)
        and pagination. Responds with full page or partial content for HTMX requests.
        """
        # Determine the requested tab (default to 'recent')
        tab = request.GET.get('tab', 'recent')

        # Base queryset for the logged-in user
        base_queryset = Booking.objects.filter(user=request.user).select_related('car') # Optimize query

        # Filter based on the selected tab
        if tab == 'history':
            statuses = [Booking.Status.DECLINED, Booking.Status.COMPLETED]
            queryset = base_queryset.filter(status__in=statuses).order_by('-return_date', '-created_at')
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
        }

        return render(request, template_name, context)

@login_required
def checkout(request, booking_id):
    booking = get_object_or_404(Booking, id=booking_id)
    
    context = {
        'booking': booking,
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
    
    # Get all pickup locations
    pickup_locations = PickupLocation.objects.all().order_by('name')
    
    context = {
        'session_details': request.session.get('booking_details', {}),
        'car': car,
        'pickup_locations': pickup_locations
    }

    if request.method == "POST":
        pickup_date_str = request.POST.get("pickup_date")
        return_date_str = request.POST.get("return_date")
        pickup_time_str = request.POST.get("pickup_time")
        return_time_str = request.POST.get("return_time")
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
            if return_date_str and return_time_str:
                return_dt = datetime.strptime(f"{return_date_str} {return_time_str}", "%Y-%m-%d %H:%M")

            # --- Refined Validation Flow ---
            if not pickup_dt or not return_dt:
                 # Fail if either date/time couldn't be parsed or wasn't provided
                 messages.error(request, "Please select valid pickup and return dates and times.")
                 validation_passed = False
            # Only proceed with comparisons if both dates are valid datetime objects
            elif pickup_dt.date() < today: # Check if pickup date is in the past
                 messages.error(request, "Pickup date cannot be in the past.")
                 validation_passed = False
            elif return_dt <= pickup_dt: # Check if return is not after pickup
                messages.error(request, "Return date and time must be after the pickup date and time.")
                validation_passed = False
            # Removed the duplicate check here

        except ValueError:
            messages.error(request, "Invalid date or time format entered.")
            validation_passed = False
            # Ensure pickup_dt is None if parsing failed mid-way, although it should be already
            pickup_dt = None
            return_dt = None


        # --- Validate other fields (outside the try/except for parsing) ---
        if not pickup_location:
             messages.error(request, "Please enter a pickup location.")
             validation_passed = False
        if not payment_method:
             messages.error(request, "Please select a payment method.")
             validation_passed = False

        # --- Final Check and Action ---
        if not validation_passed:
            # Re-render the same partial with error messages and submitted data
            return render(request, "bookings/partials/booking_step_1.html", context)
        else:
            # --- If validation passes, save to session ---
            request.session["booking_details"] = {
                "pickup_date": pickup_date_str,
                "return_date": return_date_str,
                "pickup_time": format_time_12_hour(pickup_time_str),
                "return_time": format_time_12_hour(return_time_str),
                "pickup_time_24hr": pickup_time_str,
                "return_time_24hr": return_time_str,
                "pickup_location": pickup_location,
                "payment_method": payment_method,
                "with_driver": with_driver,
            }
            request.session.modified = True

            # Load step 2 partial via HTMX response
            return render(request, "bookings/partials/booking_step_2.html", {
                 'session_info': request.session.get('personal_info', {}),
                 'car': car
            })

    # --- GET Request Logic (Remains the same) ---
    if 'session_details' in context and context['session_details']:
        context['session_details']['pickup_time_24hr_for_input'] = format_time_24_hour(context['session_details'].get('pickup_time'))
        context['session_details']['return_time_24hr_for_input'] = format_time_24_hour(context['session_details'].get('return_time'))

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
        first_name = request.POST.get("first_name")
        last_name = request.POST.get("last_name")
        fb_username = request.POST.get("fb_username")
        phone = request.POST.get("phone")

        # --- Store raw POST data for re-rendering form on error ---
        context['submitted_data'] = request.POST

        # --- Server-side validation (basic example) ---
        validation_passed = True
        if not first_name or not last_name:
            messages.error(request, "First and Last name are required.")
            validation_passed = False
        if not phone:
            messages.error(request, "Phone number is required.")
            validation_passed = False
        # Add more validation? (phone format, etc.)

        if not validation_passed:
             # Re-render the same partial with error messages and submitted data
             return render(request, "bookings/partials/booking_step_2.html", context)

        # --- If validation passes, save to session ---
        request.session["personal_info"] = {
            "first_name": first_name,
            "last_name": last_name,
            "fb_username": fb_username,
            "phone": phone,
        }
        request.session.modified = True

        # Trigger the booking_summary logic via HTMX response
        # We call the booking_summary view logic directly here to get context
        # Or alternatively, redirect to a dedicated summary URL if not using HTMX fully
        # For HTMX swap, we render the summary partial
        booking_details = request.session.get("booking_details", {})
        personal_info = request.session.get("personal_info", {})

        # --- Recalculate summary details with accurate logic ---
        pickup_date_str = booking_details.get("pickup_date", "")
        return_date_str = booking_details.get("return_date", "")
        
        number_of_days = 0
        weekday_days = 0
        weekend_days = 0

        if pickup_date_str and return_date_str:
            try:
                pickup_date = datetime.strptime(pickup_date_str, "%Y-%m-%d").date()
                return_date = datetime.strptime(return_date_str, "%Y-%m-%d").date()
                
                if return_date >= pickup_date:
                    number_of_days = (return_date - pickup_date).days
                    for i in range(number_of_days):
                        current_date = pickup_date + timezone.timedelta(days=i)
                        if current_date.weekday() >= 5:  # Saturday or Sunday
                            weekend_days += 1
                        else:
                            weekday_days += 1
                else:
                    number_of_days = 0
            except ValueError:
                logger.error("Invalid date format in session during step 2 -> summary.")
                number_of_days = 0
        
        if number_of_days <= 0:
            number_of_days = 1
            temp_date = datetime.strptime(pickup_date_str, "%Y-%m-%d").date() if pickup_date_str else timezone.localdate()
            if temp_date.weekday() >= 5:
                weekend_days = 1
            else:
                weekday_days = 1

        # Use reliable car object from DB, not session dict
        price_per_day = car.price
        total_price = price_per_day * Decimal(number_of_days)

        # Calculate driver fee with weekend/weekday rates
        with_driver = booking_details.get("with_driver", False)
        driver_fee = Decimal('0.00')
        driver_weekday_rate = car.driver_price_per_day if car.driver_price_per_day else Decimal('1500.00')
        driver_weekend_rate = car.driver_weekend_rate if car.driver_weekend_rate else Decimal('2000.00')

        if with_driver:
            driver_fee = (Decimal(weekday_days) * driver_weekday_rate) + (Decimal(weekend_days) * driver_weekend_rate)

        # Calculate convenience fee and grand total
        base_for_fee = total_price + driver_fee
        convenience_fee = (base_for_fee * Decimal('0.026')).quantize(Decimal('0.01')) if booking_details.get("payment_method") == "online payment" else Decimal('0.00')
        grand_total = total_price + driver_fee + convenience_fee

        # Store detailed breakdown in session
        booking_details["number_of_days"] = number_of_days
        booking_details["convenience_fee"] = float(convenience_fee)
        booking_details["grand_total"] = float(grand_total)
        booking_details["driver_fee"] = float(driver_fee)
        booking_details["weekday_days"] = weekday_days
        booking_details["weekend_days"] = weekend_days
        booking_details["driver_weekday_rate"] = float(driver_weekday_rate)
        booking_details["driver_weekend_rate"] = float(driver_weekend_rate)
        
        request.session["booking_details"] = booking_details
        request.session.modified = True

        summary_context = {
            "car": car,
            "booking_details": booking_details,
            "personal_info": personal_info,
            "number_of_days": number_of_days,
            "total_price": total_price,
            "driver_fee": driver_fee,
            "convenience_fee": convenience_fee,
            "grand_total": grand_total,
            "with_driver": with_driver,
            "weekday_days": weekday_days,
            "weekend_days": weekend_days,
            "driver_weekday_rate": driver_weekday_rate,
            "driver_weekend_rate": driver_weekend_rate,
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
        messages.error(request, "Your session expired or booking details are missing. Please start again.")
        # Redirect to home or car list
        return redirect('home') # Make sure 'rentals:home' is correct

    if car.status == Car.Status.BOOKED:
        messages.error(request, "Sorry, this car was just booked by someone else.")
        # Redirect to home or car list
        return redirect('home')

    # --- Reliable Server-Side Data ---
    try:
        pickup_date = parse_date(booking_details.get('pickup_date', ''))
        return_date = parse_date(booking_details.get('return_date', ''))
        # Use the stored 12hr format and parse it
        pickup_time_str = booking_details.get('pickup_time', '')
        return_time_str = booking_details.get('return_time', '')
        pickup_time = datetime.strptime(pickup_time_str, '%I:%M %p').time() if pickup_time_str else None
        return_time = datetime.strptime(return_time_str, '%I:%M %p').time() if return_time_str else None

        pickup_location = booking_details.get('pickup_location', '')
        payment_method = booking_details.get('payment_method', '')

        # Convert location name to PickupLocation object
        try:
            pickup_location_obj = PickupLocation.objects.get(name=pickup_location)
        except PickupLocation.DoesNotExist:
            messages.error(request, "Invalid pickup location selected.")
            return redirect('home')

        # --- Validation (Robust Check) ---
        if not all([pickup_date, return_date, pickup_time, return_time, pickup_location, payment_method]):
             messages.error(request, "Incomplete booking details found in session. Please restart the booking.")
             return redirect('home')

        if pickup_date >= return_date: # Simple date check is usually sufficient
             messages.error(request, "Return date must be after pickup date.")
             # Ideally redirect back to step 1? Or just fail here.
             return redirect('home') # Or redirect('bookings:booking_step_1') if possible

        # Check for overlapping active bookings
        # Note: Use Q objects for OR conditions if needed
        # This checks if the requested period overlaps with any existing APPROVED booking for the USER
        existing_user_booking = Booking.objects.filter(
            user=request.user,
            status=Booking.Status.APPROVED,
            pickup_date__lt=return_date, # Starts before new one ends
            return_date__gt=pickup_date # Ends after new one starts
        ).exists()

        if existing_user_booking:
             messages.error(request, "You already have an active booking overlapping this period.")
             # Redirect to booking list might be better here
             return redirect('booking_list')

        # Check for overlapping bookings for the CAR (across all users)
        existing_car_booking = Booking.objects.filter(
             car=car,
             status=Booking.Status.APPROVED, # Only consider confirmed bookings
             pickup_date__lt=return_date,
             return_date__gt=pickup_date
        ).exists()

        if existing_car_booking:
             messages.error(request, "Sorry, this car is already booked for the selected period.")
             # Redirect to home or car list
             return redirect('home')

    except (ValueError, TypeError) as e:
         logger.error(f"Error parsing session data during submit: {e}")
         messages.error(request, "There was an error processing your booking details. Please restart.")
         return redirect('home')

    # --- Server-Side Calculation (Security Fix) ---
    daily_rate = car.price # Get from the reliable Car object
    number_of_days = max((return_date - pickup_date).days, 1) # Recalculate
    
    # Check driver availability if requested
    with_driver = booking_details.get('with_driver', False)
    if with_driver:
        if not car.driver_available:
            messages.error(request, "Sorry, driver service is not available for this car.")
            return redirect('home')
            
        # Check for overlapping bookings with driver
        overlapping_bookings = Booking.objects.filter(
            car=car,
            with_driver=True,
            pickup_date__lte=return_date,
            return_date__gte=pickup_date,
            status__in=[Booking.Status.PENDING, Booking.Status.APPROVED, Booking.Status.PAID]
        ).count()
        
        if overlapping_bookings >= car.max_driver_bookings:
            messages.error(request, "Sorry, no driver is available for the selected dates.")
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
                profile.fb_username = personal_info.get('fb_username')
                profile.phone = personal_info.get('phone')
                if 'valid_id_front' in request.FILES:
                    profile.valid_id_front = request.FILES['valid_id_front']
                if 'valid_id_back' in request.FILES:
                    profile.valid_id_back = request.FILES['valid_id_back']
                
                if not with_driver:
                    if 'drivers_license_front' in request.FILES:
                        profile.drivers_license_front = request.FILES['drivers_license_front']
                    if 'drivers_license_back' in request.FILES:
                        profile.drivers_license_back = request.FILES['drivers_license_back']

                profile.save()

                # Create Booking (using server-side calculations where needed)
                booking = Booking.objects.create(
                    user=user_to_update, # Use the potentially updated user object
                    car=car,
                    pickup_date=pickup_date,
                    return_date=return_date,
                    pickup_time=pickup_time,
                    return_time=return_time,
                    pickup_location=pickup_location_obj,
                    payment_method=payment_method,
                    with_driver=with_driver,
                    daily_rate=daily_rate,
                    number_of_days=number_of_days,
                    status=Booking.Status.PENDING
                )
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

                # Update Car status
                car.status = Car.Status.BOOKED
                car.save(update_fields=['status']) # Update only status

                # Clear session data after successful booking
                request.session.pop('booking_details', None)
                request.session.pop('personal_info', None)
                request.session.pop('selected_car', None)

                messages.success(request, "Booking submitted successfully! Awaiting confirmation or payment.")

                # Redirect based on payment method
                if booking.payment_method == Booking.PaymentMethod.ONLINE_PAYMENT:
                    # Redirect to checkout page to initiate payment
                    return redirect('booking_list')
                else:
                    # Redirect to booking list or a confirmation page for pay-on-pickup
                    return redirect('booking_list')

        except Exception as e:
            logger.error(f"Error during booking submission transaction: {e}", exc_info=True)
            messages.error(request, f"An unexpected error occurred while saving your booking: {str(e)}. Please try again.")
            # Don't redirect to car_list, maybe back to summary or home?
            # Consider rendering the summary page again with an error message.
            # For now, redirect home
            return redirect('home')

    # Should not happen if form uses POST, but as a fallback
    messages.error(request, "Invalid request method for submitting booking.")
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
        if booking.status not in [Booking.Status.PENDING, Booking.Status.APPROVED]:
            messages.error(request, f"Booking #{booking.id} cannot be cancelled because its status is '{booking.get_status_display()}'.")
            return redirect('booking_list') # Use your booking list URL name

        # --- Perform cancellation within a database transaction ---
        with transaction.atomic():
            # 1. Update Booking status
            booking.status = Booking.Status.CANCELED
            booking.save(update_fields=['status']) # Save only the status field

            # --- Create Notification for Admins ---
            admins = User.objects.filter(is_staff=True)
            for admin in admins:
                Notification.objects.create(
                    user=admin,
                    message=f"Booking #{booking.id} was cancelled by {booking.user.username}.",
                    link=f"/admin_panel/adminBookings/?tab=bookings&status=canceled&highlight={booking.id}"
                )
            # --- End Notification ---

            # 2. Update associated Car status back to Available
            # Make sure the car isn't already available (though it shouldn't be if booked)
            if booking.car.status == Car.Status.BOOKED:
                 booking.car.status = Car.Status.AVAILABLE
                 booking.car.save(update_fields=['status'])
            else:
                 # Optional: Log a warning if the car wasn't in 'Booked' state as expected
                 logger.warning(f"Car {booking.car.id} associated with cancelled Booking {booking.id} was not in 'Booked' status (was '{booking.car.status}'). Setting to Available anyway.")
                 booking.car.status = Car.Status.AVAILABLE
                 booking.car.save(update_fields=['status'])
        messages.success(request, f"Booking has been successfully cancelled.")

    except Booking.DoesNotExist:
        # This case is handled by get_object_or_404, but good practice
        messages.error(request, "Booking not found.")
    except Exception as e:
        # Catch unexpected errors during the process
        logger.error(f"Error cancelling booking {booking_id}: {e}", exc_info=True)
        messages.error(request, "An unexpected error occurred while trying to cancel the booking. Please try again.")

    return redirect('booking_list') # Redirect back to the list

paymongo.api_key = settings.PAYMONGO_SECRET_KEY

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

        intent_payload = {
            'amount': amount,
            'currency': 'PHP',
            'description': f"Rental Booking #{booking.id} - {booking.car.name}",
            'payment_method_allowed': ['gcash'],
            'statement_descriptor': 'YourRentalCoName',
            # --- Adjust Metadata ---
            # Ensure all values are strings
            'metadata': {
                'booking_id': str(booking.id),
                'user_id': str(request.user.id),
                'car_id': str(booking.car.id),
            }
        }
        logger.debug(f"Intent Payload with string metadata: {intent_payload}")

        intent_object = paymongo.PaymentIntent.create(intent_payload)

        intent_object = paymongo.PaymentIntent.create(intent_payload) # Pass the flat dictionary

        # --- Access attributes directly ---
        payment_intent_id = intent_object.id
        client_key = intent_object.client_key
        # Use getattr for optional attributes like next_action
        next_action = getattr(intent_object, 'next_action', None)
        status = getattr(intent_object, 'status', 'unknown') # Get status if available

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
    except paymongo.StandardException as e:
         # Log PayMongo specific errors
         logger.error(f"PayMongo API Error creating intent for booking {booking_id}: Code={e.errors[0].code}, Detail={e.errors[0].detail}", exc_info=True)
         return JsonResponse({"error": f"Payment Gateway Error: {e.errors[0].detail}"}, status=400)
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

        # --- CORRECTED PAYMONGO CALL ---
        # Define the return URL (make sure it's correct)
        # Consider making this dynamic or pulling from settings if needed
        return_url = request.build_absolute_uri(reverse('payment_confirmation'))
        # Example: return_url = "http://127.0.0.1:8000/bookings/payment/confirmation/"

        attach_payload = {
            'payment_method': payment_method_id,
            'return_url': return_url
        }
        logger.info(f"Attempting to attach PM {payment_method_id} to PI {payment_intent_id} with payload: {attach_payload}")

        attached_intent = paymongo.PaymentIntent.attach(
            payment_intent_id,
            attach_payload # Pass the dictionary payload
        )
        # --- END CORRECTION ---

        # Access attributes directly
        next_action = getattr(attached_intent, 'next_action', None)
        status = getattr(attached_intent, 'status', 'unknown')

        logger.info(f"Attach successful for PI {payment_intent_id}. Status: {status}")
        if next_action:
             logger.debug(f"Attach Next Action details: {next_action}")

        # Update the Payment record in the database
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
             # Decide if this should be a 500 error or just a warning

        # Return the status and next_action for the frontend JS
        return JsonResponse({
            "status": status,
            "next_action": next_action # Send the next_action object/dict
        })

    except json.JSONDecodeError:
        logger.error("Invalid JSON received in attach_payment_method request body", exc_info=True)
        return JsonResponse({"error": "Invalid request data format."}, status=400)
    except paymongo.StandardException as e:
         # Log PayMongo specific errors
         error_detail = e.errors[0].detail if e.errors else "Unknown PayMongo error"
         logger.error(f"PayMongo API Error attaching PM to PI {payment_intent_id}: Detail={error_detail}", exc_info=True)
         return JsonResponse({"error": f"Payment Gateway Error: {error_detail}"}, status=400) # Return specific detail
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
        messages.error(request, "Payment information missing. Cannot confirm status.")
        return render(request, "bookings/payment_failed.html", {
            "message": "Missing payment intent ID."
        })

    payment = None # Initialize payment variable
    booking = None # Initialize booking variable

    try:
        # 🔍 Retrieve the payment intent from PayMongo
        logger.info(f"Retrieving Payment Intent {payment_intent_id} from PayMongo.")
        intent = paymongo.PaymentIntent.retrieve(payment_intent_id)
        status = intent.status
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

                 # Mark the booking as approved (only if not already approved)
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

                 messages.success(request, "Payment successful! Your booking is confirmed.")
                 context = {
                    "payment": payment,
                    "booking": booking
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
                 messages.error(request, "Payment succeeded but could not link to booking.")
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
            # messages.info(request, f"Payment is still processing (status: {status}). Please wait or check back.")

            # Render the specific template instead of redirecting
            # Ensure the template path is correct relative to your template directories
            return render(request, 'bookings/partials/payment_failed.html', context)


        else: # Failed, cancelled, etc.
             logger.warning(f"Payment PI {payment_intent_id} failed or was cancelled. Status: {status}")
             # Optionally update Booking status
             # if booking and booking.status == Booking.Status.PENDING:
             #      booking.status = Booking.Status.CANCELED
             #      booking.save(update_fields=['status'])
             messages.error(request, f"Payment was not successful (status: {status}).")
             return render(request, "bookings/partials/payment_failed.html", {
                 "message": f"Payment not successful. Status: {status}",
                 "payment": payment,
                 "booking": booking
             })

    # --- Keep existing except blocks, but ensure context is passed ---
    except Payment.DoesNotExist:
         logger.error(f"Local Payment record not found for PI {payment_intent_id} upon confirmation.")
         messages.error(request, "Could not find payment record to confirm status.")
         return render(request, "bookings/partials/payment_failed.html", {
            "message": "Payment record not found."
         })
    except paymongo.ResourceNotFoundException:
        logger.error(f"Payment Intent {payment_intent_id} not found on PayMongo.")
        messages.error(request, "Invalid payment session.")
        return render(request, "bookings/partials/payment_failed.html", {
            "message": "Invalid payment session details."
        })
    except paymongo.StandardException as e:
        error_detail = e.errors[0].detail if e.errors else "Unknown PayMongo error"
        logger.error(f"PayMongo Error retrieving PI {payment_intent_id}: Detail={error_detail}", exc_info=True)
        messages.error(request, f"Error verifying payment: {error_detail}")
        return render(request, "bookings/partials/payment_failed.html", {
            "message": f"Error from Payment Gateway: {error_detail}",
            "payment": payment # Pass payment if available
        })
    except Exception as e:
        logger.error(f"Unexpected Error in payment_success for PI {payment_intent_id}: {e}", exc_info=True)
        messages.error(request, "An unexpected error occurred while verifying your payment.")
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
def view_booking_receipt(request, booking_id):
    """
    Displays the receipt details for a specific booking.
    Ensures the booking belongs to the user and has been paid (has a receipt number).
    """
    try:
        booking = get_object_or_404(
            Booking.objects.select_related('payment', 'car'),
            id=booking_id,
            user=request.user
        )

        if not hasattr(booking, 'payment') or not booking.payment.receipt_number:
            logger.warning(f"Attempt to view receipt for booking {booking_id} without payment/receipt by user {request.user.id}")
            messages.error(request, "Receipt details are not available for this booking.")
            return redirect('booking_list')

        payment = booking.payment

        context = {
            'booking': booking,
            'payment': payment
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
        messages.error(request, "Booking not found.")
        return redirect('booking_list')
    except Exception as e:
        logger.error(f"Error viewing receipt for booking {booking_id}: {e}", exc_info=True)
        messages.error(request, "An unexpected error occurred while trying to view the receipt.")
        return redirect('booking_list')
