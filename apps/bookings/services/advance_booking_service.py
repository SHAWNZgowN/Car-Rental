"""Booking Services Module - Advance Booking Creation and Eligibility."""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.bookings.services.advance_lifecycle import AdvanceBookingLifecycleService
from config.utils.availability import turnaround_buffer_days

logger = logging.getLogger(__name__)


class AdvanceBookingService:
    """Service handling Advance Booking eligibility, creation, and lifecycle delegation."""

    @staticmethod
    def check_advance_eligibility(car, pickup_date, return_date) -> dict[str, Any]:
        """Check if advance booking is possible for a given car and date range (batched SQL)."""
        from django.db.models import Q

        from apps.bookings.models import Booking
        from apps.rentals.models import CarInstance

        eligible_instances = []
        active_bookings = []
        earliest_available = None

        instances = list(CarInstance.objects.filter(car=car))
        if not instances:
            return {
                "is_eligible": False,
                "eligible_instances": [],
                "active_bookings": [],
                "earliest_available": None,
            }

        instance_ids = [inst.pk for inst in instances]
        S = Booking.Status
        live_statuses = {S.PENDING, S.PENDING_CONFIRMATION, S.APPROVED, S.PAID}
        active_statuses = {S.PAID, S.APPROVED, S.PENDING}
        buffer = timedelta(days=turnaround_buffer_days())

        relevant_bookings = list(
            Booking.objects.filter(
                Q(car_instance_id__in=instance_ids)
                | Q(blocks_car_instance_id__in=instance_ids),
                status__in=[
                    S.PENDING,
                    S.PENDING_CONFIRMATION,
                    S.APPROVED,
                    S.PAID,
                    S.PENALTY,
                ],
            ).order_by("-return_date", "-pk")
        )

        by_car_instance: dict[int, list[Booking]] = {}
        by_any_instance: dict[int, list[Booking]] = {}
        for b in relevant_bookings:
            if b.car_instance_id:
                by_car_instance.setdefault(b.car_instance_id, []).append(b)
                by_any_instance.setdefault(b.car_instance_id, []).append(b)
            if b.blocks_car_instance_id and b.blocks_car_instance_id != b.car_instance_id:
                by_any_instance.setdefault(b.blocks_car_instance_id, []).append(b)

        for instance in instances:
            assigned = by_car_instance.get(instance.pk, [])
            related = by_any_instance.get(instance.pk, [])

            penalty = next((b for b in assigned if b.status == S.PENALTY), None)
            if penalty:
                is_available, active_booking = False, penalty
            elif instance.status == CarInstance.Status.MAINTENANCE:
                is_available, active_booking = False, None
            elif instance.status == CarInstance.Status.AVAILABLE:
                conflicting = next(
                    (
                        b
                        for b in related
                        if b.status in live_statuses
                        and b.pickup_date <= pickup_date
                        and b.return_date > pickup_date - buffer
                    ),
                    None,
                )
                is_available, active_booking = (
                    (False, conflicting) if conflicting else (True, None)
                )
            else:
                active_booking = next(
                    (b for b in assigned if b.status in active_statuses), None
                )
                if not active_booking:
                    is_available = False
                else:
                    is_available = pickup_date >= active_booking.return_date + buffer

            if is_available:
                is_blocked = any(
                    b.status == S.PENALTY
                    or (
                        b.status in live_statuses
                        and b.pickup_date < return_date + buffer
                        and b.return_date > pickup_date - buffer
                    )
                    for b in related
                )
                if not is_blocked:
                    eligible_instances.append(instance)
                    if active_booking:
                        active_bookings.append(active_booking)
            elif active_booking:
                instance_earliest = active_booking.return_date + buffer
                if earliest_available is None or instance_earliest < earliest_available:
                    earliest_available = instance_earliest

        return {
            "is_eligible": len(eligible_instances) > 0,
            "eligible_instances": eligible_instances,
            "active_bookings": active_bookings,
            "earliest_available": earliest_available,
        }

    @staticmethod
    def _is_instance_blocked(
        instance, pickup_date, return_date, exclude_booking_pk=None
    ) -> bool:
        """Check if an instance is held by a shadow lock or assigned booking in the range."""
        from django.db.models import Q

        from apps.bookings.models import Booking

        blocking = Booking.objects.blocking_overlap(pickup_date, return_date).filter(
            Q(blocks_car_instance=instance) | Q(car_instance=instance)
        )
        if exclude_booking_pk:
            blocking = blocking.exclude(pk=exclude_booking_pk)
        return blocking.exists()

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
