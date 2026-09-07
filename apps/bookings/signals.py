from django.db.models.signals import post_save, pre_save
from django.dispatch import receiver
from apps.bookings.models import Booking
from apps.users.models import Profile


@receiver(pre_save, sender=Booking)
def track_booking_status_change(sender, instance, **kwargs):
    """
    Track the previous status of the booking before it's saved.
    This allows us to detect status changes in the post_save signal.
    """
    if instance.pk:
        try:
            # Get the old instance from the database
            old_instance = Booking.objects.get(pk=instance.pk)
            instance._previous_status = old_instance.status
        except Booking.DoesNotExist:
            instance._previous_status = None
    else:
        instance._previous_status = None


@receiver(post_save, sender=Booking)
def auto_verify_user_on_first_completed_booking(sender, instance, created, **kwargs):
    """
    Automatically verify user profile when they complete their first booking.
    When a booking status changes to COMPLETED, check if:
    1. User profile is currently UNVERIFIED
    2. This is their first COMPLETED booking
    If both conditions are met, update profile status to VERIFIED.
    """
    # Get previous status (set by pre_save signal)
    previous_status = getattr(instance, '_previous_status', None)
    
    # Only proceed if status just changed to COMPLETED
    # Compare as strings to handle both enum and string comparisons
    current_status = str(instance.status)
    
    if current_status != 'completed':
        return
    
    # Don't trigger if it was already completed (avoid re-saves)
    if previous_status and str(previous_status) == 'completed':
        return
    
    # Get the user's profile
    if not instance.user:
        return
        
    try:
        profile = instance.user.profile
    except Profile.DoesNotExist:
        return
    
    # Only verify if currently unverified
    if profile.status != Profile.Status.UNVERIFIED:
        return
    
    # Check if this is their first completed booking
    completed_bookings_count = Booking.objects.filter(
        user=instance.user,
        status=Booking.Status.COMPLETED
    ).count()
    
    # If this is the first completed booking, verify the user
    if completed_bookings_count == 1:
        profile.status = Profile.Status.VERIFIED
        profile.save(update_fields=['status'])
