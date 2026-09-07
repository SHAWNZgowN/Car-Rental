from django.shortcuts import get_object_or_404
from django.urls import reverse

from apps.users.queries.notifications import customer_notifications_queryset


def mark_customer_notification_read_for_user(user, notification_id):
    notification = get_object_or_404(
        customer_notifications_queryset(user),
        id=notification_id,
    )
    notification.mark_as_read()
    return notification.link if notification.link else reverse("booking_list")


def mark_all_customer_notifications_read_for_user(user):
    return customer_notifications_queryset(user, is_read=False).update(is_read=True)


def delete_read_customer_notifications_for_user(user):
    deleted_count, _ = customer_notifications_queryset(user, is_read=True).delete()
    return deleted_count
