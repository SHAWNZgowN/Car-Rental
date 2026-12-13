"""
Permissions and access control policies for the bookings app.
"""

from typing import Any

from rest_framework import permissions

from apps.bookings.models import Booking
from apps.rentals.models import CarInstance
from config.utils.permissions import is_staff_member


class IsBookingOwner(permissions.BasePermission):
    """
    Permission check granting access to staff or the booking owner.
    """

    def has_permission(self, request, view) -> bool:
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request, view, obj) -> bool:
        return bool(
            request.user
            and request.user.is_authenticated
            and (
                is_staff_member(request.user)
                or getattr(obj, "user", None) == request.user
            )
        )


IsBookingOwnerOrAdmin = IsBookingOwner


class CanModifyBooking(permissions.BasePermission):
    """
    Allows staff or owner to modify booking only when in a modifiable status.
    """

    MODIFIABLE_STATUSES = {
        Booking.Status.PENDING,
        Booking.Status.PENDING_CONFIRMATION,
    }

    def has_permission(self, request, view) -> bool:
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request, view, obj) -> bool:
        is_authorized = bool(
            request.user
            and request.user.is_authenticated
            and (
                is_staff_member(request.user)
                or getattr(obj, "user", None) == request.user
            )
        )
        return (
            is_authorized and getattr(obj, "status", None) in self.MODIFIABLE_STATUSES
        )


class CanCancelBooking(permissions.BasePermission):
    """
    Allows staff or owner to cancel booking when in cancellable status.
    """

    CANCELLABLE_STATUSES = {
        Booking.Status.PENDING,
        Booking.Status.APPROVED,
        Booking.Status.PENDING_CONFIRMATION,
    }

    def has_permission(self, request, view) -> bool:
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request, view, obj) -> bool:
        is_authorized = bool(
            request.user
            and request.user.is_authenticated
            and (
                is_staff_member(request.user)
                or getattr(obj, "user", None) == request.user
            )
        )
        return (
            is_authorized and getattr(obj, "status", None) in self.CANCELLABLE_STATUSES
        )


def can_view_booking(user: Any, booking: Any) -> bool:
    """Check if the user is authorized to view the given booking."""
    if not user or not user.is_authenticated:
        return False
    return bool(is_staff_member(user) or getattr(booking, "user_id", None) == user.id)


def can_cancel_booking(user: Any, booking: Any) -> tuple[bool, str]:
    """Check if the user is allowed to cancel the given booking."""
    if not user or not user.is_authenticated:
        return False, "Authentication required."
    if not (is_staff_member(user) or getattr(booking, "user_id", None) == user.id):
        return False, "You do not have permission to cancel this booking."

    cancellable_statuses = {
        Booking.Status.PENDING,
        Booking.Status.APPROVED,
        Booking.Status.PENDING_CONFIRMATION,
    }
    if getattr(booking, "status", None) not in cancellable_statuses:
        status_display = (
            booking.get_status_display()
            if hasattr(booking, "get_status_display")
            else booking.status
        )
        return (
            False,
            f"Booking #{booking.id} cannot be cancelled because its status is '{status_display}'.",
        )
    return True, ""


def can_extend_booking(user: Any, booking: Any) -> tuple[bool, str]:
    """Check if the user is allowed to extend the given booking."""
    if not user or not user.is_authenticated:
        return False, "Authentication required."
    if not (is_staff_member(user) or getattr(booking, "user_id", None) == user.id):
        return False, "You do not have permission to extend this booking."
    if getattr(booking, "status", None) != Booking.Status.PAID:
        return False, "Only paid bookings can be extended."

    car_instance = getattr(booking, "car_instance", None)
    if not car_instance or car_instance.status != CarInstance.Status.IN_USE:
        return False, "Assigned vehicle must be in use to extend booking."
    return True, ""


def can_access_receipt(user: Any, booking: Any) -> tuple[bool, str]:
    """Check if the user is allowed to view the payment receipt for the booking."""
    if not user or not user.is_authenticated:
        return False, "Authentication required."
    if not (is_staff_member(user) or getattr(booking, "user_id", None) == user.id):
        return False, "You do not have permission to access this receipt."

    payment = getattr(booking, "payment", None)
    if not payment or not getattr(payment, "receipt_number", None):
        return False, "Receipt details are not available for this booking."
    return True, ""


def check_rebook_eligibility(user: Any, booking: Any) -> dict[str, Any]:
    """
    Check if a declined booking can be rebooked.
    Evaluates car instance availability and user active booking constraints.
    """
    car_available = False
    if hasattr(booking, "car") and booking.car:
        car_available = booking.car.instances.filter(
            status=CarInstance.Status.AVAILABLE
        ).exists()

    has_active_booking = False
    if user and user.is_authenticated:
        has_active_booking = Booking.objects.filter(
            user=user,
            status__in=[
                Booking.Status.PENDING,
                Booking.Status.APPROVED,
                Booking.Status.PAID,
            ],
        ).exists()

    disable_reason = ""
    if not car_available:
        disable_reason = "Car is currently unavailable"
    elif has_active_booking:
        disable_reason = "You have an active booking"

    return {
        "car_available": car_available,
        "has_active_booking": has_active_booking,
        "button_disabled": not car_available or has_active_booking,
        "disable_reason": disable_reason,
        "decline_reasons": getattr(booking, "decline_reasons", []) or [],
    }
