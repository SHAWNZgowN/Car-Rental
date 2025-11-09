from django.shortcuts import render
from io import BytesIO
from django.http import HttpResponse, JsonResponse
from openpyxl import Workbook
from openpyxl.utils import get_column_letter
from django.contrib import messages
from django.db.models import Sum, Count
from datetime import date, timedelta
from decimal import Decimal
from bookings.models import Booking, Penalty   
from django.contrib.auth import authenticate, login
from django.contrib.auth.decorators import login_required, user_passes_test
from django.contrib.auth.models import User
from django.shortcuts import render, redirect
from django.db.models.functions import ExtractMonth, ExtractYear
from django.shortcuts import get_object_or_404
from django.core.paginator import Paginator
from django.views.decorators.http import require_POST
from rentals.models import Car 
from django.db.models import Q 
from django.db import transaction 
from django.utils import timezone
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.contrib.auth.decorators import login_required, user_passes_test
from django.views.decorators.http import require_POST
from admin_panel.models import Notification

# Create your views here.
def adminLogin(request):
    return render(request, 'admin_panel/adminLogin.html')

def in_staff_group(user):
    return user.is_authenticated and user.groups.filter(name='Staff').exists()

def staff_login(request):
    if request.method == 'POST':
        email = request.POST.get('email', '').strip()
        password = request.POST.get('password', '')

        if not email or not password:
            messages.error(request, "Please enter both email and password.")
            return render(request, 'admin_panel/adminLogin.html')

        # Find user by email (case-insensitive)
        qs = User.objects.filter(email__iexact=email)
        if not qs.exists():
            messages.error(request, "Invalid email or password.")
            return render(request, 'admin_panel/adminLogin.html')

        # If multiple users share the same email, block and ask to fix
        if qs.count() > 1:
            messages.error(request, "Multiple accounts use this email. Contact admin.")
            return render(request, 'admin_panel/adminLogin.html')

        user = qs.first()
        user_auth = authenticate(request, username=user.username, password=password)
        if user_auth is None:
            messages.error(request, "Invalid email or password.")
            return render(request, 'admin_panel/adminLogin.html')

        if not in_staff_group(user_auth):
            messages.error(request, "You do not have Staff access.")
            return render(request, 'admin_panel/adminLogin.html')

        # All good
        login(request, user_auth)
        return redirect('adminReport')

    # GET
    return render(request, 'admin_panel/adminLogin.html')

@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
def adminReport(request):
    # Stats
    current_year = date.today().year
    current_month = date.today().month

    total_sales_year = Booking.objects.filter(
        created_at__year=current_year,
        status__in=['paid', 'completed']
    ).aggregate(total=Sum('grand_total'))['total'] or 0

    total_sales_month = Booking.objects.filter(
        created_at__year=current_year,
        created_at__month=current_month,
        status__in=['paid', 'completed']
    ).aggregate(total=Sum('grand_total'))['total'] or 0

    total_bookings = Booking.objects.filter(status="Pending").count()

    # Report table bookings
    bookings = Booking.objects.select_related("user", "car").order_by("-created_at")

    context = {
        "total_sales_year": total_sales_year,
        "total_sales_month": total_sales_month,
        "total_bookings": total_bookings,
        "bookings": bookings,
    }
    return render(request, "admin_panel/adminReport.html", context)

def _payment_status_safe(b):
    # Booking has related_name='payment' on Payment OneToOneField
    p = getattr(b, "payment", None)
    return getattr(p, "status", "")

