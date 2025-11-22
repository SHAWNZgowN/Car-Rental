from django.db import models
from django.contrib.auth.models import User

def user_directory_path(instance, filename):
    """Generate path for user-uploaded images: 'user_<id>/<filename>'"""
    return f"user_{instance.user.id}/{filename}"

class Profile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="profile")
    fb_username = models.CharField(max_length=255, blank=True, null=True)
    phone = models.CharField(max_length=20, blank=True, null=True)
    valid_id_front = models.ImageField(upload_to=user_directory_path, blank=True, null=True)
    valid_id_back = models.ImageField(upload_to=user_directory_path, blank=True, null=True)
    drivers_license_front = models.ImageField(upload_to=user_directory_path, blank=True, null=True)
    drivers_license_back = models.ImageField(upload_to=user_directory_path, blank=True, null=True)
    profile_picture = models.ImageField(upload_to=user_directory_path, blank=True, null=True)
    status = models.CharField(
        max_length=20,
        choices=[('Unverified', 'Unverified'), ('Verified', 'Verified')],
        default='Unverified',
        help_text='User verification status',
    )

    def __str__(self):
        return f"{self.user.username}'s Profile"
