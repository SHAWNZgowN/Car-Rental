"""Booking Services Module - Advance Booking Creation and Eligibility."""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.bookings.services.advance_lifecycle import AdvanceBookingLifecycleService

logger = logging.getLogger(__name__)


class AdvanceBookingService:
    """Service handling Advance Booking eligibility, creation, and lifecycle delegation."""

    @staticmethod
    def check_advance_eligibility(car, pickup_date, return_date) -> dict[str, Any]:
        """Check if advance booking is possible for a given car and date range."""
        from apps.rentals.models import CarInstance

        eligible_instances = []
        active_bookings = []
        earliest_available = None

        instances = CarInstance.objects.filter(car=car)

        for instance in instances:
            is_available, active_booking = instance.will_be_available_by(pickup_date)

            if is_available:
                if not AdvanceBookingService._is_instance_blocked(
                    instance, pickup_date, return_date
                ):
                    eligible_instances.append(instance)
                    if active_booking:
                        active_bookings.append(active_booking)
            elif active_booking:
                turnaround_hours = getattr(
                    settings, "ADVANCE_BOOKING_TURNAROUND_HOURS", 24
                )
                instance_earliest = active_booking.return_date + timedelta(
                    hours=turnaround_hours
                )
                if earliest_available is None or instance_earliest < earliest_available:
                    earliest_available = instance_earliest

        return {
            "is_eligible": len(eligible_instances) > 0,
            "eligible_instances": eligible_instances,
            "active_bookings": active_bookings,
            "earliest_available": earliest_available,
        }

    @staticmethod
    def _is_instance_blocked(instance, pickup_date, return_date) -> bool:
        """Check if an instance is already blocked by another advance booking."""
        from apps.bookings.models import Booking

        return Booking.objects.filter(
            blocks_car_instance=instance,
            pickup_date__lt=return_date,
            return_date__gt=pickup_date,
            status__in=[
                Booking.Status.PENDING_CONFIRMATION,
                Booking.Status.PENDING,
                Booking.Status.APPROVED,
                Booking.Status.PAID,
            ],
        ).exists()

    @staticmethod
    @transaction.atomic
    def create_advance_booking(user, car, booking_data, selected_instance=None):
        """Create an advance booking with proper locking and status."""
        from apps.bookings.models import AdvanceBookingRequest, Booking
        from apps.rentals.models import CarInstance

        try:
            pickup_date = booking_data["pickup_date"]
            return_date = booking_data["return_date"]

            if selected_instance:
                instance = (
                    CarInstance.objects.select_for_update(skip_locked=True)
                    .filter(pk=selected_instance.pk, car=car)
                    .first()
                )
            else:
                eligibility = AdvanceBookingService.check_advance_eligibility(
                    car, pickup_date, return_date
                )
                if not eligibility["is_eligible"]:
                    return (False, "No eligible instances for advance booking")

                instance = (
                    CarInstance.objects.select_for_update(skip_locked=True)
                    .filter(pk=eligibility["eligible_instances"][0].pk)
                    .first()
                )

            if not instance:
                return (False, "Instance is no longer available for advance booking")

            is_available, active_booking = instance.will_be_available_by(pickup_date)
            if not is_available:
                return (
                    False,
                    "Instance is no longer available for the requested dates",
                )

            if AdvanceBookingService._is_instance_blocked(
                instance, pickup_date, return_date
            ):
                return (False, "Another booking has already reserved this slot")

            grace_hours = getattr(settings, "ADVANCE_BOOKING_GRACE_HOURS", 48)
            grace_period_expires = timezone.now() + timedelta(hours=grace_hours)

            booking = Booking(
                user=user,
                car=car,
                pickup_date=pickup_date,
                return_date=return_date,
                pickup_time=booking_data.get("pickup_time"),
                pickup_location=booking_data.get("pickup_location"),
                payment_method=booking_data.get("payment_method"),
                with_driver=booking_data.get("with_driver", False),
                daily_rate=car.price,
                number_of_days=(return_date - pickup_date).days or 1,
                status=Booking.Status.PENDING_CONFIRMATION,
                is_advance_booking=True,
                blocks_car_instance=instance,
                grace_period_expires=grace_period_expires,
                conflicting_with_active_booking=active_booking,
            )
            booking.save()

            AdvanceBookingRequest.objects.create(
                booking=booking,
                active_renter_booking=active_booking,
                status=AdvanceBookingRequest.Status.PENDING,
            )

            logger.info(
                "Created advance booking #%s for user %s, blocking instance %s",
                booking.id,
                user.username,
                instance.plate_number,
            )
            return (True, booking)
        except Exception as exc:
            logger.error("Error creating advance booking: %s", exc, exc_info=True)
            return (False, str(exc))

    @staticmethod
    def confirm_advance_booking(booking):
        """Transition PENDING_CONFIRMATION booking to PENDING via AdvanceBookingLifecycleService."""
        return AdvanceBookingLifecycleService.confirm_advance_booking(booking)

    @staticmethod
    def wake_up_advance_booking(completed_booking):
        """Wake up advance bookings via AdvanceBookingLifecycleService."""
        return AdvanceBookingLifecycleService.wake_up_advance_booking(completed_booking)

    @staticmethod
    def cancel_advance_booking(booking, reason="Advance booking cancelled"):
        """Cancel advance booking via AdvanceBookingLifecycleService."""
        return AdvanceBookingLifecycleService.cancel_advance_booking(
            booking, reason=reason
        )

    @staticmethod
    def process_expired_grace_periods(*, dry_run=False):
        """Process expired grace periods via AdvanceBookingLifecycleService."""
        return AdvanceBookingLifecycleService.process_expired_grace_periods(
            dry_run=dry_run
        )
