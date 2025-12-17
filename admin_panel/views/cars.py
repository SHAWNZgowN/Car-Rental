"""
Admin Panel Car Management Views

Handles car listing, filtering, and instance management.
"""
import json
import logging

from django.shortcuts import render, get_object_or_404
from django.http import HttpResponse
from django.core.paginator import Paginator
from django.db.models import Q
from django.db import transaction
from django.contrib.auth.decorators import login_required, user_passes_test
from django.views.decorators.http import require_POST
from django.urls import reverse

from rentals.models import Car, CarInstance
from admin_panel.utils import in_staff_group
from config.utils.messages import add_message

logger = logging.getLogger(__name__)


@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
def adminCars(request):
    """
    Renders the main page structure for managing cars.
    Passes filter choices to the template.
    """
    context = {
        'brands': Car.Brand.choices,
        'categories': Car.Category.choices,
        'fuel_types': Car.FuelType.choices,
        'transmissions': Car.Transmission.choices,
    }
    return render(request, 'admin_panel/adminCars.html', context)


@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
def car_list_partial(request, status=None):
    """
    HTMX view to fetch, filter, search, and render a paginated list of cars
    that have at least one CarInstance with the specified status.
    
    Status can be: 'available', 'booked', 'in_use', 'maintenance'
    """
    status = request.GET.get('status', status or 'available')

    status_mapping = {
        'available': CarInstance.Status.AVAILABLE,
        'booked': CarInstance.Status.BOOKED,
        'in_use': CarInstance.Status.IN_USE,
        'maintenance': CarInstance.Status.MAINTENANCE,
    }
    
    if status not in status_mapping:
        return HttpResponse("Invalid status.", status=400)
    
    instance_status = status_mapping[status]

    car_list = Car.objects.filter(
        instances__status=instance_status
    ).distinct().order_by('brand', 'name')

    # Get search and filter parameters
    search_query = request.GET.get('search', '')
    brand = request.GET.get('brand', '')
    category = request.GET.get('category', '')
    fuel_type = request.GET.get('fuel_type', '')
    transmission = request.GET.get('transmission', '')

    # Apply search filter
    if search_query:
        car_list = car_list.filter(
            Q(name__icontains=search_query) |
            Q(brand__icontains=search_query)
        )

    # Apply dropdown filters
    if brand:
        car_list = car_list.filter(brand=brand)
    if category:
        car_list = car_list.filter(category=category)
    if fuel_type:
        car_list = car_list.filter(fuel_type=fuel_type)
    if transmission:
        car_list = car_list.filter(transmission=transmission)

    # Pagination
    paginator = Paginator(car_list, 9)
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)

    context = {
        'page_obj': page_obj,
        'status': status,
        'search_query': search_query,
        'selected_brand': brand,
        'selected_category': category,
        'selected_fuel_type': fuel_type,
        'selected_transmission': transmission,
    }
    return render(request, "admin_panel/partials/_car_list.html", context)


@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
def car_instances_list(request, car_id):
    """Display all instances for a specific car type with management options."""
    car = get_object_or_404(Car, pk=car_id)
    instances = car.instances.all().order_by('plate_number')
    available_count = instances.filter(status=CarInstance.Status.AVAILABLE).count()
    
    context = {
        'car': car,
        'instances': instances,
        'available_count': available_count,
    }
    return render(request, 'admin_panel/partials/_car_instances_list.html', context)


@require_POST
@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
@transaction.atomic
def change_car_status(request, pk):
    """
    HTMX view to toggle a CarInstance's status between 'Available' and 'Maintenance'.
    Note: This operates on CarInstance PK, not Car PK.
    """
    car_instance = get_object_or_404(CarInstance, pk=pk)

    if car_instance.status == CarInstance.Status.AVAILABLE:
        car_instance.status = CarInstance.Status.MAINTENANCE
    elif car_instance.status == CarInstance.Status.MAINTENANCE:
        car_instance.status = CarInstance.Status.AVAILABLE
    else:
        return HttpResponse(
            status=400, 
            content=f"Cannot change status for car {car_instance.plate_number}: Currently {car_instance.get_status_display()}."
        )

    car_instance.save(update_fields=['status'])
    return HttpResponse(status=200)


