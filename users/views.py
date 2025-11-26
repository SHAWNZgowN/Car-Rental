from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.models import User
from django.contrib.auth import authenticate, login
from config.utils.messages import add_message
from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_POST
from django.http import HttpResponse
from admin_panel.models import Notification
from django.core.cache import cache
from functools import wraps


# ============================================================
# Rate Limiting Decorator (Optional Security Layer)
# ============================================================

def rate_limit(key_prefix, limit=60, period=60):
    """
    Simple rate limiting decorator using Django cache.
    Args:
        key_prefix: Prefix for cache key
        limit: Maximum number of requests
        period: Time period in seconds
    """
    def decorator(func):
        @wraps(func)
        def wrapper(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return func(request, *args, **kwargs)
            
            cache_key = f"{key_prefix}:{request.user.id}"
            requests = cache.get(cache_key, 0)
            
            if requests >= limit:
                # Rate limit exceeded
                response = HttpResponse("Rate limit exceeded. Please try again later.", status=429)
                return response
            
            # Increment request count
            cache.set(cache_key, requests + 1, period)
            
            return func(request, *args, **kwargs)
        return wrapper
    return decorator

def about(request):
    return render(request, "users/aboutUs.html")

def signUp(request):
    return render(request, "users/signup.html") 

def userLogin(request):
    return render(request, 'users/userLogin.html')

def register(request):
    if request.method == "POST":
        email = request.POST.get("email")
        password = request.POST.get("password")
        confirm_password = request.POST.get("confirm_password")

        # Check if passwords match
        if password != confirm_password:
            add_message(request, "Passwords do not match.", level='error')
            return redirect("signup")

        # Check if user already exists
        if User.objects.filter(username=email).exists():
            add_message(request, "Email already registered.", level='error')
            return redirect("signup")

        # Create user
        user = User.objects.create_user(username=email, email=email, password=password)
        user.save()

        add_message(request, "Account created successfully! You can now log in.", level='success')
        return redirect("login")

    return render(request, "users/register.html")

def signIn(request):
    if request.method == "POST":
        email = request.POST.get("email")
        password = request.POST.get("password")
       
        try:
            user = User.objects.get(email=email)
            username = user.username  
        except User.DoesNotExist:
            add_message(request, "Invalid email or password.", level='error')
            return redirect("login")

        user = authenticate(request, username=username, password=password)

        if user is not None:
            login(request, user)
            return redirect("home")  
        else:
            add_message(request, "Invalid email or password.", level='error')
            return redirect("login")  

    return render(request, "users/login.html")


# ============================================================
# Customer Notification HTMX Endpoints
# ============================================================

@login_required
@rate_limit('customer_notifications', limit=120, period=60)  # 120 requests per minute
def customer_notifications_partial(request):
    """
    Returns the customer notification dropdown partial for HTMX polling.
    Customers get booking-related notifications only.
    Optimized with select_related and database indexes.
    Rate limited to prevent excessive polling.
    """
    # Return the most recent 20 notifications (include read ones so history remains visible)
    notifications = Notification.objects.filter(
        user=request.user,
        audience__in=[Notification.Audience.CUSTOMER, Notification.Audience.ALL]
    ).select_related('user').order_by('-created_at')[:20]

    # Count unread separately for badge and 'Mark all read' logic
    notification_count = Notification.objects.filter(
        user=request.user,
        is_read=False,
        audience__in=[Notification.Audience.CUSTOMER, Notification.Audience.ALL]
    ).count()

    context = {
        'notifications': notifications,
        'notification_count': notification_count,
        'read_count': Notification.objects.filter(
            user=request.user,
            is_read=True,
            audience__in=[Notification.Audience.CUSTOMER, Notification.Audience.ALL]
        ).count(),
    }

    # Add cache headers to prevent excessive polling; small max-age to match 5s polling
    response = render(request, 'partials/_notification_dropdown_customer.html', context)
    response['Cache-Control'] = 'private, max-age=5'

    return response


@require_POST
@login_required
@rate_limit('mark_notification', limit=30, period=60)  # 30 requests per minute
def mark_customer_notification_read(request, notification_id):
    """
    Marks a customer notification as read and returns HX-Redirect header
    to navigate the user to the notification's link.
    """
    notification = get_object_or_404(
        Notification, 
        id=notification_id, 
        user=request.user,
        audience__in=[Notification.Audience.CUSTOMER, Notification.Audience.ALL]
    )
    
    # Mark as read
    notification.mark_as_read()
    
    # Get the redirect URL from the notification (use reverse for proper URL)
    from django.urls import reverse
    redirect_url = notification.link if notification.link else reverse('booking_list')
    
    # Return empty response with HX-Redirect header
    response = HttpResponse(status=200)
    response['HX-Redirect'] = redirect_url
    
    return response


@require_POST
@login_required
@rate_limit('mark_all_notifications', limit=10, period=60)  # 10 requests per minute
def mark_all_customer_notifications_read(request):
    """
    Marks all unread customer notifications for the current user as read.
    Returns updated notification count.
    """
    # Mark all unread customer notifications as read
    Notification.objects.filter(
        user=request.user,
        is_read=False,
        audience__in=[Notification.Audience.CUSTOMER, Notification.Audience.ALL]
    ).update(is_read=True)
    
    # Return success response
    response = HttpResponse(status=200)
    import json
    response['HX-Trigger'] = json.dumps({'customerNotificationsUpdated': None})
    
    return response


@require_POST
@login_required
@rate_limit('delete_read_notifications', limit=5, period=60)
def delete_read_customer_notifications(request):
    """
    Deletes all read notifications for the current customer.
    Returns an HX trigger so the dropdown and badge refresh.
    """
    qs = Notification.objects.filter(
        user=request.user,
        is_read=True,
        audience__in=[Notification.Audience.CUSTOMER, Notification.Audience.ALL]
    )
    deleted_count, _ = qs.delete()

    response = HttpResponse(status=200)
    import json
    response['HX-Trigger'] = json.dumps({'customerNotificationsUpdated': None})
    response['X-Deleted-Notifications'] = str(deleted_count)
    return response


# ============================================================
# User Profile View
# ============================================================

@login_required
def profile_view(request):
    """
    Displays the user's profile page.
    Only accessible to verified users (enforced in template/nav).
    """
    user = request.user
    profile = user.profile
    
    # Get Google profile picture if available
    google_picture = None
    try:
        google_account = user.socialaccount_set.first()
        if google_account and google_account.extra_data:
            google_picture = google_account.extra_data.get('picture')
    except Exception:
        pass
    
    context = {
        'user': user,
        'profile': profile,
        'google_picture': google_picture,
    }
    
    return render(request, 'users/profile.html', context)


