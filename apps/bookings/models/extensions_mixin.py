"""
Mixin providing extension-related business logic for the Booking model.
"""

from datetime import timedelta

from django.conf import settings

from config.utils.availability import turnaround_buffer_days


class BookingExtensionMixin:
    """
    Encapsulates extension eligibility checks and calculation logic for Booking instances.
    """

    def can_extend(self):
        """
        Check if this booking can be extended.

        Extension Rules:
        1. Booking must have status='paid' AND car_instance__status='in_use'
        2. User must NOT have any future bookings (pickup_date > current_booking.return_date)
        3. No advance booking must be 'shadow locking' this car instance

        Returns:
            bool: True if booking can be extended, False otherwise
        """
        booking_model = self.__class__

        # Check if this booking is currently active (PAID and IN_USE)
        if (
            self.status != self.Status.PAID
            or not self.car_instance
            or self.car_instance.status != "in_use"
        ):
            return False

        # Check if user has any future bookings after this booking's return date
        future_bookings = booking_model.objects.filter(
            user=self.user,
            pickup_date__gt=self.return_date,
            status__in=[
                self.Status.PENDING_CONFIRMATION,
                self.Status.PENDING,
                self.Status.APPROVED,
                self.Status.PAID,
            ],
        ).exists()

        if future_bookings:
            return False

        # Check for advance bookings "shadow locking" this specific car instance
        # Look for any booking that has locked this instance for pickup within 30 days
        advance_booking_blocking = (
            booking_model.objects.filter(
                blocks_car_instance=self.car_instance,
                pickup_date__lte=self.return_date + timedelta(days=30),
                status__in=[
                    self.Status.PENDING_CONFIRMATION,
                    self.Status.PENDING,
                    self.Status.APPROVED,
                ],
            )
            .exclude(pk=self.pk)
            .exists()
        )

        if advance_booking_blocking:
            return False

        return True

    def get_extension_info(self):
        """
        Get detailed extension limit information for this booking.

        Returns a dict with:
        - can_extend: bool - Whether extension is possible at all
        - is_blocked: bool - True if extension is blocked immediately (no available days)
        - is_limited: bool - True if extension is limited by a future booking
        - max_date: date or None - The latest date the user can extend to
        - reason: str or None - Human-readable reason for limitation
        - next_booking_start: date or None - When the next booking starts

        This method mirrors the logic in get_extension_limit API endpoint
        but is available as a model method for template use.
        """
        booking_model = self.__class__

        # Default response for non-extendable bookings
        default_response = {
            "can_extend": False,
            "is_blocked": False,
            "is_limited": False,
            "max_date": None,
            "max_date_formatted": None,
            "reason": None,
            "next_booking_start": None,
        }

        # Basic eligibility: must be PAID with active car instance
        if self.status != self.Status.PAID:
            default_response["reason"] = "Booking must be in PAID status to extend."
            return default_response

        if not self.car_instance:
            default_response["reason"] = "No vehicle assigned to this booking."
            return default_response

        if self.car_instance.status != "in_use":
            default_response["reason"] = "Vehicle is not currently in use."
            return default_response

        # Check for user's future bookings
        future_user_bookings = booking_model.objects.filter(
            user=self.user,
            pickup_date__gt=self.return_date,
            status__in=[
                self.Status.PENDING_CONFIRMATION,
                self.Status.PENDING,
                self.Status.APPROVED,
                self.Status.PAID,
            ],
        ).exists()

        if future_user_bookings:
            default_response["reason"] = (
                "You have another booking scheduled after this one."
            )
            return default_response

        # Get buffer settings
        buffer_days = turnaround_buffer_days()

        # Find blocking bookings (advance bookings shadow locking this instance)
        blocking_bookings = (
            booking_model.objects.filter(
                blocks_car_instance=self.car_instance,
                pickup_date__gt=self.return_date,
                status__in=[
                    self.Status.PENDING_CONFIRMATION,
                    self.Status.PENDING,
                    self.Status.APPROVED,
                ],
            )
            .exclude(pk=self.pk)
            .order_by("pickup_date")
        )

        # Find regular future bookings on this instance
        regular_future_bookings = (
            booking_model.objects.filter(
                car_instance=self.car_instance,
                pickup_date__gt=self.return_date,
                status__in=[
                    self.Status.PENDING,
                    self.Status.APPROVED,
                    self.Status.PAID,
                ],
            )
            .exclude(pk=self.pk)
            .order_by("pickup_date")
        )

        # Find the earliest constraint
        earliest_blocking = None

        first_blocking = blocking_bookings.first()
        if first_blocking:
            earliest_blocking = first_blocking.pickup_date

        first_regular = regular_future_bookings.first()
        if first_regular:
            regular_first = first_regular.pickup_date
            if earliest_blocking is None or regular_first < earliest_blocking:
                earliest_blocking = regular_first

        # Calculate max_date
        if earliest_blocking:
            # max_date = pickup_date - buffer - 1 (last day user can have the car)
            max_date = earliest_blocking - timedelta(days=buffer_days + 1)

            # Check if max_date is before or on current return date (blocked immediately)
            if max_date <= self.return_date:
                return {
                    "can_extend": False,
                    "is_blocked": True,
                    "is_limited": False,
                    "max_date": None,
                    "max_date_formatted": None,
                    "reason": "This vehicle is reserved for another customer immediately after your return.",
                    "next_booking_start": earliest_blocking,
                }

            return {
                "can_extend": True,
                "is_blocked": False,
                "is_limited": True,
                "max_date": max_date,
                "max_date_formatted": max_date.strftime("%b %d, %Y"),
                "reason": f"Vehicle reserved starting {earliest_blocking.strftime('%b %d')}.",
                "next_booking_start": earliest_blocking,
            }

        # No blocking bookings - can extend freely (up to reasonable limit)
        default_max_days = getattr(settings, "MAX_EXTENSION_DAYS", 30)
        max_date = self.return_date + timedelta(days=default_max_days)

        return {
            "can_extend": True,
            "is_blocked": False,
            "is_limited": False,
            "max_date": max_date,
            "max_date_formatted": max_date.strftime("%b %d, %Y"),
            "reason": None,
            "next_booking_start": None,
        }