@login_required  # (Optional) add your StaffRole guard here if needed
def export_bookings_xlsx(request):
    qs = (
        Booking.objects
        .select_related("user", "car")
        .order_by("-created_at")
    )

    wb = Workbook()
    ws = wb.active
    ws.title = "Bookings"

    headers = [
        "Booking ID", "Customer", "Car",
        "Pickup", "Return", "Days",
        "Payment Method", "Daily Rate",
        "Total Price", "Convenience Fee", "Grand Total",
        "Booking Status", "Payment Status", "Created At"
    ]
    ws.append(headers)

    for b in qs:
        ws.append([
            b.id,
            b.user.username,
            b.car.name,
            f"{b.pickup_date} {b.pickup_time}",
            f"{b.return_date} {b.return_time}",
            b.number_of_days,
            b.payment_method,
            float(b.daily_rate),
            float(b.total_price),
            float(b.convenience_fee),
            float(b.grand_total),
            b.status,
            _payment_status_safe(b),
            b.created_at.strftime("%Y-%m-%d %H:%M"),
        ])

    # Format currency columns (8..11 = Daily Rate..Grand Total)
    for row in ws.iter_rows(min_row=2, min_col=8, max_col=11):
        for cell in row:
            cell.number_format = '#,##0.00'  # or '[$-en-PH]₱ #,##0.00'

    # Auto column widths
    for column_cells in ws.columns:
        length = max(len(str(c.value)) if c.value is not None else 0 for c in column_cells)
        ws.column_dimensions[get_column_letter(column_cells[0].column)].width = min(length + 2, 40)

    # Stream to response
    bio = BytesIO()
    wb.save(bio)
    bio.seek(0)
    filename = f"admin_reports_{date.today().isoformat()}.xlsx"
    resp = HttpResponse(
        bio.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    resp["Content-Disposition"] = f'attachment; filename="{filename}"'
    return resp

def revenue_data(request):
    # --- Monthly ---
    monthly_qs = (
        Booking.objects
        .filter(status__in=["paid", "completed"])
        .annotate(month=ExtractMonth("created_at"))
        .values("month")
        .annotate(total=Sum("grand_total"))
        .order_by("month")
    )
    monthly_data = [0] * 12
    for m in monthly_qs:
        monthly_data[m["month"] - 1] = float(m["total"])

    # --- Yearly ---
    yearly_qs = (
        Booking.objects
        .filter(status__in=["paid", "completed"])
        .annotate(year=ExtractYear("created_at"))
        .values("year")
        .annotate(total=Sum("grand_total"))
        .order_by("year")
    )
    yearly_data = [{"year": y["year"], "total": float(y["total"])} for y in yearly_qs]

    return JsonResponse({
        "monthly": monthly_data,
        "yearly": yearly_data,
    })

def revenue_panel(request):
    return render(request, "admin_panel/partials/_revenue_panel.html")

def reports_panel(request):
    bookings = Booking.objects.all()
    return render(request, "admin_panel/partials/_reports_panel.html", {"bookings": bookings})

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
def car_list_partial(request, status):
    """
    HTMX view to fetch, filter, search, and render a paginated list of cars.
    """
    valid_statuses = [s[0] for s in Car.Status.choices]
    if status not in valid_statuses:
        return HttpResponse("Invalid status.", status=400)

    # Start with the base query for the given status
    car_list = Car.objects.filter(status=status).order_by('brand', 'name')

    # Get search and filter parameters from the request
    search_query = request.GET.get('search', '')
    brand = request.GET.get('brand', '')
    category = request.GET.get('category', '')
    fuel_type = request.GET.get('fuel_type', '')
    transmission = request.GET.get('transmission', '')

    # Apply search filter
    if search_query:
        car_list = car_list.filter(
            Q(name__icontains=search_query) |
            Q(brand__icontains=search_query) |
            Q(plate_number__icontains=search_query)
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

    # Pass all parameters back to the template for pagination links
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


@require_POST
@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
def change_car_status(request, pk):
    """
    HTMX view to toggle a car's status between 'Available' and 'Maintenance'.
    """
    car = get_object_or_404(Car, pk=pk)

    # Determine the new status
    if car.status == Car.Status.AVAILABLE:
        car.status = Car.Status.MAINTENANCE
    elif car.status == Car.Status.MAINTENANCE:
        car.status = Car.Status.AVAILABLE
    # For safety, do not change status if it's 'Booked' or 'In Use'
    else:
        # Return an error or just do nothing
        return HttpResponse(status=400, content="Cannot change status for this car.")

    car.save()

    # Return an empty response. HTMX will remove the card from the DOM.
    return HttpResponse(status=200)

@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
def adminBookings(request):
    """
    MODIFIED: Renders the main booking management shell with tabs.
    The content for each tab is now loaded dynamically via HTMX.
    """
    return render(request, 'admin_panel/adminBookings.html')

# --- New Partial & Modal Views (Added) ---
@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
def booking_list_partial(request, tab):
    """
    MODIFIED: This view now processes filter parameters and applies defaults
    for the 'bookings' tab on initial load.
    """
    context = {'current_tab': tab}
    queryset = Booking.objects.select_related('user', 'car', 'user__profile')
    today = date.today()

    if tab == 'bookings':
        # --- 1. Define Available Filters (No Change) ---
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
            'car_category': Car.Category.choices,
            'payment_method': Booking.PaymentMethod.choices,
        }
        
        # --- 2. Get Selected Filters OR Set Defaults ---
        is_filtering = request.GET.get('filter_form_submitted') # A flag to know if the form was used

        # Use .get() with a default value. If the form was submitted, the default is None.
        # If it's the initial load, the default is your specified value.
        default_status = Booking.Status.PENDING if not is_filtering else None
        default_date_range = 'month' if not is_filtering else None
        default_payment_method = Booking.PaymentMethod.ONLINE_PAYMENT if not is_filtering else None

        selected_status = request.GET.get('status', default_status)
        selected_date_range = request.GET.get('date_range', default_date_range)
        selected_car_category = request.GET.get('car_category')
        selected_payment_method = request.GET.get('payment_method', default_payment_method)
        search_query = request.GET.get('search', '')

        # --- 3. Apply Filters to the Queryset ---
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
        
        if selected_car_category:
            queryset = queryset.filter(car__category=selected_car_category)
        
        if selected_payment_method:
            queryset = queryset.filter(payment_method=selected_payment_method)
        
        if search_query:
            queryset = queryset.filter(
                Q(user__username__icontains=search_query) |
                Q(car__name__icontains=search_query) |
                Q(id__icontains=search_query)
            )

        # --- 4. Pass Selected Values Back to Template ---
        context['selected_filters'] = {
            'status': selected_status,
            'date_range': selected_date_range,
            'car_category': selected_car_category,
            'payment_method': selected_payment_method,
            'search': search_query,
        }

    elif tab == 'pickups':
        queryset = Booking.objects.filter(
            status__in=["paid", "unpaid"],  # Ensure these match your Booking model's status values
            car__status="booked"            # Ensure this matches your Car model's status values
        ).select_related('user', 'car')

        paginator = Paginator(queryset.order_by('-created_at'), 10)
        page_number = request.GET.get('page')
        page_obj = paginator.get_page(page_number)

        context = {
            'bookings': page_obj,
            'current_tab': 'pickups',
        }

        # Debugging logs
        print("Queryset for pickups:", queryset.query)  # Log the raw SQL query
        print("Bookings for pickups:", list(queryset))  # Log the queryset results

        return render(request, 'admin_panel/partials/_booking_card_list.html', context)

    elif tab == 'returns':
        queryset = Booking.objects.filter(
            status="paid",  # Ensure this matches your Booking model's status values
            car__status="in_use"  # Ensure this matches your Car model's status values
        ).select_related('user', 'car')

        paginator = Paginator(queryset.order_by('-created_at'), 10)
        page_number = request.GET.get('page')
        page_obj = paginator.get_page(page_number)

        context = {
            'bookings': page_obj,
            'current_tab': 'returns',
        }

        # Debugging logs
        print("Queryset for returns:", queryset.query)  # Log the raw SQL query
        print("Bookings for returns:", list(queryset))  # Log the queryset results

        return render(request, 'admin_panel/partials/_booking_card_list.html', context)

    elif tab == 'completed':
        queryset = Booking.objects.filter(
            status=Booking.Status.COMPLETED
        ).select_related('user', 'car', 'user__profile')
        
        paginator = Paginator(queryset.order_by('-created_at'), 10)
        page_number = request.GET.get('page')
        page_obj = paginator.get_page(page_number)
        
        context = {
            'bookings': page_obj,
            'current_tab': 'completed',
        }
    
        return render(request, 'admin_panel/partials/_booking_card_list.html', context)

    elif tab == 'penalty':
        queryset = Booking.objects.filter(
            status=Booking.Status.PENALTY
        ).select_related('user', 'car', 'user__profile').prefetch_related('penalties')

        paginator = Paginator(queryset.order_by('-updated_at'), 10)
        page_number = request.GET.get('page')
        page_obj = paginator.get_page(page_number)
        
        context = {
            'bookings': page_obj,
            'current_tab': 'penalty',
        }
    
        return render(request, 'admin_panel/partials/_booking_card_list.html', context)

    elif tab == 'accounts':
        # Accounts tab doesn't need pagination for now, so we handle it separately
        users = User.objects.filter(profile__isnull=False).select_related('profile').order_by('username')
        return render(request, 'admin_panel/partials/_booking_accounts_tab.html', {'users': users})

    # =======================================================
    # === 5. ADD PAGINATION LOGIC (NEW SECTION) =============
    # =======================================================
    paginator = Paginator(queryset.order_by('-created_at'), 10) # Paginate by 10 items
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)
    
    context['bookings'] = page_obj # Pass the page object to the context

    # =======================================================
    # === 6. ADD HTMX OPTIMIZATION (NEW SECTION) ============
    # =======================================================
    # If the request is for a subsequent page (infinite scroll),
    # only send the list of cards, not the whole panel again.
    if page_number and int(page_number) > 1:
        # You will need to create this new partial in the next step
        return render(request, 'admin_panel/partials/_booking_card_list.html', context)

    # For the initial load or a filter submission, render the correct full panel.
    if tab == 'bookings':
        return render(request, 'admin_panel/partials/_booking_management_panel.html', context)
    else: # pickups or returns
        context['panel_title'] = "Today's " + tab.capitalize()
        return render(request, 'admin_panel/partials/_booking_list_panel.html', context)

