"""
POS (Point of Sale) Views for Walk-In Bookings

Handles the cashier interface for processing walk-in customers
who don't have accounts on the platform.
"""
import json
import logging
from datetime import datetime
from decimal import Decimal

from django.shortcuts import render, get_object_or_404
from django.http import HttpResponse, JsonResponse
from django.db import transaction
from django.contrib.auth.decorators import login_required, user_passes_test
from django.views.decorators.http import require_POST, require_GET
from django.utils import timezone

from bookings.models import Booking, Payment, PickupLocation
from bookings.helpers import assign_car_instance_to_booking, generate_receipt_for_booking
from rentals.models import Car, Driver
from admin_panel.utils import in_staff_group
from config.utils.messages import add_message

logger = logging.getLogger(__name__)


@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
def adminPOS(request):
    """
    Render the main POS (Point of Sale) interface for staff.
    Provides real driver list for the "With Driver" selection.
    """
    # Get all active drivers for the dropdown
    drivers = Driver.objects.filter(status=Driver.Status.AVAILABLE)
    
    context = {
        'page_title': 'Cashier Station',
        'active_tab': 'pos',
        'drivers': drivers,
    }
    return render(request, 'admin_panel/adminPOS.html', context)


@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
@require_GET
def pos_available_cars(request):
    """
    HTMX partial: Return grid of available cars for the selected date range.
    Filters cars that have at least one available instance.
    """
    start_date_str = request.GET.get('start_date')
    end_date_str = request.GET.get('end_date')
    
    if not start_date_str or not end_date_str:
        return render(request, 'admin_panel/partials/_pos_car_grid.html', {'cars': []})
    
    try:
        start_date = datetime.strptime(start_date_str, '%Y-%m-%d').date()
        end_date = datetime.strptime(end_date_str, '%Y-%m-%d').date()
    except ValueError:
        return render(request, 'admin_panel/partials/_pos_car_grid.html', {'cars': []})
    
    # Get cars with available instances for the date range
    # A car is available if it has at least one instance not booked during this period
    available_cars = []
    
    for car in Car.objects.all().prefetch_related('instances'):
        # Check if any instance is available
        for instance in car.instances.all():
            if instance.status == 'available':
                # Check for conflicting bookings
                conflicting = Booking.objects.filter(
                    car_instance=instance,
                    status__in=[Booking.Status.APPROVED, Booking.Status.PAID],
                    pickup_date__lte=end_date,
                    return_date__gte=start_date
                ).exists()
                
                if not conflicting:
                    available_cars.append({
                        'id': car.id,
                        'name': car.name,
                        'category_display': car.get_category_display() if hasattr(car, 'get_category_display') else car.category,
                        'image_url': car.image.url if car.image else '/static/images/placeholder-car.jpg',
                        'daily_rate': car.price,
                    })
                    break  # Found one available instance, car is available
    
    return render(request, 'admin_panel/partials/_pos_car_grid.html', {'cars': available_cars})


@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
@require_GET
def pos_calculate_price(request):
    """
    HTMX partial: Calculate price based on selected car and dates.
    Returns updated pricing breakdown HTML.
    """
    car_id = request.GET.get('car_id')
    start_date_str = request.GET.get('start_date')
    end_date_str = request.GET.get('end_date')
    with_driver = request.GET.get('with_driver') == 'true'
    
    if not all([car_id, start_date_str, end_date_str]):
        return HttpResponse('<span class="text-gray-400">Select car and dates...</span>')
    
    try:
        car = Car.objects.get(pk=car_id)
        start_date = datetime.strptime(start_date_str, '%Y-%m-%d').date()
        end_date = datetime.strptime(end_date_str, '%Y-%m-%d').date()
    except (Car.DoesNotExist, ValueError):
        return HttpResponse('<span class="text-red-400">Invalid selection</span>')
    
    # Calculate number of days
    num_days = (end_date - start_date).days
    if num_days <= 0:
        num_days = 1  # Minimum 1 day
    
    # Calculate pricing
    daily_rate = car.price
    subtotal = daily_rate * num_days
    
    # Driver fee calculation (simplified - no weekend rates for now)
    driver_fee = Decimal('0.00')
    if with_driver and car.driver_available:
        driver_rate = car.driver_price_per_day or Decimal('1500.00')
        driver_fee = driver_rate * num_days
    
    # No convenience fee for counter payment
    convenience_fee = Decimal('0.00')
    
    grand_total = subtotal + driver_fee + convenience_fee
    
    context = {
        'pricing_ready': True,
        'car': car,
        'num_days': num_days,
        'daily_rate': daily_rate,
        'subtotal': subtotal,
        'driver_fee': driver_fee,
        'convenience_fee': convenience_fee,
        'grand_total': grand_total,
        'with_driver': with_driver,
    }
    
    return render(request, 'admin_panel/partials/_pos_pricing_breakdown.html', context)


