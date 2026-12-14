from apps.admin_panel.models import Notification
from apps.bookings.models import Booking
from config.utils.cache import (
    bump_cache_version,
    get_cache_version,
    safe_cache_get,
    safe_cache_set,
)
from config.utils.permissions import is_staff_member

NOTIFICATION_COUNT_TTL = 30
STAFF_VER_KEY = "notif:ver:staff"


def invalidate_notification_cache(user_id=None) -> None:
    if user_id is not None:
        bump_cache_version(f"notif:ver:u:{user_id}")
    else:
        bump_cache_version(STAFF_VER_KEY)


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

    user_ver = get_cache_version(f"notif:ver:u:{request.user.pk}")

    if is_staff_member(request.user):
        staff_ver = get_cache_version(STAFF_VER_KEY)
        count_key = f"notif:staff:{request.user.pk}:v{user_ver}:s{staff_ver}"
        count = safe_cache_get(count_key)
        if count is None:
            count = Notification.objects.staff_notification_count(request.user)
            safe_cache_set(count_key, count, NOTIFICATION_COUNT_TTL)
        return {
            "unread_notifications": Notification.objects.unread_for_staff(request.user),
            "todays_pickups": Booking.objects.scheduled_pickups(),
            "todays_returns": Booking.objects.scheduled_returns(),
            "notification_count": count,
        }

    unread_notifications = Notification.objects.unread_for_customer(request.user)
    count_key = f"notif:cust:{request.user.pk}:v{user_ver}"
    count = safe_cache_get(count_key)
    if count is None:
        count = unread_notifications.count()
        safe_cache_set(count_key, count, NOTIFICATION_COUNT_TTL)
    return {
        "unread_notifications": unread_notifications,
        "notification_count": count,
    }