@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
def booking_detail_modal(request, pk):
    booking = get_object_or_404(
        Booking.objects.select_related(
            'user', 
            'car', 
            'user__profile',
            'pickup_location',
            'payment'  # Add this to include payment data
        ), 
        pk=pk
    )
    context = {'booking': booking}
    return render(request, 'admin_panel/partials/_booking_detail_modal.html', context)

# --- Action Views (Modified for HTMX Trigger Response) ---

@require_POST
@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
def approve_booking(request, pk):
    """
    Approves a booking and updates the status to 'approved'.
    """
    booking = get_object_or_404(Booking.objects.select_related('car'), pk=pk)

    # Ensure the car is not already in use or unavailable
    if booking.status != Booking.Status.PENDING:
        return HttpResponse("Cannot approve: Booking is not in 'Pending' state.", status=400)

    booking.status = Booking.Status.APPROVED
    booking.save()

    # Optionally, return the updated booking card HTML
    return render(request, 'admin_panel/partials/_booking_staff_card.html', {'booking': booking})

@require_POST
@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
@transaction.atomic
def decline_booking(request, pk):
    """
    MODIFIED: Now accepts decline_reason from POST data.
    Declines the booking, sets car to available, and saves decline metadata.
    """
    booking = get_object_or_404(Booking.objects.select_related('car'), pk=pk)
    
    # Get decline reason from POST data
    decline_reason = request.POST.get('decline_reason', '').strip()
    
    # Validate that a reason was provided
    if not decline_reason:
        messages.error(request, "Decline reason is required.")
        response = HttpResponse(status=400)
        return response
    
    # Update booking status and decline metadata
    booking.status = Booking.Status.DECLINED
    booking.decline_reason = decline_reason
    booking.declined_by = request.user
    booking.declined_at = timezone.now()
    booking.save()
    
    # Update car status to available
    booking.car.status = Car.Status.AVAILABLE
    booking.car.save()
    
    messages.success(request, f"Booking #{booking.pk} declined. Car is now available.")
    
    # Return HX-Trigger to refresh the booking list
    response = HttpResponse(status=204)
    response['HX-Trigger'] = 'bookingListChanged'
    return response

