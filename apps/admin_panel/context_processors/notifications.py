from apps.admin_panel.models import Notification
from apps.bookings.models import Booking
from config.utils.permissions import is_staff_member


def notifications(request):
    """
    Context processor for notifications - supports both staff and customers.
    Short-circuits on HTMX partial requests to avoid redundant DB queries.
    """
    if (
        getattr(request, "htmx", False)
        or request.headers.get("HX-Request") == "true"
        or not request.user.is_authenticated
    ):
        return {}

    if is_staff_member(request.user):
        unread_notifications = Notification.objects.unread_for_staff(request.user)
        todays_pickups = Booking.objects.scheduled_pickups()
        todays_returns = Booking.objects.scheduled_returns()
        return {
            "unread_notifications": unread_notifications,
            "todays_pickups": todays_pickups,
            "todays_returns": todays_returns,
            "notification_count": Notification.objects.staff_notification_count(
                request.user
            ),
        }

    unread_notifications = Notification.objects.unread_for_customer(request.user)
    return {
        "unread_notifications": unread_notifications,
        "notification_count": unread_notifications.count(),
    }
