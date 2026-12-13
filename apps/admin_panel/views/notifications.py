"""
Admin Panel Notification Views

Handles notification management for staff.
"""

import json
from urllib.parse import urlsplit

from django.contrib.auth.decorators import login_required, user_passes_test
from django.http import HttpResponse, HttpResponseBadRequest
from django.shortcuts import render
from django.urls import Resolver404, resolve
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from apps.admin_panel.permissions import in_staff_group
from apps.admin_panel.services.notifications import (
    mark_all_staff_notifications_read,
    mark_staff_notification_read,
)


@require_POST
@login_required(login_url="staff_login")
@user_passes_test(in_staff_group, login_url="staff_login")
def mark_notification_read(request, notification_id):
    """
    Marks a notification as read and returns HX-Redirect header
    to navigate the user to the notification's link.
    """
    redirect_url = mark_staff_notification_read(request.user, notification_id)
    response = HttpResponse(status=200)
    response["HX-Redirect"] = redirect_url

    return response


@require_POST
@login_required(login_url="staff_login")
@user_passes_test(in_staff_group, login_url="staff_login")
def mark_all_notifications_read(request):
    """Marks all unread notifications for the current user as read."""
    mark_all_staff_notifications_read(request.user)
    response = HttpResponse(status=200)
    response["HX-Trigger"] = json.dumps({"notificationsUpdated": None})

    return response


def htmx_messages(request):
    """Render HTMX messages partial."""
    return render(request, "admin_panel/partials/_htmx_messages.html")


ALLOWED_CONFIRMATION_ICONS = frozenset(
    {
        "fas fa-check",
        "fas fa-check-circle",
        "fas fa-cash-register",
        "fas fa-car-side",
        "fas fa-flag-checkered",
        "fas fa-tools",
        "fas fa-trash",
        "fas fa-trash-alt",
        "fas fa-sign-out-alt",
        "fas fa-exclamation-triangle",
        "fas fa-exclamation-circle",
        "fas fa-info-circle",
        "fas fa-times-circle",
    }
)
ALLOWED_MODAL_TYPES = frozenset({"danger", "warning", "info"})
ALLOWED_CONFIRM_URL_PREFIXES = (
    "/admin_panel/adminBookings/",
    "/admin_panel/bookings/",
    "/admin_panel/cars/",
    "/admin_panel/notifications/",
    "/bookings/cancel/",
    "/accounts/logout/",
)


def _is_valid_confirm_url(url: str) -> bool:
    if not url or not url.startswith("/") or url.startswith("//") or "\\" in url:
        return False
    if not url_has_allowed_host_and_scheme(url, allowed_hosts=None):
        return False
    path = urlsplit(url).path
    if ".." in path.split("/") or not path.startswith(ALLOWED_CONFIRM_URL_PREFIXES):
        return False
    try:
        resolve(path)
    except Resolver404:
        return False
    return True


@login_required(login_url="login")
def confirmation_modal(request):
    """
    Return confirmation modal content with dynamic context.

    Query Parameters:
        - title: Modal title (default: "Confirm Action")
        - message: Confirmation message (default: "Are you sure?")
        - confirm_url: Same-origin Django action path to POST to on confirm
        - type: 'danger', 'warning', or 'info' (default: 'info')
        - icon: Allowlisted FontAwesome icon class (optional)
        - confirm_text: Confirm button text (default: "Confirm")
        - cancel_text: Cancel button text (default: "Cancel")
    """
    confirm_url = request.GET.get("confirm_url", "").strip()
    if confirm_url and not _is_valid_confirm_url(confirm_url):
        return HttpResponseBadRequest("Invalid confirmation URL.")

    icon = request.GET.get("icon", "").strip()
    if icon not in ALLOWED_CONFIRMATION_ICONS:
        icon = ""

    modal_type = request.GET.get("type", "info").strip()
    if modal_type not in ALLOWED_MODAL_TYPES:
        modal_type = "info"

    context = {
        "title": request.GET.get("title", "Confirm Action"),
        "message": request.GET.get("message", "Are you sure you want to proceed?"),
        "confirm_url": confirm_url,
        "type": modal_type,
        "icon": icon,
        "confirm_text": request.GET.get("confirm_text", "Confirm"),
        "cancel_text": request.GET.get("cancel_text", "Cancel"),
    }
    return render(request, "partials/_confirmation_modal.html", context)
