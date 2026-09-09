from django.utils import timezone

from apps.admin_panel.models import Notification
from apps.bookings.models import Booking


def staff_notifications_queryset(user, is_read=None):
    queryset = Notification.objects.filter(
        user=user,
        audience__in=[Notification.Audience.STAFF, Notification.Audience.ALL],
    )
    if is_read is not None:
        queryset = queryset.filter(is_read=is_read)
    return queryset


def customer_unread_notifications_queryset(user):
    return Notification.objects.filter(
        user=user,
        is_read=False,
        audience__in=[Notification.Audience.CUSTOMER, Notification.Audience.ALL],
    )


def todays_staff_pickups_queryset(today=None):
    today = today or timezone.localdate()
    active_statuses = [Booking.Status.APPROVED, Booking.Status.PAID]
    return Booking.objects.filter(pickup_date=today, status__in=active_statuses)


def todays_staff_returns_queryset(today=None):
    today = today or timezone.localdate()
    active_statuses = [Booking.Status.APPROVED, Booking.Status.PAID]
    return Booking.objects.filter(return_date=today, status__in=active_statuses)


def staff_notification_count(user, today=None):
    unread_notifications = staff_notifications_queryset(user, is_read=False)
    todays_pickups = todays_staff_pickups_queryset(today=today)
    todays_returns = todays_staff_returns_queryset(today=today)
    return (
        unread_notifications.count() + todays_pickups.count() + todays_returns.count()
    )
