"""
Admin Panel Permissions

Shared permission helpers and decorators for admin panel views.
"""

from functools import wraps

from django.contrib.auth.decorators import login_required, user_passes_test

from config.utils.permissions import is_staff_member


def in_staff_group(user):
    """Check if user is an authorized staff member."""
    return is_staff_member(user)


def staff_required(view_func):
    """
    Combined decorator that requires login and staff group membership.
    Redirects to staff_login if either check fails.
    """

    @wraps(view_func)
    def wrapped_view(request, *args, **kwargs):
        return view_func(request, *args, **kwargs)

    decorated = login_required(login_url="staff_login")(wrapped_view)
    decorated = user_passes_test(in_staff_group, login_url="staff_login")(decorated)
    return decorated
