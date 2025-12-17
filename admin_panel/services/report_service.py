"""
Report Service Module

Centralized business logic for report filtering and data retrieval.
Eliminates code duplication across reports_panel, export_bookings_xlsx, and print_report_view.
"""
from datetime import datetime, timedelta
from django.db.models import Q, Sum
from django.utils import timezone
from bookings.models import Booking


def parse_report_filters(request):
    """
    Parse filter parameters from request.
    
    Returns:
        dict: Dictionary containing all parsed filter values
    """
    filters = {
        'status_filter': request.GET.get('status', 'all'),
        'date_range': request.GET.get('date_range', 'all'),
        'start_date_str': request.GET.get('start_date', '').strip(),
        'end_date_str': request.GET.get('end_date', '').strip(),
        'service_type': request.GET.get('service_type', 'all'),
        'car_category': request.GET.get('car_category', 'all'),
        'has_penalty': request.GET.get('has_penalty', 'all'),
        'search_query': request.GET.get('search', '').strip(),
    }
    
    # Parse custom date range
    filters['start_date'] = None
    filters['end_date'] = None
    
    try:
        if filters['start_date_str']:
            filters['start_date'] = datetime.strptime(filters['start_date_str'], '%Y-%m-%d').date()
    except ValueError:
        pass
    
    try:
        if filters['end_date_str']:
            filters['end_date'] = datetime.strptime(filters['end_date_str'], '%Y-%m-%d').date()
    except ValueError:
        pass
    
    return filters


def get_filtered_bookings_queryset(filters):
    """
    Build and return a filtered booking queryset based on provided filters.
    
    Args:
        filters: Dictionary from parse_report_filters()
        
    Returns:
        QuerySet: Filtered booking queryset with annotations
    """
    # Start with base queryset - optimize with select_related and prefetch_related
    bookings = Booking.objects.select_related(
        'user', 'user__profile', 'car', 'payment'
    ).prefetch_related('penalties').annotate(
        penalty_total=Sum('penalties__amount')
    ).order_by('-created_at')
    
    # Apply status filter
    status_filter = filters.get('status_filter', 'all')
    if status_filter == 'all':
        bookings = bookings.filter(status__in=[
            Booking.Status.PAID,
            Booking.Status.COMPLETED,
            Booking.Status.PENALTY,
        ])
    else:
        if status_filter == 'completed':
            bookings = bookings.filter(status=Booking.Status.COMPLETED)
        elif status_filter == 'paid':
            bookings = bookings.filter(status=Booking.Status.PAID)
        elif status_filter == 'penalty':
            bookings = bookings.filter(status=Booking.Status.PENALTY)
    
    # Apply date range filter
    now = timezone.now()
    start_date = filters.get('start_date')
    end_date = filters.get('end_date')
    date_range = filters.get('date_range', 'all')
    
    if start_date or end_date:
        # Custom date range filter
        if start_date and end_date:
            bookings = bookings.filter(created_at__date__gte=start_date, created_at__date__lte=end_date)
        elif start_date:
            bookings = bookings.filter(created_at__date__gte=start_date)
        elif end_date:
            bookings = bookings.filter(created_at__date__lte=end_date)
    elif date_range == 'today':
        bookings = bookings.filter(created_at__date=now.date())
    elif date_range == 'week':
        week_start = now - timedelta(days=now.weekday())
        bookings = bookings.filter(created_at__gte=week_start)
    elif date_range == 'month':
        bookings = bookings.filter(created_at__year=now.year, created_at__month=now.month)
    elif date_range == 'year':
        bookings = bookings.filter(created_at__year=now.year)
    
    # Apply service type filter
    service_type = filters.get('service_type', 'all')
    if service_type == 'self_drive':
        bookings = bookings.filter(with_driver=False)
    elif service_type == 'with_driver':
        bookings = bookings.filter(with_driver=True)
    
    # Apply car category filter
    car_category = filters.get('car_category', 'all')
    if car_category != 'all':
        bookings = bookings.filter(car__category=car_category)
    
    # Apply penalty filter
    has_penalty = filters.get('has_penalty', 'all')
    if has_penalty == 'yes':
        bookings = bookings.filter(penalties__isnull=False).distinct()
    elif has_penalty == 'no':
        bookings = bookings.filter(penalties__isnull=True)
    
    # Apply search filter
    search_query = filters.get('search_query', '')
    if search_query:
        bookings = bookings.filter(
            Q(id__icontains=search_query) |
            Q(user__first_name__icontains=search_query) |
            Q(user__last_name__icontains=search_query) |
            Q(user__username__icontains=search_query) |
            Q(car__name__icontains=search_query)
        )
    
    return bookings


def build_filter_context(filters):
    """
    Build a context dict for templates containing current filter values.
    
    Args:
        filters: Dictionary from parse_report_filters()
        
    Returns:
        dict: Filter context for templates
    """
    return {
        'status': filters.get('status_filter', 'all'),
        'date_range': filters.get('date_range', 'all'),
        'start_date': filters.get('start_date_str', ''),
        'end_date': filters.get('end_date_str', ''),
        'service_type': filters.get('service_type', 'all'),
        'car_category': filters.get('car_category', 'all'),
        'has_penalty': filters.get('has_penalty', 'all'),
        'search': filters.get('search_query', ''),
    }


def build_filter_description(filters):
    """
    Build a human-readable description of active filters.
    
    Args:
        filters: Dictionary from parse_report_filters()
        
    Returns:
        str: Human-readable filter description
    """
    filter_parts = []
    
    status_filter = filters.get('status_filter', 'all')
    if status_filter != 'all':
        filter_parts.append(status_filter.title())
    
    date_range = filters.get('date_range', 'all')
    start_date = filters.get('start_date')
    end_date = filters.get('end_date')
    start_date_str = filters.get('start_date_str', '')
    end_date_str = filters.get('end_date_str', '')
    
    if date_range == 'today':
        filter_parts.append('Today')
    elif date_range == 'week':
        filter_parts.append('This Week')
    elif date_range == 'month':
        filter_parts.append('This Month')
    elif date_range == 'year':
        filter_parts.append('This Year')
    elif start_date or end_date:
        if start_date and end_date:
            filter_parts.append(f'{start_date_str} to {end_date_str}')
        elif start_date:
            filter_parts.append(f'From {start_date_str}')
        else:
            filter_parts.append(f'Until {end_date_str}')
    
    return ', '.join(filter_parts) if filter_parts else 'All Time'
