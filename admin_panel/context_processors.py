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

        # Combine and format notifications for the template
        notification_list = []

        for notification in unread_notifications:
            notification_list.append({
                'message': notification.message,
                'link': notification.link
            })

        for booking in todays_pickups:
            link = reverse('booking_detail_modal', kwargs={'pk': booking.id})
            notification_list.append({
                'message': f"Pickup for {booking.car.name} today.",
                'link': link
            })

        for booking in todays_returns:
            link = reverse('booking_detail_modal', kwargs={'pk': booking.id})
            notification_list.append({
                'message': f"Return for {booking.car.name} today.",
                'link': link
            })

        return {
            'notification_list': notification_list,
            'notification_count': len(notification_list)
        }
    return {}
