from .models import Notification
from bookings.models import Booking
from django.utils import timezone
from django.urls import reverse

def notifications(request):
    if request.user.is_authenticated and request.user.is_staff:
        # Event-based notifications from the Notification model
        unread_notifications = Notification.objects.filter(user=request.user, is_read=False)

        # State-based alerts for today's operations
        today = timezone.localdate()
        active_statuses = [Booking.Status.APPROVED, Booking.Status.PAID]

        todays_pickups = Booking.objects.filter(pickup_date=today, status__in=active_statuses)
        todays_returns = Booking.objects.filter(return_date=today, status__in=active_statuses)

        # Calculate the total count for the badge
        notification_count = unread_notifications.count() + todays_pickups.count() + todays_returns.count()

        return {
            'unread_notifications': unread_notifications,
            'todays_pickups': todays_pickups,
            'todays_returns': todays_returns,
            'notification_count': notification_count,
        }
    return {}
