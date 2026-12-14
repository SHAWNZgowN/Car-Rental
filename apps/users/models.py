import uuid
from pathlib import Path

from django.contrib.auth.models import User
from django.db import models

from apps.users.storage import get_private_document_storage
from apps.users.validators import ALLOWED_IDENTITY_EXTENSIONS


def user_directory_path(instance, filename):
    """Generate path for user-uploaded images: 'user_<id>/<filename>'"""
    return f"user_{instance.user.id}/{filename}"


def identity_document_path(instance, filename):
    """Generate a randomized, non-predictable path for sensitive identity documents."""
    ext = Path(filename or "").suffix.lower()
    if ext not in ALLOWED_IDENTITY_EXTENSIONS:
        ext = ".jpg"
    return f"identity_docs/{uuid.uuid4().hex}{ext}"


class ProfileQuerySet(models.QuerySet):
    """QuerySet for Profile model."""

    def verified(self):
        return self.filter(status=self.model.Status.VERIFIED)

    def unverified(self):
        return self.filter(status=self.model.Status.UNVERIFIED)

    def with_user(self):
        return self.select_related("user")

    def search(self, query):
        if not query:
            return self
        return self.filter(
            models.Q(user__username__icontains=query)
            | models.Q(user__first_name__icontains=query)
            | models.Q(user__last_name__icontains=query)
            | models.Q(user__email__icontains=query)
            | models.Q(phone__icontains=query)
            | models.Q(fb_username__icontains=query)
        )


class Profile(models.Model):
    objects = ProfileQuerySet.as_manager()

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="profile")

    fb_username = models.CharField(max_length=255, blank=True, null=True)
    phone = models.CharField(max_length=20, blank=True, null=True)
    valid_id_front = models.ImageField(
        upload_to=identity_document_path,
        storage=get_private_document_storage,
        blank=True,
        null=True,
    )
    valid_id_back = models.ImageField(
        upload_to=identity_document_path,
        storage=get_private_document_storage,
        blank=True,
        null=True,
    )
    drivers_license_front = models.ImageField(
        upload_to=identity_document_path,
        storage=get_private_document_storage,
        blank=True,
        null=True,
    )
    drivers_license_back = models.ImageField(
        upload_to=identity_document_path,
        storage=get_private_document_storage,
        blank=True,
        null=True,
    )
    profile_picture = models.ImageField(
        upload_to=user_directory_path, blank=True, null=True
    )

    class Status(models.TextChoices):
        UNVERIFIED = "Unverified", "Unverified"
        VERIFIED = "Verified", "Verified"

    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.UNVERIFIED,
        help_text="User verification status",
    )

    def __str__(self):
        return f"{self.user.username}'s Profile"

    def has_completed_booking(self):
        """Check if user has at least one completed booking"""
        from apps.bookings.models import Booking

        return Booking.objects.filter(
            user=self.user, status=Booking.Status.COMPLETED
        ).exists()

    def has_active_rental(self):
        """Return True if user currently has an active rental.

        An active rental is defined as a Booking with status 'paid'
        whose assigned car instance has status 'in_use'.
        """
        from apps.bookings.models import Booking

        return Booking.objects.filter(
            user=self.user, status=Booking.Status.PAID, car_instance__status="in_use"
        ).exists()

    def can_book(self, target_pickup_date=None):
        """
        Check if user can make a new booking.

        Booking Rules:
        1. New users (no bookings yet) can make their first booking freely
        2. Users with existing bookings must meet ALL conditions to book again:
           - Profile must be VERIFIED (completed at least one booking)
           - Must have at least one PAID booking in history
           - Must NOT have any active blocking bookings (PENDING, APPROVED, PENALTY, or currently active PAID)

        Advance Booking Override:
        If target_pickup_date is provided and the user has an active rental (PAID + IN_USE),
        booking is allowed if target_pickup_date is AFTER the active rental's return date.
        This enables customers to book their next car while still driving their current one.

        This ensures:
        - First-time users can book without restrictions
        - Repeat customers must be verified and have paid before
        - Users cannot have multiple active bookings at once (unless advance booking)

        Note: Cancelled and Declined bookings do not count as "history" that triggers verification requirements.
        Users with only cancelled/declined bookings are treated as first-time users.

        Args:
            target_pickup_date: Optional date object for the intended pickup date.
                               If provided, allows advance booking logic.
        """
        from apps.bookings.models import Booking

        # Check if user has any RELEVANT bookings (exclude cancelled/declined)
        # Cancelled and Declined bookings should not count as "history" that triggers verification requirements
        total_bookings = (
            Booking.objects.filter(user=self.user)
            .exclude(status__in=[Booking.Status.CANCELED, Booking.Status.DECLINED])
            .count()
        )

        # If no relevant bookings yet, user can book (first booking)
        if total_bookings == 0:
            return True

        # User has booking history - apply restrictions for repeat bookings

        # Check for active blocking bookings (can't book if they have active bookings)
        has_active_booking = Booking.objects.filter(
            user=self.user,
            status__in=[
                Booking.Status.PENDING,
                Booking.Status.PENDING_CONFIRMATION,
                Booking.Status.APPROVED,
                Booking.Status.PENALTY,
            ],
        ).exists()

        # If they have an active booking, they can't book another
        if has_active_booking:
            return False

        # Special handling for PAID bookings:
        # - If the user has a PAID booking whose assigned car instance is still in 'booked'
        #   status (reserved but not yet picked up), block new bookings.
        # - If the PAID booking's car instance is 'in_use' (customer already driving),
        #   check if this is an advance booking request.
        paid_bookings = Booking.objects.filter(
            user=self.user, status=Booking.Status.PAID
        ).select_related("car_instance")
        for pb in paid_bookings:
            if not pb.car_instance:
                # Paid but no vehicle assigned yet - still an open booking
                return False
            if pb.car_instance:
                instance_status = getattr(pb.car_instance, "status", None)

                if instance_status == "booked":
                    # Reserved but not picked up - block all new bookings
                    return False

                if instance_status == "in_use":
                    # Customer is currently driving - check for advance booking eligibility
                    if target_pickup_date:
                        # Allow if target pickup is AFTER the current rental's return date
                        if target_pickup_date > pb.return_date:
                            continue  # This active rental doesn't block the advance booking
                        else:
                            return False  # Pickup date overlaps with current rental
                    else:
                        # No target date provided, don't block (legacy behavior)
                        continue

        # No active bookings - check if they're verified (completed at least one booking)
        # Users must be verified to make subsequent bookings
        if self.status != self.Status.VERIFIED:
            return False

        # All conditions met: verified user with no active bookings
        return True