@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
def decline_reason_modal(request, pk):
    """
    HTMX partial view to render the decline reason selection modal.
    """
    booking = get_object_or_404(Booking.objects.select_related('user', 'car'), pk=pk)
    
    # Predefined decline reasons
    decline_reasons = [
        "Incomplete/Invalid Documents",
        "Unverified Customer Information",
        "Customer Unresponsive",
        "Vehicle Unavailable",
        "Vehicle Condition Issues",
        "Payment Issues",
        "Schedule Conflict",
        "Service Area Restrictions",
        "Failed Background Verification",
        "Duplicate/Test Booking",
    ]
    
    context = {
        'booking': booking,
        'decline_reasons': decline_reasons,
    }
    
    return render(request, 'admin_panel/partials/_decline_reason_modal.html', context)

@require_POST
@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
def start_rental(request, pk):
    """
    Updates the car's status to 'IN_USE' and marks the booking as picked up.
    """
    booking = get_object_or_404(Booking.objects.select_related('car'), pk=pk)

    # Ensure the booking is in the 'paid' state
    if booking.status != Booking.Status.PAID:
        return HttpResponse("Cannot mark as picked up: Booking is not in 'Paid' state.", status=400)

    # Update the car's status to 'IN_USE'
    booking.car.status = Car.Status.IN_USE
    booking.car.save()

    # Optionally, update the booking status if needed
    messages.success(request, f"Booking #{booking.pk} marked as picked up. Car is now in use.")

    # Return the updated booking card HTML
    return render(request, 'admin_panel/partials/_booking_staff_card.html', {'booking': booking})

