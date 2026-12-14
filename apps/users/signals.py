from django.contrib.auth.models import User
from django.db.models.signals import post_save
from django.dispatch import receiver

from apps.users.models import Profile


@receiver(post_save, sender=User)
def create_user_profile(sender, instance, created, **kwargs):
    """
    Automatically create a Profile when a new User is created.
    This ensures every user has a profile with default UNVERIFIED status.
    """
    if created:
        Profile.objects.create(user=instance)


@receiver(post_save, sender=User)
def save_user_profile(sender, instance, created=False, update_fields=None, **kwargs):
    """
    Ensure legacy users without a profile get one, without re-saving Profile on every login.
    """
    if created:
        return
    if update_fields is not None and set(update_fields) <= {"last_login"}:
        return
    if not hasattr(instance, "profile"):
        Profile.objects.get_or_create(user=instance)
