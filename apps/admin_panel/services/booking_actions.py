import logging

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


def approve_booking_workflow(booking):
    if booking.status != Booking.Status.PENDING:
        raise ValueError("Cannot approve: Booking is not in 'Pending' state.")

    if booking.car_instance:
        booking.status = Booking.Status.APPROVED
        booking.save(update_fields=["status", "updated_at"])
        message = f"Booking already has assigned instance {booking.car_instance.plate_number}."
    else:
        success, message = assign_car_instance_to_booking(booking)
        if not success:
            raise ValueError(message)
        booking.status = Booking.Status.APPROVED
        booking.save(update_fields=["status"])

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


def assign_driver_workflow(booking, driver_id):
    if booking.status not in [Booking.Status.APPROVED, Booking.Status.PAID]:
        raise ValueError(
            "Cannot change driver: Booking is not in 'Approved' or 'Paid' state."
        )

    if (
        booking.car_instance
        and booking.car_instance.status == CarInstance.Status.IN_USE
    ):
        raise ValueError("Cannot change driver while vehicle is in use.")

    if not driver_id:
        raise ValueError("Driver selection required.")

    driver = Driver.objects.get(pk=driver_id)
    if not driver.is_available_for_dates(
        booking.pickup_date,
        booking.return_date,
        exclude_booking_pk=booking.pk,
    ):
        raise ValueError("Driver not available.")

    old_driver = booking.driver
    booking.driver = driver
    booking.save(update_fields=["driver", "updated_at"])

    if old_driver and old_driver.pk != driver.pk:
        try:
            old_driver.status = Driver.Status.AVAILABLE
            old_driver.save(update_fields=["status"])
        except Exception as e:
            logger.warning(
                "Failed to update driver status for booking %s: %s",
                getattr(booking, "id", None),
                e,
            )

    try:
        driver.status = Driver.Status.UNAVAILABLE
        driver.save(update_fields=["status"])
    except Exception as e:
        logger.warning(
            "Failed to update driver status for booking %s: %s",
            getattr(booking, "id", None),
            e,
        )

    if old_driver and old_driver.pk != driver.pk:
        return f"Driver changed from {old_driver.full_name} to {driver.full_name}."
    return f"Driver {driver.full_name} assigned to booking #{booking.pk}."


def approve_booking_with_driver_workflow(booking, driver_id):
    if booking.status != Booking.Status.PENDING:
        raise ValueError("Cannot approve: Booking is not in 'Pending' state.")
    if not driver_id:
        raise ValueError("Driver selection required.")

    driver = Driver.objects.get(pk=driver_id)
    if not driver.is_available_for_dates(
        booking.pickup_date,
        booking.return_date,
        exclude_booking_pk=booking.pk,
    ):
        raise ValueError("Driver not available.")

    if not booking.car_instance:
        success, message = assign_car_instance_to_booking(booking)
        if not success:
            raise ValueError(message)
    else:
        message = f"Already has instance {booking.car_instance.plate_number}."

    booking.driver = driver
    booking.status = Booking.Status.APPROVED
    booking.save(update_fields=["status", "driver", "updated_at"])

    try:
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


def decline_booking_workflow(booking, decline_reasons_list, declined_by):
    if booking.car_instance:
        booking.car_instance.status = CarInstance.Status.AVAILABLE
        booking.car_instance.save(update_fields=["status"])

    if booking.blocks_car_instance:
        booking.blocks_car_instance = None

    if booking.driver:
        try:
            booking.driver.status = Driver.Status.AVAILABLE
            booking.driver.save(update_fields=["status"])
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
    booking.save()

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


def confirm_counter_payment_workflow(booking):
    if booking.payment_method != Booking.PaymentMethod.COUNTER_PAYMENT:
        raise ValueError("This booking is not a counter payment.")
    if booking.status != Booking.Status.APPROVED:
        raise ValueError("Only approved bookings can be confirmed as paid.")

    payment = generate_receipt_for_booking(booking)
    logger.info(
        "Generated receipt %s for counter payment booking %s",
        payment.receipt_number,
        booking.pk,
    )

    if not booking.car_instance:
        success, message = assign_car_instance_to_booking(booking)
        if not success:
            raise RuntimeError(
                f"Payment confirmed but vehicle assignment failed: {message}"
            )
        logger.info("Assigned car instance for booking %s: %s", booking.pk, message)

    booking.status = Booking.Status.PAID
    booking.save(update_fields=["status", "updated_at"])
    logger.info("Booking %s marked as PAID via counter payment", booking.pk)

    create_staff_counter_payment_notifications(booking)
    return payment
