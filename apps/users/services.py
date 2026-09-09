"""
Business logic and domain services for the users app.
"""

import logging
from typing import Any

from django.contrib.auth import authenticate
from django.contrib.auth.models import User
from django.shortcuts import get_object_or_404
from django.urls import reverse

from apps.admin_panel.models import Notification

logger = logging.getLogger(__name__)


def validate_registration(
    email: str, password: str, confirm_password: str
) -> str | None:
    """Validate user registration inputs."""
    if password != confirm_password:
        return "Passwords do not match."

    if User.objects.filter(username=email).exists():
        return "Email already registered."

    return None


def create_user_account(email: str, password: str) -> User:
    """Create a new standard user account."""
    return User.objects.create_user(
        username=email,
        email=email,
        password=password,
    )


def authenticate_user_by_email(request: Any, email: str, password: str) -> User | None:
    """Authenticate a user using their email address as username."""
    try:
        username = User.objects.get(email=email).username
    except User.DoesNotExist:
        return None

    return authenticate(request, username=username, password=password)


def build_profile_context(user: Any) -> dict[str, Any]:
    """Build template context dictionary for user profile display."""
    profile = user.profile
    google_picture = None

    try:
        google_account = user.socialaccount_set.first()
        if google_account and google_account.extra_data:
            google_picture = google_account.extra_data.get("picture")
    except Exception as e:
        logger.debug("Failed to extract Google social account picture: %s", e)

    return {
        "user": user,
        "profile": profile,
        "google_picture": google_picture,
    }


# Backwards compatibility alias
get_user_profile_data = build_profile_context


def mark_customer_notification_read_for_user(user: Any, notification_id: int) -> str:
    """Mark a single customer notification as read and return its redirect target."""
    notification = get_object_or_404(
        Notification.objects.for_customer(user),
        id=notification_id,
    )
    notification.mark_as_read()
    return notification.link if notification.link else reverse("booking_list")


def mark_all_customer_notifications_read_for_user(user: Any) -> int:
    """Mark all unread notifications for a customer as read."""
    return Notification.objects.for_customer(user, is_read=False).update(is_read=True)


def delete_read_customer_notifications_for_user(user: Any) -> int:
    """Delete all read notifications for a customer and return the count."""
    deleted_count, _ = Notification.objects.for_customer(user, is_read=True).delete()
    return deleted_count
