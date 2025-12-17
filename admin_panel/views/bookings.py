"""
Admin Panel Booking Management Views

Handles booking list, modals, and filtering.
"""
from datetime import date, timedelta

from django.shortcuts import render, get_object_or_404
from django.core.paginator import Paginator
from django.db.models import Q, Count
from django.conf import settings
from django.contrib.auth.decorators import login_required, user_passes_test
from django.contrib.auth.models import User

from bookings.models import Booking, BookingExtension
from bookings.helpers import check_and_cancel_expired_bookings
from rentals.models import CarInstance
from users.models import Profile
from admin_panel.utils import in_staff_group


@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
def adminBookings(request):
    """
    Renders the main booking management shell with tabs.
    The content for each tab is now loaded dynamically via HTMX.
    """
    return render(request, 'admin_panel/adminBookings.html')


@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
def booking_list_partial(request, tab):
    """
    HTMX view to fetch filtered and paginated booking list by tab.
    Optimized with select_related for car_instance.
    """
    # Check and cancel any expired approved bookings
    if tab == 'bookings':
        check_and_cancel_expired_bookings()
    
    context = {'current_tab': tab}
    context['BOOKING_EXPIRY_SECONDS'] = getattr(settings, 'BOOKING_EXPIRY_SECONDS', 60)
    
    # Base queryset with extension count annotation
    queryset = Booking.objects.select_related(
        'user', 'car', 'car_instance', 'user__profile'
    ).annotate(
        extension_count=Count(
            'extensions',
            filter=Q(extensions__status=BookingExtension.Status.PAID)
        )
    )
    today = date.today()

    if tab == 'bookings':
        context['available_filters'] = {
            'status': [
                (Booking.Status.PENDING, 'Pending'),
                (Booking.Status.APPROVED, 'Approved'),
                (Booking.Status.DECLINED, 'Declined'),
                (Booking.Status.CANCELED, 'Canceled'),
            ],
            'date_range': [
                ('today', 'Created Today'),
                ('week', 'Created This Week'),
                ('month', 'Created This Month'),
            ],
            'profile_status': [
                (Profile.Status.VERIFIED, 'Verified'),
                (Profile.Status.UNVERIFIED, 'Unverified'),
            ],
            'service_type': [
                ('with_driver', 'With Driver'),
                ('self_drive', 'Self-Drive'),
            ],
        }
        
        is_filtering = request.GET.get('filter_form_submitted')
        default_status = Booking.Status.PENDING if not is_filtering else None
        default_date_range = 'month' if not is_filtering else None

        selected_status = request.GET.get('status', default_status)
        selected_date_range = request.GET.get('date_range', default_date_range)
        selected_profile_status = request.GET.get('profile_status')
        selected_service_type = request.GET.get('service_type')
        search_query = request.GET.get('search', '')

        if selected_status:
            queryset = queryset.filter(status=selected_status)
        
        if selected_date_range:
            if selected_date_range == 'today':
                queryset = queryset.filter(created_at__date=today)
            elif selected_date_range == 'week':
                start_of_week = today - timedelta(days=today.weekday())
                queryset = queryset.filter(created_at__date__gte=start_of_week)
            elif selected_date_range == 'month':
                queryset = queryset.filter(created_at__year=today.year, created_at__month=today.month)
        
        if selected_profile_status:
            queryset = queryset.filter(user__profile__status=selected_profile_status)
        
        if selected_service_type:
            if selected_service_type == 'with_driver':
                queryset = queryset.filter(with_driver=True)
            elif selected_service_type == 'self_drive':
                queryset = queryset.filter(with_driver=False)
        
        if search_query:
            queryset = queryset.filter(
                Q(user__username__icontains=search_query) |
                Q(user__first_name__icontains=search_query) |
                Q(user__last_name__icontains=search_query) |
                Q(car__name__icontains=search_query) |
                Q(id__icontains=search_query)
            )

        context['selected_filters'] = {
            'status': selected_status,
            'date_range': selected_date_range,
            'profile_status': selected_profile_status,
            'service_type': selected_service_type,
            'search': search_query,
        }

    elif tab == 'pickups':
        queryset = queryset.filter(
            status=Booking.Status.PAID,
            car_instance__isnull=False,
            car_instance__status=CarInstance.Status.BOOKED
        )
        
        context['available_filters'] = {
            'date_range': [
                ('today', 'Today'),
                ('week', 'This Week'),
                ('month', 'This Month'),
            ],
            'profile_status': [
                (Profile.Status.VERIFIED, 'Verified'),
                (Profile.Status.UNVERIFIED, 'Unverified'),
            ],
            'service_type': [
                ('with_driver', 'With Driver'),
                ('self_drive', 'Self-Drive'),
            ],
        }
        
        from_calendar = request.GET.get('from_calendar') == 'true'
        
        selected_date_range = request.GET.get('date_range') if not from_calendar else None
        selected_profile_status = request.GET.get('profile_status')
        selected_service_type = request.GET.get('service_type')
        search_query = request.GET.get('search', '')
        
        if selected_date_range:
            if selected_date_range == 'today':
                queryset = queryset.filter(pickup_date=today)
            elif selected_date_range == 'week':
                start_of_week = today - timedelta(days=today.weekday())
                end_of_week = start_of_week + timedelta(days=6)
                queryset = queryset.filter(pickup_date__gte=start_of_week, pickup_date__lte=end_of_week)
            elif selected_date_range == 'month':
                queryset = queryset.filter(pickup_date__year=today.year, pickup_date__month=today.month)
        
        if selected_profile_status:
            queryset = queryset.filter(user__profile__status=selected_profile_status)
        
        if selected_service_type:
            queryset = queryset.filter(with_driver=(selected_service_type == 'with_driver'))
        
        if search_query:
            queryset = queryset.filter(
                Q(user__username__icontains=search_query) |
                Q(user__first_name__icontains=search_query) |
                Q(user__last_name__icontains=search_query) |
                Q(car__name__icontains=search_query) |
                Q(id__icontains=search_query)
            )
        
        context['selected_filters'] = {
            'date_range': selected_date_range,
            'profile_status': selected_profile_status,
            'service_type': selected_service_type,
            'search': search_query,
        }

    elif tab == 'returns':
        queryset = queryset.filter(
            status=Booking.Status.PAID,
            car_instance__isnull=False,
            car_instance__status=CarInstance.Status.IN_USE
        )
        
        context['available_filters'] = {
            'date_range': [
                ('today', 'Today'),
                ('week', 'This Week'),
                ('month', 'This Month'),
            ],
            'profile_status': [
                (Profile.Status.VERIFIED, 'Verified'),
                (Profile.Status.UNVERIFIED, 'Unverified'),
            ],
            'service_type': [
                ('with_driver', 'With Driver'),
                ('self_drive', 'Self-Drive'),
            ],
        }
        
        from_calendar = request.GET.get('from_calendar') == 'true'
        
        selected_date_range = request.GET.get('date_range') if not from_calendar else None
        selected_profile_status = request.GET.get('profile_status')
        selected_service_type = request.GET.get('service_type')
        search_query = request.GET.get('search', '')
        
        if selected_date_range:
            if selected_date_range == 'today':
                queryset = queryset.filter(return_date=today)
            elif selected_date_range == 'week':
                start_of_week = today - timedelta(days=today.weekday())
                end_of_week = start_of_week + timedelta(days=6)
                queryset = queryset.filter(return_date__gte=start_of_week, return_date__lte=end_of_week)
            elif selected_date_range == 'month':
                queryset = queryset.filter(return_date__year=today.year, return_date__month=today.month)
        
        if selected_profile_status:
            queryset = queryset.filter(user__profile__status=selected_profile_status)
        
        if selected_service_type:
            queryset = queryset.filter(with_driver=(selected_service_type == 'with_driver'))
        
        if search_query:
            queryset = queryset.filter(
                Q(user__username__icontains=search_query) |
                Q(user__first_name__icontains=search_query) |
                Q(user__last_name__icontains=search_query) |
                Q(car__name__icontains=search_query) |
                Q(id__icontains=search_query)
            )
        
        context['selected_filters'] = {
            'date_range': selected_date_range,
            'profile_status': selected_profile_status,
            'service_type': selected_service_type,
            'search': search_query,
        }

    elif tab == 'completed':
        queryset = queryset.filter(status=Booking.Status.COMPLETED)
        
        context['available_filters'] = {
            'date_range': [
                ('today', 'Today'),
                ('week', 'This Week'),
                ('month', 'This Month'),
            ],
            'profile_status': [
                (Profile.Status.VERIFIED, 'Verified'),
                (Profile.Status.UNVERIFIED, 'Unverified'),
            ],
            'service_type': [
                ('with_driver', 'With Driver'),
                ('self_drive', 'Self-Drive'),
            ],
        }
        
        selected_date_range = request.GET.get('date_range')
        selected_profile_status = request.GET.get('profile_status')
        selected_service_type = request.GET.get('service_type')
        search_query = request.GET.get('search', '')
        
        if selected_date_range:
            if selected_date_range == 'today':
                queryset = queryset.filter(created_at__date=today)
            elif selected_date_range == 'week':
                start_of_week = today - timedelta(days=today.weekday())
                queryset = queryset.filter(created_at__date__gte=start_of_week)
            elif selected_date_range == 'month':
                queryset = queryset.filter(created_at__year=today.year, created_at__month=today.month)
        
        if selected_profile_status:
            queryset = queryset.filter(user__profile__status=selected_profile_status)
        
        if selected_service_type:
            queryset = queryset.filter(with_driver=(selected_service_type == 'with_driver'))
        
        if search_query:
            queryset = queryset.filter(
                Q(user__username__icontains=search_query) |
                Q(user__first_name__icontains=search_query) |
                Q(user__last_name__icontains=search_query) |
                Q(car__name__icontains=search_query) |
                Q(id__icontains=search_query)
            )
        
        context['selected_filters'] = {
            'date_range': selected_date_range,
            'profile_status': selected_profile_status,
            'service_type': selected_service_type,
            'search': search_query,
        }

    elif tab == 'penalty':
        queryset = queryset.filter(status=Booking.Status.PENALTY).prefetch_related('penalties')
        
        context['available_filters'] = {
            'date_range': [
                ('today', 'Today'),
                ('week', 'This Week'),
                ('month', 'This Month'),
            ],
            'profile_status': [
                (Profile.Status.VERIFIED, 'Verified'),
                (Profile.Status.UNVERIFIED, 'Unverified'),
            ],
            'service_type': [
                ('with_driver', 'With Driver'),
                ('self_drive', 'Self-Drive'),
            ],
        }
        
        selected_date_range = request.GET.get('date_range')
        selected_profile_status = request.GET.get('profile_status')
        selected_service_type = request.GET.get('service_type')
        search_query = request.GET.get('search', '')
        
        if selected_date_range:
            if selected_date_range == 'today':
                queryset = queryset.filter(updated_at__date=today)
            elif selected_date_range == 'week':
                start_of_week = today - timedelta(days=today.weekday())
                queryset = queryset.filter(updated_at__date__gte=start_of_week)
            elif selected_date_range == 'month':
                queryset = queryset.filter(updated_at__year=today.year, updated_at__month=today.month)
        
        if selected_profile_status:
            queryset = queryset.filter(user__profile__status=selected_profile_status)
        
        if selected_service_type:
            queryset = queryset.filter(with_driver=(selected_service_type == 'with_driver'))
        
        if search_query:
            queryset = queryset.filter(
                Q(user__username__icontains=search_query) |
                Q(user__first_name__icontains=search_query) |
                Q(user__last_name__icontains=search_query) |
                Q(car__name__icontains=search_query) |
                Q(id__icontains=search_query)
            )
        
        context['selected_filters'] = {
            'date_range': selected_date_range,
            'profile_status': selected_profile_status,
            'service_type': selected_service_type,
            'search': search_query,
        }

    elif tab == 'advance':
        queryset = queryset.filter(
            status=Booking.Status.PENDING_CONFIRMATION
        ).select_related('blocks_car_instance', 'conflicting_with_active_booking')
        
        context['available_filters'] = {
            'date_range': [
                ('week', 'Pickup This Week'),
                ('month', 'Pickup This Month'),
            ],
            'profile_status': [
                (Profile.Status.VERIFIED, 'Verified'),
                (Profile.Status.UNVERIFIED, 'Unverified'),
            ],
            'service_type': [
                ('with_driver', 'With Driver'),
                ('self_drive', 'Self-Drive'),
            ],
        }
        
        selected_date_range = request.GET.get('date_range')
        selected_profile_status = request.GET.get('profile_status')
        selected_service_type = request.GET.get('service_type')
        search_query = request.GET.get('search', '')
        
        if selected_date_range:
            if selected_date_range == 'week':
                start_of_week = today - timedelta(days=today.weekday())
                end_of_week = start_of_week + timedelta(days=6)
                queryset = queryset.filter(pickup_date__gte=start_of_week, pickup_date__lte=end_of_week)
            elif selected_date_range == 'month':
                queryset = queryset.filter(pickup_date__year=today.year, pickup_date__month=today.month)
        
        if selected_profile_status:
            queryset = queryset.filter(user__profile__status=selected_profile_status)
        
        if selected_service_type:
            queryset = queryset.filter(with_driver=(selected_service_type == 'with_driver'))
        
        if search_query:
            queryset = queryset.filter(
                Q(user__username__icontains=search_query) |
                Q(user__first_name__icontains=search_query) |
                Q(user__last_name__icontains=search_query) |
                Q(car__name__icontains=search_query) |
                Q(id__icontains=search_query)
            )
        
        context['selected_filters'] = {
            'date_range': selected_date_range,
            'profile_status': selected_profile_status,
            'service_type': selected_service_type,
            'search': search_query,
        }

    elif tab == 'accounts':
        users = User.objects.filter(profile__isnull=False).select_related('profile').order_by('username')
        return render(request, 'admin_panel/partials/_booking_accounts_tab.html', {'users': users})

    # Determine ordering based on tab
    if tab == 'pickups':
        order_by = ['-pickup_date', '-pickup_time']
    elif tab == 'returns':
        order_by = ['-return_date']
    elif tab == 'penalty':
        order_by = ['-updated_at']
    elif tab == 'advance':
        order_by = ['pickup_date', 'created_at']
    else:
        order_by = ['-created_at']
    
    paginator = Paginator(queryset.order_by(*order_by), 10)
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)
    
    context['bookings'] = page_obj

    # HTMX optimization for infinite scroll
    if page_number and int(page_number) > 1:
        return render(request, 'admin_panel/partials/_booking_card_list.html', context)

    return render(request, 'admin_panel/partials/_booking_management_panel.html', context)


@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
def booking_detail_modal(request, pk):
    """Display booking details in modal with all related data optimized."""
    booking = get_object_or_404(
        Booking.objects.select_related(
            'user', 
            'car',
            'car_instance',
            'user__profile',
            'pickup_location',
            'payment'
        ), 
        pk=pk
    )
    context = {'booking': booking}
    return render(request, 'admin_panel/partials/_booking_detail_modal.html', context)
