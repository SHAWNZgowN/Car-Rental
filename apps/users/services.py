"""
Business logic and domain services for the users app.
"""

import logging
from typing import Any

from allauth.account.models import EmailAddress
from allauth.socialaccount.adapter import get_adapter as get_social_adapter
from allauth.socialaccount.models import SocialAccount, SocialApp
from django.contrib.auth import authenticate
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.contrib.sites.models import Site
from django.core.exceptions import MultipleObjectsReturned, ValidationError
from django.core.validators import validate_email
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.urls import reverse

from apps.admin_panel.models import Notification

logger = logging.getLogger(__name__)


def is_google_oauth_available(request: Any) -> bool:
    """Return True if a single Google SocialApp is configured for the active Site."""
    try:
        get_social_adapter().get_app(request, "google")
    except (SocialApp.DoesNotExist, MultipleObjectsReturned, Site.DoesNotExist):
        return False
    return True


def normalize_email(email: str | None) -> str:
    """Normalize an email address to stripped lowercase."""
    return (email or "").strip().lower()


def email_is_registered(normalized_email: str) -> bool:
    """Return True if an email is already associated with a User or OAuth account."""
    return (
        User.objects.filter(
            Q(email__iexact=normalized_email) | Q(username__iexact=normalized_email)
        ).exists()
        or EmailAddress.objects.filter(email__iexact=normalized_email).exists()
        or SocialAccount.objects.filter(
            extra_data__email__iexact=normalized_email
        ).exists()
    )


def validate_registration(
    email: str | None, password: str | None, confirm_password: str | None
) -> str | None:
    """Validate user registration inputs using Django email and password validators."""
    normalized_email = normalize_email(email)
    if not normalized_email:
        return "Please enter a valid email address."

    try:
        validate_email(normalized_email)
    except ValidationError:
        return "Please enter a valid email address."

    password = password or ""
    confirm_password = confirm_password or ""
    if not password:
        return "Please enter a password."

    if password != confirm_password:
        return "Passwords do not match."

    try:
        validate_password(
            password,
            user=User(username=normalized_email, email=normalized_email),
        )
    except ValidationError as exc:
        return " ".join(exc.messages)

    if email_is_registered(normalized_email):
        return "Email already registered."

    return None


def create_user_account(email: str, password: str) -> User:
    """Create a new standard user account with a normalized lowercase email."""
    normalized_email = normalize_email(email)
    return User.objects.create_user(
        username=normalized_email,
        email=normalized_email,
        password=password,
    )


def authenticate_user_by_email(
    request: Any, email: str | None, password: str | None
) -> User | None:
    """Authenticate a user case-insensitively by email without duplicate-object errors."""
    normalized_email = normalize_email(email)
    if not normalized_email or not password:
        return None

    candidates = list(
        User.objects.filter(
            Q(email__iexact=normalized_email) | Q(username__iexact=normalized_email)
        ).distinct()[:2]
    )
    if len(candidates) != 1:
        return None

    return authenticate(request, username=candidates[0].username, password=password)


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
    from apps.admin_panel.context_processors.notifications import (
        invalidate_notification_cache,
    )

    updated = Notification.objects.for_customer(user, is_read=False).update(is_read=True)
    invalidate_notification_cache(user.pk)
    return updated


def delete_read_customer_notifications_for_user(user: Any) -> int:
    """Delete all read notifications for a customer and return the count."""
    deleted_count, _ = Notification.objects.for_customer(user, is_read=True).delete()
    return deleted_count
