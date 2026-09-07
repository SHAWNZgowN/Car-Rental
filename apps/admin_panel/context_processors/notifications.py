from apps.admin_panel.queries.notifications import (
    customer_unread_notifications_queryset,
    staff_notification_count,
    staff_notifications_queryset,
    todays_staff_pickups_queryset,
    todays_staff_returns_queryset,
)


def notifications(request):
    """
    Context processor for notifications - supports both staff and customers.
    Staff get operational alerts + event notifications.
    Customers get booking-related notifications only.
    """
    if not request.user.is_authenticated:
        return {}

    if request.user.is_staff:
        unread_notifications = staff_notifications_queryset(request.user, is_read=False)
        todays_pickups = todays_staff_pickups_queryset()
        todays_returns = todays_staff_returns_queryset()
        return {
            "unread_notifications": unread_notifications,
            "todays_pickups": todays_pickups,
            "todays_returns": todays_returns,
            "notification_count": staff_notification_count(request.user),
        }

    unread_notifications = customer_unread_notifications_queryset(request.user)
    return {
        "unread_notifications": unread_notifications,
        "notification_count": unread_notifications.count(),
    }
