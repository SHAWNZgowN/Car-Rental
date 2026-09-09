"""
Permissions and access control policies for the users app.
"""

from typing import Any

from rest_framework import permissions

from apps.users.models import Profile


class IsOwnerOrAdmin(permissions.BasePermission):
    """
    Permission check granting access to staff or the profile/user owner.
    """

    def has_permission(self, request: Any, view: Any) -> bool:
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request: Any, view: Any, obj: Any) -> bool:
        if not (request.user and request.user.is_authenticated):
            return False
        if request.user.is_staff:
            return True
        if hasattr(obj, "user"):
            return obj.user == request.user
        return obj == request.user


IsAdminOrSelf = IsOwnerOrAdmin


class IsVerifiedUser(permissions.BasePermission):
    """
    Permission check requiring the user to have a verified profile.
    """

    def has_permission(self, request: Any, view: Any) -> bool:
        if not (request.user and request.user.is_authenticated):
            return False
        if request.user.is_staff:
            return True
        profile = getattr(request.user, "profile", None)
        return bool(profile and profile.status == Profile.Status.VERIFIED)

    def has_object_permission(self, request: Any, view: Any, obj: Any) -> bool:
        return self.has_permission(request, view)


def can_view_profile(user: Any, target_profile_or_user: Any) -> bool:
    """Return True if user has permission to view the target profile."""
    if not user or not user.is_authenticated:
        return False
    if user.is_staff:
        return True
    target_user = getattr(target_profile_or_user, "user", target_profile_or_user)
    return target_user == user


def can_edit_profile(user: Any, target_profile_or_user: Any) -> bool:
    """Return True if user has permission to edit the target profile."""
    return can_view_profile(user, target_profile_or_user)