@require_POST
@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
@transaction.atomic
def change_instance_status(request, car_id):
    """
    HTMX view to change a specific CarInstance's status.
    Used from the car management interface with dropdown selection.
    """
    from bookings.models import Booking
    from admin_panel.models import Notification
    
    car = get_object_or_404(Car, pk=car_id)
    instance_id = request.POST.get('instance_id')
    new_status = request.POST.get('new_status')
    
    if not instance_id or not new_status:
        add_message(request, "Missing required parameters.", level='error')
        return render(request, 'admin_panel/partials/_htmx_messages.html')
    
    car_instance = get_object_or_404(CarInstance, pk=instance_id, car=car)
    
    status_mapping = {
        'available': CarInstance.Status.AVAILABLE,
        'maintenance': CarInstance.Status.MAINTENANCE,
    }
    
    if new_status not in status_mapping:
        add_message(request, "Invalid status change requested.", level='error')
        return render(request, 'admin_panel/partials/_htmx_messages.html')
    
    # Prevent changing status if currently booked or in use
    if car_instance.status in [CarInstance.Status.BOOKED, CarInstance.Status.IN_USE]:
        add_message(
            request, 
            f"Cannot change status for {car_instance.plate_number}: Currently {car_instance.get_status_display()}.", 
            level='error'
        )
        return render(request, 'admin_panel/partials/_htmx_messages.html')
    
    old_status = car_instance.get_status_display()
    
    # Smart Handoff for Advance Bookings
    if new_status == 'available':
        waiting_booking = Booking.objects.filter(
            blocks_car_instance=car_instance,
            status=Booking.Status.PENDING
        ).order_by('pickup_date').first()
        
        if waiting_booking:
            waiting_booking.car_instance = car_instance
            waiting_booking.save(update_fields=['car_instance', 'updated_at'])
            
            car_instance.status = CarInstance.Status.BOOKED
            car_instance.save(update_fields=['status', 'updated_at'])
            
            add_message(
                request, 
                f"Maintenance complete! {car_instance.plate_number} has been auto-assigned to "
                f"Booking #{waiting_booking.id} ({waiting_booking.user.username}) for pickup on "
                f"{waiting_booking.pickup_date.strftime('%b %d, %Y')}.", 
                level='success'
            )
            
            # Notify the waiting customer
            try:
                booking_list_url = reverse('booking_list')
                Notification.objects.create(
                    user=waiting_booking.user,
                    audience=Notification.Audience.CUSTOMER,
                    notification_type=Notification.NotificationType.BOOKING_UPDATE,
                    title="Your Car is Ready!",
                    message=f"Great news! The {waiting_booking.car.name} ({car_instance.plate_number}) "
                            f"is now ready for your booking on {waiting_booking.pickup_date.strftime('%b %d, %Y')}.",
                    link=f"{booking_list_url}?highlight={waiting_booking.id}",
                    related_booking_id=waiting_booking.id,
                    icon='fa-check-circle',
                    color='green',
                    priority=1,
                )
            except Exception as e:
                logger.warning(f"Could not send 'Car Ready' notification for booking #{waiting_booking.id}: {e}")
            
            logger.info(
                f"Auto-assigned {car_instance.plate_number} to advance booking #{waiting_booking.id} "
                f"for user {waiting_booking.user.username}"
            )
            
            response = HttpResponse("")
            response['HX-Trigger'] = json.dumps({'instanceStatusChanged': None})
            return response
    
    # Standard Status Change
    car_instance.status = status_mapping[new_status]
    car_instance.save(update_fields=['status', 'updated_at'])
    
    add_message(
        request, 
        f"Successfully changed {car_instance.plate_number} from {old_status} to {car_instance.get_status_display()}.", 
        level='success'
    )
    
    response = HttpResponse("")
    response['HX-Trigger'] = json.dumps({'instanceStatusChanged': None})
    return response
