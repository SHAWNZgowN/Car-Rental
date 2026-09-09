"""
Serializers for the users app.
"""

from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from apps.admin_panel.models import Notification
from apps.users.models import Profile


class ProfileSerializer(serializers.ModelSerializer):
    """Serializer for user profile records."""

    class Meta:
        model = Profile
        fields = [
            "id",
            "user",
            "fb_username",
            "phone",
            "status",
            "profile_picture",
            "valid_id_front",
            "valid_id_back",
            "drivers_license_front",
            "drivers_license_back",
        ]
        read_only_fields = ["id", "status"]


class UserSerializer(serializers.ModelSerializer):
    """Serializer for User records."""

    profile = ProfileSerializer(read_only=True)

    class Meta:
        model = User
        fields = [
            "id",
            "username",
            "email",
            "first_name",
            "last_name",
            "is_staff",
            "is_active",
            "date_joined",
            "profile",
        ]
        read_only_fields = ["id", "is_staff", "is_active", "date_joined"]


class CustomerNotificationSerializer(serializers.ModelSerializer):
    """Serializer for customer notifications."""

    class Meta:
        model = Notification
        fields = [
            "id",
            "notification_type",
            "title",
            "message",
            "link",
            "icon",
            "color",
            "priority",
            "related_booking_id",
            "is_read",
            "read_at",
            "created_at",
        ]
        read_only_fields = [
            "id",
            "notification_type",
            "title",
            "message",
            "link",
            "icon",
            "color",
            "priority",
            "related_booking_id",
            "read_at",
            "created_at",
        ]


class UserRegistrationSerializer(serializers.Serializer):
    """Serializer for user registration validation."""

    email = serializers.EmailField(required=True)
    password = serializers.CharField(write_only=True, required=True, min_length=6)
    confirm_password = serializers.CharField(write_only=True, required=True)

    def validate(self, data):
        if data["password"] != data["confirm_password"]:
            raise serializers.ValidationError("Passwords do not match.")
        if User.objects.filter(username=data["email"]).exists():
            raise serializers.ValidationError("Email already registered.")
        try:
            validate_password(data["password"])
        except DjangoValidationError as exc:
            raise serializers.ValidationError({"password": list(exc.messages)}) from exc
        return data
