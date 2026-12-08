"""
Serializers for the users app.
"""

from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.urls import reverse
from rest_framework import serializers

from apps.admin_panel.models import Notification
from apps.users.models import Profile
from apps.users.services import email_is_registered, normalize_email


class ProfileSerializer(serializers.ModelSerializer):
    """Serializer for user profile records."""

    valid_id_front = serializers.SerializerMethodField()
    valid_id_back = serializers.SerializerMethodField()
    drivers_license_front = serializers.SerializerMethodField()
    drivers_license_back = serializers.SerializerMethodField()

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

    def _document_url(self, obj, field_name: str) -> str | None:
        if not getattr(obj, field_name):
            return None
        return reverse("identity_document", args=[obj.id, field_name])

    def get_valid_id_front(self, obj):
        return self._document_url(obj, "valid_id_front")

    def get_valid_id_back(self, obj):
        return self._document_url(obj, "valid_id_back")

    def get_drivers_license_front(self, obj):
        return self._document_url(obj, "drivers_license_front")

    def get_drivers_license_back(self, obj):
        return self._document_url(obj, "drivers_license_back")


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
        data["email"] = normalize_email(data["email"])
        if data["password"] != data["confirm_password"]:
            raise serializers.ValidationError("Passwords do not match.")
        if email_is_registered(data["email"]):
            raise serializers.ValidationError("Email already registered.")
        try:
            validate_password(
                data["password"],
                user=User(username=data["email"], email=data["email"]),
            )
        except DjangoValidationError as exc:
            raise serializers.ValidationError({"password": list(exc.messages)}) from exc
        return data
