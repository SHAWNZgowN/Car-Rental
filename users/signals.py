from django.db.models.signals import post_save
from django.dispatch import receiver
from django.contrib.auth.models import User
from allauth.socialaccount.signals import pre_social_login
from allauth.socialaccount.models import SocialAccount
from .models import Profile
import requests
from django.core.files.base import ContentFile


@receiver(post_save, sender=User)
def create_user_profile(sender, instance, created, **kwargs):
    """Create a Profile when a new User is created."""
    if created:
        Profile.objects.get_or_create(user=instance)


@receiver(post_save, sender=User)
def save_user_profile(sender, instance, **kwargs):
    """Ensure the Profile is saved when the User is saved."""
    if hasattr(instance, 'profile'):
        instance.profile.save()


@receiver(pre_social_login)
def save_profile_picture_from_google(sender, request, sociallogin, **kwargs):
    """
    Extract and save the Google profile picture when a user signs in via Google OAuth.
    """
    # Only process Google logins
    if sociallogin.account.provider != 'google':
        return
    
    # Get the extra data from the Google account
    extra_data = sociallogin.account.extra_data
    picture_url = extra_data.get('picture')
    
    if not picture_url:
        return
    
    # Get or create the user (sociallogin.user might not be saved yet)
    user = sociallogin.user
    
    # Check if user already has a profile and profile picture
    try:
        profile = user.profile
        # Only update if no profile picture exists
        if profile.profile_picture:
            return
    except Profile.DoesNotExist:
        # Profile will be created by post_save signal
        pass
    except AttributeError:
        # User not saved yet, will handle after save
        pass
    
    # Download the profile picture
    try:
        response = requests.get(picture_url, timeout=5)
        if response.status_code == 200:
            # Store the image URL temporarily to use after user is saved
            if not hasattr(sociallogin, '_profile_picture_data'):
                sociallogin._profile_picture_data = response.content
    except Exception as e:
        print(f"Error downloading profile picture: {e}")


@receiver(post_save, sender=SocialAccount)
def update_profile_picture_after_social_login(sender, instance, created, **kwargs):
    """
    Update the profile picture after the SocialAccount is saved.
    This handles the case where the user is created via social login.
    """
    if instance.provider != 'google':
        return
    
    user = instance.user
    
    # Get or create profile
    profile, _ = Profile.objects.get_or_create(user=user)
    
    # Only update if no profile picture exists
    if profile.profile_picture:
        return
    
    # Get the picture URL from extra_data
    picture_url = instance.extra_data.get('picture')
    
    if picture_url:
        try:
            response = requests.get(picture_url, timeout=5)
            if response.status_code == 200:
                # Save the image to the profile
                filename = f"google_profile_{user.id}.jpg"
                profile.profile_picture.save(
                    filename,
                    ContentFile(response.content),
                    save=True
                )
        except Exception as e:
            print(f"Error saving profile picture: {e}")


@receiver(post_save, sender='bookings.Booking')
def auto_verify_user_on_completion(sender, instance, **kwargs):
    """
    Automatically verify user profile when they get their first completed booking.
    This gives users verified status after completing their first rental.
    """
    from bookings.models import Booking
    
    # Only process if booking just became completed
    if instance.status == Booking.Status.COMPLETED:
        profile = instance.user.profile
        
        # Only verify if currently unverified and has at least one completed booking
        if profile.status == profile.Status.UNVERIFIED and profile.has_completed_booking():
            profile.status = profile.Status.VERIFIED
            profile.save(update_fields=['status'])
            
            # Optional: Log the verification for tracking
            import logging
            logger = logging.getLogger(__name__)
            logger.info(f"User {instance.user.username} auto-verified after booking #{instance.id} completion")

