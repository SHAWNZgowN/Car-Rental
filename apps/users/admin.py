from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.contrib.auth.models import User
from django.db.models import Count, Q
from django.urls import reverse
from django.utils.html import format_html

from .models import Profile


class ProfileInline(admin.StackedInline):
    """Inline profile editing within User admin"""

    model = Profile
    can_delete = False
    verbose_name_plural = "Profile"
    fk_name = "user"

    fieldsets = (
        ("Contact Information", {"fields": ("phone", "fb_username")}),
        (
            "ID Documents",
            {
                "fields": (
                    ("valid_id_front", "valid_id_back"),
                    ("drivers_license_front", "drivers_license_back"),
                ),
                "classes": ("collapse",),
            },
        ),
        ("Profile", {"fields": ("profile_picture", "status")}),
    )


class UserAdmin(BaseUserAdmin):
    """Enhanced User admin with profile integration"""

    inlines = (ProfileInline,)
    list_display = (
        "username",
        "email",
        "full_name_display",
        "verification_badge",
        "booking_stats",
        "date_joined",
        "is_active",
    )
    list_filter = ("is_active", "is_staff", "profile__status", "date_joined")
    search_fields = ("username", "email", "first_name", "last_name", "profile__phone")
    ordering = ("-date_joined",)

    list_per_page = 25

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        return qs.select_related("profile").annotate(
            total_bookings=Count("booking"),
            completed_bookings=Count("booking", filter=Q(booking__status="completed")),
            active_bookings=Count(
                "booking", filter=Q(booking__status__in=["pending", "approved", "paid"])
            ),
        )

    @admin.display(description="Full Name", ordering="first_name")
    def full_name_display(self, obj):
        full_name = obj.get_full_name()
        return (
            full_name
            if full_name
            else format_html('<span style="color: #9ca3af;">—</span>')
        )

    @admin.display(description="Status")
    def verification_badge(self, obj):
        if hasattr(obj, "profile"):
            if obj.profile.status == Profile.Status.VERIFIED:
                return format_html(
                    '<span style="background-color: #10b981; color: white; padding: 3px 10px; '
                    'border-radius: 12px; font-size: 11px; font-weight: bold;">✓ Verified</span>'
                )
            return format_html(
                '<span style="background-color: #f59e0b; color: white; padding: 3px 10px; '
                'border-radius: 12px; font-size: 11px; font-weight: bold;">⏳ Unverified</span>'
            )
        return format_html('<span style="color: #9ca3af;">No Profile</span>')

    @admin.display(description="Bookings")
    def booking_stats(self, obj):
        total = getattr(obj, "total_bookings", 0)
        completed = getattr(obj, "completed_bookings", 0)
        active = getattr(obj, "active_bookings", 0)

        if total == 0:
            return format_html('<span style="color: #9ca3af;">No bookings</span>')

        active_badge = (
            format_html(
                '<span style="background-color: #3b82f6; color: white; padding: 2px 6px; '
                'border-radius: 4px; font-size: 10px; margin-right: 4px;">{} Active</span>',
                active,
            )
            if active > 0
            else ""
        )
        return format_html(
            '<span title="Total: {}, Completed: {}, Active: {}">{}'
            '<span style="color: #6b7280;">{}/{} completed</span></span>',
            total,
            completed,
            active,
            active_badge,
            completed,
            total,
        )


# Unregister the default User admin and register our custom one
admin.site.unregister(User)
admin.site.register(User, UserAdmin)


@admin.register(Profile)
class ProfileAdmin(admin.ModelAdmin):
    """Standalone Profile admin for detailed profile management"""

    list_display = (
        "user_link",
        "phone",
        "status_badge",
        "documents_status",
        "booking_summary",
    )
    list_filter = ("status",)
    search_fields = ("user__username", "user__email", "phone", "fb_username")
    readonly_fields = ("user",)
    list_per_page = 25

    fieldsets = (
        ("User", {"fields": ("user",)}),
        (
            "Contact Information",
            {
                "fields": ("phone", "fb_username"),
                "description": "Customer contact details",
            },
        ),
        (
            "Verification Status",
            {
                "fields": ("status",),
                "description": "Set to Verified after first completed booking",
            },
        ),
        (
            "ID Documents",
            {
                "fields": ("valid_id_front", "valid_id_back"),
                "classes": ("collapse",),
                "description": "Government-issued ID images",
            },
        ),
        (
            "Driver's License",
            {
                "fields": ("drivers_license_front", "drivers_license_back"),
                "classes": ("collapse",),
                "description": "Required for self-drive rentals",
            },
        ),
        ("Profile Picture", {"fields": ("profile_picture",), "classes": ("collapse",)}),
    )

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        return qs.select_related("user").annotate(
            total_bookings=Count("user__booking"),
            completed_bookings=Count(
                "user__booking", filter=Q(user__booking__status="completed")
            ),
        )

    @admin.display(description="User", ordering="user__username")
    def user_link(self, obj):
        url = reverse("admin:auth_user_change", args=[obj.user.id])
        return format_html(
            '<a href="{}" style="font-weight: bold;">{}</a><br>'
            '<small style="color: #6b7280;">{}</small>',
            url,
            obj.user.username,
            obj.user.email,
        )

    @admin.display(description="Status")
    def status_badge(self, obj):
        if obj.status == Profile.Status.VERIFIED:
            return format_html(
                '<span style="background-color: #10b981; color: white; padding: 3px 10px; '
                'border-radius: 12px; font-size: 11px; font-weight: bold;">✓ Verified</span>'
            )
        return format_html(
            '<span style="background-color: #f59e0b; color: white; padding: 3px 10px; '
            'border-radius: 12px; font-size: 11px; font-weight: bold;">⏳ Unverified</span>'
        )

    @admin.display(description="Documents")
    def documents_status(self, obj):
        docs = []
        if obj.valid_id_front and obj.valid_id_back:
            docs.append("✓ ID")
        elif obj.valid_id_front or obj.valid_id_back:
            docs.append("⚠️ ID (partial)")

        if obj.drivers_license_front and obj.drivers_license_back:
            docs.append("✓ License")
        elif obj.drivers_license_front or obj.drivers_license_back:
            docs.append("⚠️ License (partial)")

        if not docs:
            return format_html('<span style="color: #ef4444;">No documents</span>')

        return format_html('<span style="color: #10b981;">{}</span>', " | ".join(docs))

    @admin.display(description="Completed/Total")
    def booking_summary(self, obj):
        total = getattr(obj, "total_bookings", 0)
        completed = getattr(obj, "completed_bookings", 0)

        if total == 0:
            return format_html('<span style="color: #9ca3af;">—</span>')

        return format_html(
            '<span style="font-family: monospace;">{} / {}</span>', completed, total
        )
