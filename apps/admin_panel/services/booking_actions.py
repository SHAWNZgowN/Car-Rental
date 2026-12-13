import logging

from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from apps.admin_panel.services.notifications import (
    create_customer_notification,
    create_staff_counter_payment_notifications,
)
from apps.bookings.helpers import (
    assign_car_instance_to_booking,
    generate_receipt_for_booking,
)
from apps.bookings.models import Booking
from apps.rentals.models import CarInstance, Driver

logger = logging.getLogger(__name__)


ALLOWED_DECLINE_STATUSES = {
    Booking.Status.PENDING,
    Booking.Status.PENDING_CONFIRMATION,
    Booking.Status.APPROVED,
}


@transaction.atomic
def approve_booking_workflow(booking):
    booking = Booking.objects.select_for_update().select_related("car").get(pk=booking.pk)
    if booking.status != Booking.Status.PENDING:
        raise ValueError("Cannot approve: Booking is not in 'Pending' state.")

    if booking.car_instance_id:
        car_instance = CarInstance.objects.select_for_update().get(
            pk=booking.car_instance_id
        )
        booking.status = Booking.Status.APPROVED
        booking.save(update_fields=["status", "updated_at"])
        message = f"Booking already has assigned instance {car_instance.plate_number}."
    else:
        success, message = assign_car_instance_to_booking(booking)
        if not success:
            raise ValueError(message)
        booking.status = Booking.Status.APPROVED
        booking.save(update_fields=["status", "updated_at"])

    base = reverse("booking_list")
    link = f"{base}?tab=recent"
    create_customer_notification(
        user=booking.user,
        notification_type="BOOKING_APPROVED",
        title=f"Booking #{booking.pk} approved",
        message=f"Your booking #{booking.pk} has been approved. {message}",
        link=link,
        related_booking_id=booking.pk,
        icon="fa-check-circle",
        color="green",
        priority=1,
    )
    return message


def get_available_drivers_for_booking(booking):
    return Driver.get_available_drivers(
        booking.pickup_date,
        booking.return_date,
        exclude_booking_pk=booking.pk,
    )


@transaction.atomic
def assign_driver_workflow(booking, driver_id):
    booking = Booking.objects.select_for_update().get(pk=booking.pk)
    if booking.status not in [Booking.Status.APPROVED, Booking.Status.PAID]:
        raise ValueError(
            "Cannot change driver: Booking is not in 'Approved' or 'Paid' state."
        )

    if booking.car_instance_id:
        car_instance = CarInstance.objects.select_for_update().get(
            pk=booking.car_instance_id
        )
        if car_instance.status == CarInstance.Status.IN_USE:
            raise ValueError("Cannot change driver while vehicle is in use.")

    if not driver_id:
        raise ValueError("Driver selection required.")
    try:
        target_driver_id = int(driver_id)
    except (TypeError, ValueError) as exc:
        raise ValueError("Driver selection required.") from exc

    driver_ids = sorted(
        {target_driver_id} | ({booking.driver_id} if booking.driver_id else set())
    )
    locked_drivers = {
        d.pk: d
        for d in Driver.objects.select_for_update()
        .filter(pk__in=driver_ids)
        .order_by("pk")
    }
    driver = locked_drivers.get(target_driver_id)
    if driver is None:
        raise Driver.DoesNotExist()
    if not driver.is_available_for_dates(
        booking.pickup_date,
        booking.return_date,
        exclude_booking_pk=booking.pk,
    ):
        raise ValueError("Driver not available.")

    old_driver = (
        locked_drivers.get(booking.driver_id)
        if booking.driver_id and booking.driver_id != driver.pk
        else None
    )
    booking.driver = driver
    booking.save(update_fields=["driver", "updated_at"])

    if old_driver:
        try:
            with transaction.atomic():
                old_driver.status = Driver.Status.AVAILABLE
                old_driver.save(update_fields=["status"])
        except Exception as e:
            logger.warning(
                "Failed to update driver status for booking %s: %s",
                getattr(booking, "id", None),
                e,
            )

    try:
        with transaction.atomic():
            driver.status = Driver.Status.UNAVAILABLE
            driver.save(update_fields=["status"])
    except Exception as e:
        logger.warning(
            "Failed to update driver status for booking %s: %s",
            getattr(booking, "id", None),
            e,
        )

    if old_driver:
        return f"Driver changed from {old_driver.full_name} to {driver.full_name}."
    return f"Driver {driver.full_name} assigned to booking #{booking.pk}."


