from apps.admin_panel.models import Notification


def customer_notifications_queryset(user, is_read=None):
    queryset = Notification.objects.filter(
        user=user,
        audience__in=[Notification.Audience.CUSTOMER, Notification.Audience.ALL],
    )
    if is_read is not None:
        queryset = queryset.filter(is_read=is_read)
    return queryset


def recent_customer_notifications(user, limit=20):
    return (
        customer_notifications_queryset(user)
        .select_related("user")
        .order_by("-created_at")[:limit]
    )


def customer_notification_count(user, is_read=None):
    return customer_notifications_queryset(user, is_read=is_read).count()
