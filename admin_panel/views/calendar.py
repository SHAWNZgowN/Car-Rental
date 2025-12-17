"""
Admin Panel Calendar Views

Handles operations calendar panel and events API.
"""
from datetime import date, timedelta

from django.shortcuts import render
from django.http import JsonResponse
from django.db.models import Q

from bookings.models import Booking
from rentals.models import CarInstance


def calendar_panel(request):
    """
    Renders the Operations Calendar panel partial template.
    The actual event data is fetched via AJAX from calendar_events.
    """
    return render(request, "admin_panel/partials/_calendar_panel.html")


def calendar_events(request):
    """
    API endpoint that returns calendar events for pickups or returns.
    
    Query Parameters:
    - mode: 'pickups' or 'returns'
    - start: Start date (YYYY-MM-DD)
    - end: End date (YYYY-MM-DD)
    
    Returns JSON with events array for FullCalendar.
    """
    mode = request.GET.get('mode', 'pickups')
    start_date_str = request.GET.get('start', '')
    end_date_str = request.GET.get('end', '')
    
    events = []
    today = date.today()
    
    try:
        if start_date_str:
            start_date = date.fromisoformat(start_date_str)
        else:
            start_date = today - timedelta(days=30)
        
        if end_date_str:
            end_date = date.fromisoformat(end_date_str)
        else:
            end_date = today + timedelta(days=60)
    except ValueError:
        start_date = today - timedelta(days=30)
        end_date = today + timedelta(days=60)
    
    if mode == 'pickups':
        # Pickups: PAID bookings with assigned instance, awaiting pickup
        bookings = Booking.objects.select_related(
            'user', 'car', 'car_instance'
        ).filter(
            status=Booking.Status.PAID,
            car_instance__isnull=False,
            car_instance__status=CarInstance.Status.BOOKED,
            pickup_date__gte=start_date,
            pickup_date__lte=end_date
        )
        
        for booking in bookings:
            customer_name = f"{booking.user.first_name} {booking.user.last_name}".strip()
            if not customer_name:
                customer_name = booking.user.username
            
            time_str = booking.pickup_time.strftime('%I:%M %p') if booking.pickup_time else ''
            
            events.append({
                'id': f'pickup-{booking.id}',
                'title': booking.car.name,
                'start': booking.pickup_date.isoformat(),
                'allDay': True,
                'backgroundColor': '#10b981',
                'borderColor': '#10b981',
                'textColor': '#ffffff',
                'extendedProps': {
                    'bookingId': booking.id,
                    'carName': booking.car.name,
                    'customerName': customer_name,
                    'time': time_str,
                    'plateNumber': booking.car_instance.plate_number if booking.car_instance else '',
                    'isOverdue': False,
                    'tooltip': f"Pickup: {booking.car.name}\nCustomer: {customer_name}\nTime: {time_str}"
                }
            })
    
    elif mode == 'returns':
        # Returns: Bookings that are "In Use" (PAID with IN_USE instance)
        bookings = Booking.objects.select_related(
            'user', 'car', 'car_instance'
        ).filter(
            status=Booking.Status.PAID,
            car_instance__isnull=False,
            car_instance__status=CarInstance.Status.IN_USE
        ).filter(
            Q(return_date__gte=start_date, return_date__lte=end_date) |
            Q(return_date__lt=today)
        )
        
        for booking in bookings:
            customer_name = f"{booking.user.first_name} {booking.user.last_name}".strip()
            if not customer_name:
                customer_name = booking.user.username
            
            is_overdue = booking.return_date < today
            event_date = today if is_overdue else booking.return_date
            
            events.append({
                'id': f'return-{booking.id}',
                'title': booking.car.name,
                'start': event_date.isoformat(),
                'allDay': True,
                'backgroundColor': '#f97316' if is_overdue else '#ef4444',
                'borderColor': '#f97316' if is_overdue else '#ef4444',
                'textColor': '#ffffff',
                'extendedProps': {
                    'bookingId': booking.id,
                    'carName': booking.car.name,
                    'customerName': customer_name,
                    'time': '',
                    'plateNumber': booking.car_instance.plate_number if booking.car_instance else '',
                    'isOverdue': is_overdue,
                    'originalReturnDate': booking.return_date.isoformat() if is_overdue else None,
                    'tooltip': f"{'OVERDUE ' if is_overdue else ''}Return: {booking.car.name}\nCustomer: {customer_name}" + 
                              (f"\nOriginal Due: {booking.return_date.strftime('%b %d, %Y')}" if is_overdue else '')
                }
            })
    
    return JsonResponse({'events': events})