@transaction.atomic
def approve_booking_with_driver_workflow(booking, driver_id):
    booking = Booking.objects.select_for_update().select_related("car").get(pk=booking.pk)
    if booking.status != Booking.Status.PENDING:
        raise ValueError("Cannot approve: Booking is not in 'Pending' state.")
    if not driver_id:
        raise ValueError("Driver selection required.")

    if not booking.car_instance_id:
        success, message = assign_car_instance_to_booking(booking)
        if not success:
            raise ValueError(message)
    else:
        car_instance = CarInstance.objects.select_for_update().get(
            pk=booking.car_instance_id
        )
        message = f"Already has instance {car_instance.plate_number}."

    driver = Driver.objects.select_for_update().get(pk=driver_id)
    if not driver.is_available_for_dates(
        booking.pickup_date,
        booking.return_date,
        exclude_booking_pk=booking.pk,
    ):
        raise ValueError("Driver not available.")

    booking.driver = driver
    booking.status = Booking.Status.APPROVED
    booking.save(update_fields=["status", "driver", "updated_at"])

    try:
        with transaction.atomic():
            driver.status = Driver.Status.UNAVAILABLE
            driver.save(update_fields=["status"])
    except Exception as e:
        logger.warning(
            "Failed to update driver status for booking %s: %s",
            getattr(booking, "id", None),
            e,
        )

    base = reverse("booking_list")
    link = f"{base}?tab=recent"
    create_customer_notification(
        user=booking.user,
        notification_type="BOOKING_APPROVED",
        title=f"Booking #{booking.pk} approved",
        message=f"Your booking #{booking.pk} has been approved. Driver: {driver.full_name}",
        link=link,
        related_booking_id=booking.pk,
        icon="fa-check-circle",
        color="green",
        priority=1,
    )
    return f"Booking #{booking.pk} approved with driver {driver.full_name}. {message}"


@transaction.atomic
def decline_booking_workflow(booking, decline_reasons_list, declined_by):
    booking = Booking.objects.select_for_update().get(pk=booking.pk)
    if booking.status not in ALLOWED_DECLINE_STATUSES:
        raise ValueError(
            f"Cannot decline booking in '{booking.get_status_display()}' state."
        )

    if booking.car_instance_id:
        car_instance = CarInstance.objects.select_for_update().get(
            pk=booking.car_instance_id
        )
        car_instance.status = CarInstance.Status.AVAILABLE
        car_instance.save(update_fields=["status"])

    if booking.blocks_car_instance_id:
        booking.blocks_car_instance = None

    if booking.driver_id:
        try:
            with transaction.atomic():
                driver = Driver.objects.select_for_update().get(pk=booking.driver_id)
                driver.status = Driver.Status.AVAILABLE
                driver.save(update_fields=["status"])
        except Exception as e:
            logger.warning(
                "Failed to update driver status for booking %s: %s",
                getattr(booking, "id", None),
                e,
            )

    booking.status = Booking.Status.DECLINED
    booking.decline_reasons = decline_reasons_list
    booking.decline_reason = ", ".join(decline_reasons_list)
    booking.declined_by = declined_by
    booking.declined_at = timezone.now()
    booking.save(
        update_fields=[
            "status",
            "decline_reasons",
            "decline_reason",
            "declined_by",
            "declined_at",
            "blocks_car_instance",
            "updated_at",
        ]
    )

    base = reverse("booking_list")
    link = f"{base}?tab=history"
    reasons_message = "; ".join(decline_reasons_list)
    create_customer_notification(
        user=booking.user,
        notification_type="BOOKING_DECLINED",
        title=f"Booking #{booking.pk} declined",
        message=f"Your booking #{booking.pk} was declined. Reason(s): {reasons_message}",
        link=link,
        related_booking_id=booking.pk,
        icon="fa-times-circle",
        color="red",
        priority=1,
    )


@transaction.atomic
def confirm_counter_payment_workflow(booking):
    booking = Booking.objects.select_for_update().select_related("car").get(pk=booking.pk)
    if booking.payment_method != Booking.PaymentMethod.COUNTER_PAYMENT:
        raise ValueError("This booking is not a counter payment.")
    if booking.status != Booking.Status.APPROVED:
        raise ValueError("Only approved bookings can be confirmed as paid.")

    if not booking.car_instance_id:
        success, message = assign_car_instance_to_booking(booking)
        if not success:
            raise RuntimeError(
                f"Payment confirmation failed because vehicle assignment failed: {message}"
            )
        logger.info("Assigned car instance for booking %s: %s", booking.pk, message)

    payment = generate_receipt_for_booking(booking)
    logger.info(
        "Generated receipt %s for counter payment booking %s",
        payment.receipt_number,
        booking.pk,
    )

    booking.status = Booking.Status.PAID
    booking.save(update_fields=["status", "updated_at"])
    logger.info("Booking %s marked as PAID via counter payment", booking.pk)

    create_staff_counter_payment_notifications(booking)
    return payment
