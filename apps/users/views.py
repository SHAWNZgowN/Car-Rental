"""
Views for the users app.
"""

import json
from functools import wraps

from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from apps.admin_panel.models import Notification
from apps.users.services import (
    authenticate_user_by_email,
    build_profile_context,
    create_user_account,
    delete_read_customer_notifications_for_user,
    mark_all_customer_notifications_read_for_user,
    mark_customer_notification_read_for_user,
    validate_registration,
)
from config.utils.messages import add_message


def rate_limit(key_prefix: str, limit: int = 60, period: int = 60):
    """
    Simple rate limiting decorator using Django cache.
    """

    def decorator(func):
        @wraps(func)
        def wrapper(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return func(request, *args, **kwargs)

            cache_key = f"{key_prefix}:{request.user.id}"
            requests = cache.get(cache_key, 0)

            if requests >= limit:
                return HttpResponse(
                    "Rate limit exceeded. Please try again later.",
                    status=429,
                )

            cache.set(cache_key, requests + 1, period)
            return func(request, *args, **kwargs)

        return wrapper

    return decorator


def about(request):
    """Render the about-us page."""
    return render(request, "users/aboutUs.html")


def signUp(request):
    """Render the initial landing/signup page."""
    return render(request, "users/signup.html")


def userLogin(request):
    """Render the customer login page."""
    return render(request, "users/userLogIn.html")


@require_POST
def logout_user(request):
    """
    Logs out the current user and redirects to the login page.
    Handles logout via POST only to protect against CSRF-based forced logouts.
    """
    logout(request)
    if getattr(request, "htmx", False) or request.headers.get("HX-Request") == "true":
        response = HttpResponse(status=200)
        response["HX-Redirect"] = reverse("login")
        return response
    return redirect("login")


def register(request):
    """Process user account registration."""
    if request.method == "POST":
        email = request.POST.get("email")
        password = request.POST.get("password")
        confirm_password = request.POST.get("confirm_password")

        error_message = validate_registration(email, password, confirm_password)
        if error_message:
            add_message(request, error_message, level="error")
            return redirect("signup")

        create_user_account(email, password)
        add_message(
            request,
            "Account created successfully! You can now log in.",
            level="success",
        )
        return redirect("login")

    return render(request, "users/register.html")


def signIn(request):
    """Process customer sign-in authentication."""
    if request.method == "POST":
        email = request.POST.get("email")
        password = request.POST.get("password")

        user = authenticate_user_by_email(request, email, password)
        if user is not None:
            login(request, user)
            return redirect("home")

        add_message(request, "Invalid email or password.", level="error")
        return redirect("login")

    return render(request, "users/login.html")


@login_required
def profile_view(request):
    """
    Displays the user's profile page.
    Only accessible to verified users (enforced in template/nav).
    """
    return render(request, "users/profile.html", build_profile_context(request.user))


@login_required
@rate_limit("customer_notifications", limit=120, period=60)
def customer_notifications_partial(request):
    """
    Returns the customer notification dropdown partial for HTMX polling.
    Customers get booking-related notifications only.
    Optimized with select_related and database indexes.
    Rate limited to prevent excessive polling.
    """
    context = {
        "notifications": Notification.objects.for_customer(request.user).recent(
            limit=20
        ),
        "notification_count": Notification.objects.for_customer(
            request.user,
            is_read=False,
        ).count(),
        "read_count": Notification.objects.for_customer(
            request.user,
            is_read=True,
        ).count(),
    }

    response = render(
        request,
        "partials/_notification_dropdown_customer.html",
        context,
    )
    response["Cache-Control"] = "private, max-age=5"
    return response


@require_POST
@login_required
@rate_limit("mark_notification", limit=30, period=60)
def mark_customer_notification_read(request, notification_id: int):
    """
    Marks a customer notification as read and returns HX-Redirect header
    to navigate the user to the notification's link.
    """
    redirect_url = mark_customer_notification_read_for_user(
        request.user,
        notification_id,
    )
    response = HttpResponse(status=200)
    response["HX-Redirect"] = redirect_url
    return response


@require_POST
@login_required
@rate_limit("mark_all_notifications", limit=10, period=60)
def mark_all_customer_notifications_read(request):
    """
    Marks all unread customer notifications for the current user as read.
    Returns updated notification count.
    """
    mark_all_customer_notifications_read_for_user(request.user)
    response = HttpResponse(status=200)
    response["HX-Trigger"] = json.dumps({"customerNotificationsUpdated": None})
    return response


@require_POST
@login_required
@rate_limit("delete_read_notifications", limit=5, period=60)
def delete_read_customer_notifications(request):
    """
    Deletes all read notifications for the current customer.
    Returns an HX trigger so the dropdown and badge refresh.
    """
    deleted_count = delete_read_customer_notifications_for_user(request.user)
    response = HttpResponse(status=200)
    response["HX-Trigger"] = json.dumps({"customerNotificationsUpdated": None})
    response["X-Deleted-Notifications"] = str(deleted_count)
    return response