@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
@require_POST
@transaction.atomic
def pos_create_booking(request):
    """
    Create a walk-in booking from POS interface.
    Handles: validation, booking creation, car assignment, receipt generation.
    Supports both JSON and Form Data.
    """
    import json
    
    try:
        data = {}
        if request.content_type == 'application/json':
            try:
                data = json.loads(request.body)
            except json.JSONDecodeError:
                return JsonResponse({'success': False, 'errors': ['Invalid JSON data']}, status=400)
        else:
            data = request.POST

        # Extract form data
        guest_name = data.get('guest_name', '').strip()
        guest_contact = data.get('guest_contact', '').strip()
        guest_license = data.get('guest_license', '').strip()
        guest_facebook = data.get('guest_facebook', '').strip()
        
        car_id = data.get('car_id')
        start_date_str = data.get('start_date')
        pickup_time_str = data.get('pickup_time', '08:00')
        end_date_str = data.get('end_date')
        
        # Handle boolean/string differences for 'with_driver'
        with_driver_raw = data.get('with_driver')
        with_driver = False
        if isinstance(with_driver_raw, bool):
            with_driver = with_driver_raw
        elif with_driver_raw == 'on' or with_driver_raw == 'true':
            with_driver = True
            
        driver_id = data.get('driver_id')
        
        # Validate required fields
        errors = []
        if not guest_name:
            errors.append("Guest name is required")
        if not guest_contact:
            errors.append("Contact number is required")
        # License is now optional
        if not car_id:
            errors.append("Please select a car")
        if not start_date_str or not end_date_str:
            errors.append("Please select pickup and return dates")
        
        if errors:
            return JsonResponse({'success': False, 'errors': errors}, status=400)
        
        # Parse dates
        try:
            pickup_date = datetime.strptime(start_date_str, '%Y-%m-%d').date()
            return_date = datetime.strptime(end_date_str, '%Y-%m-%d').date()
            pickup_time = datetime.strptime(pickup_time_str, '%H:%M').time()
        except ValueError:
            return JsonResponse({'success': False, 'errors': ['Invalid date/time format']}, status=400)
        
        # Get car
        try:
            car = Car.objects.get(pk=car_id)
        except Car.DoesNotExist:
            return JsonResponse({'success': False, 'errors': ['Selected car not found']}, status=400)
        
        # Validate date range
        if return_date < pickup_date:
             return JsonResponse({'success': False, 'errors': ['Return date must be on or after pickup date']}, status=400)

        # Calculate days
        num_days = (return_date - pickup_date).days
        if num_days == 0:
            num_days = 1
        
        # Get default pickup location (rental office)
        pickup_location = PickupLocation.get_rental_office()
        
        # Get driver if selected
        driver = None
        if with_driver and driver_id:
            try:
                driver = Driver.objects.get(pk=driver_id)
            except Driver.DoesNotExist:
                pass
        
        # Create the booking
        booking = Booking(
            user=None,  # Walk-in: no user account
            car=car,
            pickup_date=pickup_date,
            return_date=return_date,
            pickup_time=pickup_time,
            pickup_location=pickup_location,
            payment_method=Booking.PaymentMethod.COUNTER_PAYMENT,
            with_driver=with_driver,
            driver=driver,
            daily_rate=car.price,
            number_of_days=num_days,
            status=Booking.Status.APPROVED,  # Skip pending, go straight to approved
            # Guest fields
            guest_name=guest_name,
            guest_contact=guest_contact,
            guest_license_number=guest_license,
            guest_facebook=guest_facebook if guest_facebook else None,
            processed_by=request.user,
        )
        
        # This will trigger the save() calculations for total_price, driver_fee, etc.
        booking.save()
        
        # Assign car instance
        success, message = assign_car_instance_to_booking(booking)
        if not success:
            raise ValueError(f"Failed to assign vehicle: {message}")
        
        # Mark driver as unavailable if assigned
        if driver:
            driver.status = Driver.Status.UNAVAILABLE
            driver.save(update_fields=['status'])
        
        # Generate receipt (creates Payment record)
        payment = generate_receipt_for_booking(booking)
        
        # Mark as PAID (counter payment is immediate)
        booking.status = Booking.Status.PAID
        booking.save(update_fields=['status', 'updated_at'])
        
        logger.info(f"POS booking created: #{booking.id} by {request.user.username}")
        
        add_message(request, f"Booking #{booking.id} created successfully. Receipt: {payment.receipt_number}", level='success')
        
        return JsonResponse({
            'success': True,
            'booking_id': booking.id,
            'receipt_number': str(payment.receipt_number),
            'message': f'Booking #{booking.id} created successfully!'
        })
        
    except ValueError as e:
        logger.error(f"POS booking validation error: {e}")
        return JsonResponse({'success': False, 'errors': [str(e)]}, status=400)
    except Exception as e:
        logger.error(f"POS booking creation failed: {e}", exc_info=True)
        return JsonResponse({'success': False, 'errors': ['An unexpected error occurred. Please try again.']}, status=500)


@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
@require_GET
def pos_get_drivers(request):
    """
    HTMX partial: Return available drivers for the selected date range.
    Used to refresh driver dropdown when dates change.
    """
    start_date_str = request.GET.get('start_date')
    end_date_str = request.GET.get('end_date')
    
    if not start_date_str or not end_date_str:
        drivers = Driver.objects.filter(status=Driver.Status.AVAILABLE)
    else:
        try:
            start_date = datetime.strptime(start_date_str, '%Y-%m-%d').date()
            end_date = datetime.strptime(end_date_str, '%Y-%m-%d').date()
            drivers = Driver.get_available_drivers(start_date, end_date)
        except ValueError:
            drivers = Driver.objects.filter(status=Driver.Status.AVAILABLE)
    
    return render(request, 'admin_panel/partials/_pos_driver_options.html', {'drivers': drivers})
