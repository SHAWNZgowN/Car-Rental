import logging

from django.contrib.auth.models import User
from django.db import transaction
from django.shortcuts import get_object_or_404

from apps.admin_panel.context_processors.notifications import (
    invalidate_notification_cache,
)
from apps.admin_panel.models import Notification

logger = logging.getLogger(__name__)


def mark_staff_notification_read(user, notification_id):
    notification = get_object_or_404(
        Notification.objects.for_staff(user), id=notification_id
    )
    notification.mark_as_read()
    return notification.link if notification.link else "/admin_panel/adminBookings/"


def mark_all_staff_notifications_read(user):
    updated = Notification.objects.for_staff(user, is_read=False).update(is_read=True)
    invalidate_notification_cache(user.pk)
    return updated


def create_customer_notification(
    *,
    user,
    notification_type,
    title,
    message,
    link,
    related_booking_id,
    icon,
    color,
    priority,
):
    if not user:
        return None

    try:
        with transaction.atomic():
            return Notification.objects.create(
                user=user,
                audience=Notification.Audience.CUSTOMER,
                notification_type=getattr(
                    Notification.NotificationType, notification_type
                ),
                title=title,
                message=message,
                link=link,
                related_booking_id=related_booking_id,
                icon=icon,
                color=color,
                priority=priority,
            )
    except Exception as exc:
        logger.warning(
            "Failed to create customer notification for booking %s: %s",
            related_booking_id,
            exc,
        )
        return None


def create_staff_counter_payment_notifications(booking):
    try:
        with transaction.atomic():
            Notification.objects.bulk_create(
                [
                    Notification(
                        user=admin,
                        audience=Notification.Audience.STAFF,
                        notification_type=Notification.NotificationType.BOOKING_PAID,
                        title=f"Counter payment confirmed for booking #{booking.id}",
                        message=f"Counter payment confirmed for booking #{booking.id}",
                        link=f"/admin_panel/adminBookings/?tab=pickups&highlight={booking.id}",
                        related_booking_id=booking.id,
                        icon="fa-cash-register",
                        color="green",
                        priority=0,
                    )
                    for admin in User.objects.filter(is_staff=True)
                ]
            )
            transaction.on_commit(invalidate_notification_cache)
    except Exception as exc:
        logger.warning(
            "Failed to create staff counter payment notifications for booking %s: %s",
            getattr(booking, "id", None),
            exc,
        )