@require_POST
@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
@transaction.atomic
def complete_rental(request, pk):
    """
    MODIFIED: Now returns an HX-Trigger instead of a rendered template.
    """
    action = request.POST.get('action')
    booking = get_object_or_404(Booking.objects.select_related('car'), pk=pk)
    booking.status = Booking.Status.COMPLETED

    if action == 'ok':
        booking.car.status = Car.Status.AVAILABLE
        messages.success(request, f"Booking #{booking.pk} completed. Car is now available.")
    elif action == 'maintenance':
        booking.car.status = Car.Status.MAINTENANCE
        messages.warning(request, f"Booking #{booking.pk} completed. Car sent for maintenance.")
    else:
        return HttpResponse("Invalid action.", status=400)
    
    booking.save()
    booking.car.save()
    
    response = HttpResponse(status=204)
    response['HX-Trigger'] = 'bookingListChanged'
    return response

@require_POST
@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
@transaction.atomic
def complete_booking_and_maintenance(request, pk):
    """
    Marks the booking as completed and the associated car as under maintenance.
    """
    booking = get_object_or_404(Booking, pk=pk)

    # Ensure the booking status is 'paid' and the car status is 'in_use'
    if booking.status != Booking.Status.PAID or booking.car.status != Car.Status.IN_USE:
        return JsonResponse({'error': 'Invalid booking or car status.'}, status=400)

    # Update statuses
    booking.status = Booking.Status.COMPLETED
    booking.save()

    car = booking.car
    car.status = Car.Status.MAINTENANCE
    car.save()


    return htmx_messages(request)


@require_POST
@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
def mark_notification_read(request, notification_id):
    """
    Marks a notification as read and returns HX-Redirect header
    to navigate the user to the notification's link.
    """
    notification = get_object_or_404(Notification, id=notification_id, user=request.user)
    
    # Mark as read
    notification.is_read = True
    notification.save(update_fields=['is_read'])
    
    # Get the redirect URL from the notification
    redirect_url = notification.link if notification.link else '/admin_panel/adminBookings/'
    
    # Return empty response with HX-Redirect header
    response = HttpResponse(status=200)
    response['HX-Redirect'] = redirect_url
    
    return response


@require_POST
@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
def mark_all_notifications_read(request):
    """
    Marks all unread notifications for the current user as read.
    Returns updated notification count.
    """
    # Mark all unread notifications as read
    updated_count = Notification.objects.filter(
        user=request.user,
        is_read=False
    ).update(is_read=True)
    
    # Return success response
    # HTMX will refresh the dropdown automatically
    response = HttpResponse(status=200)
    response['HX-Trigger'] = 'notificationsUpdated'
    
    return response


@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
def penalty_modal(request, booking_pk):
    booking = get_object_or_404(Booking, pk=booking_pk)
    
    # Predefined penalties
    predefined_penalties = {
        "Late Return Fee": "1000.00",
        "Minor Scratch": "2500.00",
        "Heavy Cleaning Required": "500.00",
        "Fuel Refill Charge": "1500.00",
    }
    
    context = {
        'booking': booking,
        'predefined_penalties': predefined_penalties,
    }
    return render(request, 'admin_panel/partials/_penalty_modal.html', context)

