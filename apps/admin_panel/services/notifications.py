from django.contrib.auth.models import User
from django.shortcuts import get_object_or_404

from apps.admin_panel.models import Notification
from apps.admin_panel.queries.notifications import staff_notifications_queryset


def mark_staff_notification_read(user, notification_id):
    notification = get_object_or_404(
        staff_notifications_queryset(user), id=notification_id
    )
    notification.mark_as_read()
    return notification.link if notification.link else "/admin_panel/adminBookings/"


def mark_all_staff_notifications_read(user):
    return staff_notifications_queryset(user, is_read=False).update(is_read=True)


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
        return Notification.objects.create(
            user=user,
            audience=Notification.Audience.CUSTOMER,
            notification_type=getattr(Notification.NotificationType, notification_type),
            title=title,
            message=message,
            link=link,
            related_booking_id=related_booking_id,
            icon=icon,
            color=color,
            priority=priority,
        )
    except Exception:
        return None


def create_staff_counter_payment_notifications(booking):
    admins = User.objects.filter(is_staff=True)
    for admin in admins:
        Notification.objects.create(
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
