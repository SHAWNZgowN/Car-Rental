"""
Views for the users app.
"""

import json
from functools import wraps

from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.db import IntegrityError
from django.db.models import Count, Q
from django.http import (
    Http404,
    HttpResponse,
    HttpResponseForbidden,
)
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from apps.admin_panel.models import Notification
from apps.users.models import Profile
from apps.users.services import (
    authenticate_user_by_email,
    build_profile_context,
    create_user_account,
    delete_read_customer_notifications_for_user,
    is_google_oauth_available,
    mark_all_customer_notifications_read_for_user,
    mark_customer_notification_read_for_user,
    validate_registration,
)
from apps.users.storage import build_private_document_response
from config.utils.messages import add_message
from config.utils.permissions import is_staff_member
from config.utils.rate_limit import is_rate_limited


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
    """Redirect legacy /users/about/ permanently to canonical /about/."""
    return redirect("about", permanent=True)


def signUp(request):
    """Render the initial landing/signup page."""
    return render(
        request,
        "users/signup.html",
        {"google_oauth_available": is_google_oauth_available(request)},
    )


def userLogin(request):
    """Render the customer login page."""
    return render(
        request,
        "users/userLogIn.html",
        {"google_oauth_available": is_google_oauth_available(request)},
    )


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
        email = request.POST.get("email", "")
        password = request.POST.get("password", "")
        confirm_password = request.POST.get("confirm_password", "")

        if is_rate_limited(request, "customer_register", email):
            return HttpResponse(
                "Too many attempts. Please try again later.", status=429
            )

        error_message = validate_registration(email, password, confirm_password)
        if error_message:
            add_message(request, error_message, level="error")
            return redirect("signup")

        try:
            create_user_account(email, password)
        except IntegrityError:
            add_message(request, "Email already registered.", level="error")
            return redirect("signup")

        add_message(
            request,
            "Account created successfully! You can now log in.",
            level="success",
        )
        return redirect("login")

    return redirect("signup")


def signIn(request):
    """Process customer sign-in authentication."""
    if request.method == "POST":
        email = request.POST.get("email", "")
        password = request.POST.get("password", "")

        if is_rate_limited(request, "customer_login", email):
            return HttpResponse(
                "Too many attempts. Please try again later.", status=429
            )

        user = authenticate_user_by_email(request, email, password)
        if user is not None:
            login(request, user)
            return redirect("home")

        add_message(request, "Invalid email or password.", level="error")
        return redirect("login")

    return redirect("login")


IDENTITY_DOCUMENT_FIELDS = frozenset(
    {
        "valid_id_front",
        "valid_id_back",
        "drivers_license_front",
        "drivers_license_back",
    }
)


@login_required
def serve_identity_document(request, profile_id: int, field_name: str):
    """Serve a private customer identity document only to the owner or authorized staff."""
    if field_name not in IDENTITY_DOCUMENT_FIELDS:
        raise Http404

    profile = get_object_or_404(Profile.objects.select_related("user"), pk=profile_id)
    is_authorized = profile.user_id == request.user.id or is_staff_member(request.user)
    if not is_authorized:
        return HttpResponseForbidden(
            "You do not have permission to access this document."
        )

    doc_field = getattr(profile, field_name, None)
    return build_private_document_response(doc_field)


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
    counts = Notification.objects.for_customer(request.user).aggregate(
        unread_count=Count("id", filter=Q(is_read=False)),
        read_count=Count("id", filter=Q(is_read=True)),
    )
    context = {
        "notifications": Notification.objects.for_customer(request.user).recent(
            limit=20
        ),
        "notification_count": counts["unread_count"],
        "read_count": counts["read_count"],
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