@require_POST
@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
@transaction.atomic
def add_penalty(request, booking_pk):
    booking = get_object_or_404(Booking, pk=booking_pk)
    
    total_penalty_amount = Decimal('0.00')

    # Get lists of names and amounts from the POST data.
    # Assumes the frontend sends lists with names like 'penalty_name[]' and 'penalty_amount[]'
    penalty_names = request.POST.getlist('penalty_name[]')
    penalty_amounts = request.POST.getlist('penalty_amount[]')

    # Clear any existing penalties for this booking to prevent duplicates
    booking.penalties.all().delete()

    for name, amount_str in zip(penalty_names, penalty_amounts):
        if name and amount_str:
            try:
                amount = Decimal(amount_str)
                if amount > 0:
                    Penalty.objects.create(booking=booking, name=name, amount=amount)
                    total_penalty_amount += amount
            except (ValueError, TypeError):
                # Handle cases where amount is not a valid decimal
                messages.error(request, f"Invalid amount provided for penalty: {name}")
                # Returning a 400 error will stop the process
                return HttpResponse(status=400, content=f"Invalid amount for {name}")

    if total_penalty_amount > 0:
        booking.penalty_amount = total_penalty_amount
        booking.penalty_status = 'unpaid'
        booking.status = Booking.Status.PENALTY
        booking.save(update_fields=['penalty_amount', 'penalty_status', 'status', 'updated_at'])
        messages.success(request, f"Penalties totaling {total_penalty_amount} added to Booking #{booking.pk}.")
    else:
        # If for some reason no penalties were added, revert status if it was penalty before
        booking.penalty_amount = Decimal('0.00')
        booking.penalty_status = 'none'
        # We don't know the previous status, so we can't safely revert it.
        # For now, we assume if you open the modal, you intend to add a penalty.
        # Or we could fetch it from the log. For now, this is sufficient.
        booking.save(update_fields=['penalty_amount', 'penalty_status', 'updated_at'])
        messages.info(request, "No penalties were added.")

    response = HttpResponse(status=204) # 204 No Content is a success signal to HTMX/JS
    response['HX-Trigger'] = 'bookingListChanged'
    return response

@require_POST
@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
@transaction.atomic
def mark_penalty_paid(request, booking_pk):
    booking = get_object_or_404(Booking, pk=booking_pk)
    
    if booking.status != Booking.Status.PENALTY:
        return HttpResponse("Booking does not have an outstanding penalty.", status=400)
        
    booking.status = Booking.Status.COMPLETED
    booking.penalty_status = 'paid'
    booking.save(update_fields=['status', 'penalty_status', 'updated_at'])
    
    # Set car to maintenance
    booking.car.status = Car.Status.MAINTENANCE
    booking.car.save()
    
    messages.success(request, f"Booking #{booking.pk} penalty paid and completed. Car is now in maintenance.")
    
    response = HttpResponse(status=204)
    response['HX-Trigger'] = 'bookingListChanged'
    return response

@require_POST
@login_required(login_url='staff_login')
@user_passes_test(in_staff_group, login_url='staff_login')
@transaction.atomic
def mark_delinquent(request, booking_pk):
    booking = get_object_or_404(Booking.objects.select_related('user'), pk=booking_pk)
    
    if booking.status != Booking.Status.PENALTY:
        return HttpResponse("Booking does not have an outstanding penalty.", status=400)

    user = booking.user
    user.is_active = False
    user.save()
    
    # Close out the booking financially and operationally
    booking.status = Booking.Status.COMPLETED
    booking.penalty_status = 'paid' # Or a new 'waived' status if you add it later
    booking.save(update_fields=['status', 'penalty_status', 'updated_at'])
    
    # Set car to available
    booking.car.status = Car.Status.AVAILABLE
    booking.car.save()
    
    messages.error(request, f"User {user.username} has been marked as delinquent and their account deactivated. Booking #{booking.pk} closed.")
    
    response = HttpResponse(status=204)
    response['HX-Trigger'] = 'bookingListChanged'
    return response

# This helper view for messages doesn't need any changes.
def htmx_messages(request):
    return render(request, 'admin_panel/partials/_htmx_messages.html')