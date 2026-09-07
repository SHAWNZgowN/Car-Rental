import json
from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.http import HttpResponse
from django.shortcuts import render
from django.views.decorators.http import require_POST

from apps.users.queries.notifications import (
    customer_notification_count,
    recent_customer_notifications,
)
from apps.users.services.notifications import (
    delete_read_customer_notifications_for_user,
    mark_all_customer_notifications_read_for_user,
    mark_customer_notification_read_for_user,
)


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
                return HttpResponse(
                    "Rate limit exceeded. Please try again later.",
                    status=429,
                )

            cache.set(cache_key, requests + 1, period)
            return func(request, *args, **kwargs)

        return wrapper

    return decorator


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
        "notifications": recent_customer_notifications(request.user),
        "notification_count": customer_notification_count(
            request.user,
            is_read=False,
        ),
        "read_count": customer_notification_count(
            request.user,
            is_read=True,
        ),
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
def mark_customer_notification_read(request, notification_id):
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
