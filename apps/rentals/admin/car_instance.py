from django.contrib import admin
from django.utils.html import format_html

from apps.rentals.models import CarInstance


@admin.register(CarInstance)
class CarInstanceAdmin(admin.ModelAdmin):
    """Enhanced CarInstance management for individual vehicles"""

    list_display = (
        "plate_display",
        "car_type_display",
        "status_badge",
        "mileage_display",
        "current_booking_display",
        "last_updated",
    )
    list_filter = ("status", "car__brand", "car__category")
    search_fields = ("plate_number", "car__name", "car__brand")
    ordering = ("car__brand", "car__name", "plate_number")
    list_per_page = 25
    autocomplete_fields = ["car"]

    fieldsets = (
        ("Vehicle Identity", {"fields": ("car", "plate_number")}),
        ("Status & Mileage", {"fields": (("status", "mileage"),)}),
        (
            "Timestamps",
            {
                "fields": ("created_at", "updated_at"),
                "classes": ("collapse",),
            },
        ),
    )

    readonly_fields = ("created_at", "updated_at")

    actions = ["mark_available", "mark_maintenance"]

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        return qs.select_related("car").prefetch_related("bookings__user")

    @admin.display(description="Plate Number", ordering="plate_number")
    def plate_display(self, obj):
        return format_html(
            '<span style="font-family: monospace; font-weight: bold; '
            'background: #f3f4f6; padding: 4px 8px; border-radius: 4px;">{}</span>',
            obj.plate_number,
        )

    @admin.display(description="Car Type", ordering="car__name")
    def car_type_display(self, obj):
        image_html = ""
        if obj.car.image:
            image_html = format_html(
                '<img src="{}" style="width: 40px; height: 28px; object-fit: cover; '
                'border-radius: 3px; margin-right: 8px; vertical-align: middle;">',
                obj.car.image.url,
            )
        return format_html(
            '{}<a href="/admin/rentals/car/{}/change/">{} {}</a>',
            image_html,
            obj.car.id,
            obj.car.brand.title(),
            obj.car.name,
        )

    @admin.display(description="Status", ordering="status")
    def status_badge(self, obj):
        colors = {
            "available": ("#10b981", "✓"),
            "booked": ("#f59e0b", "📅"),
            "in_use": ("#3b82f6", "🚗"),
            "maintenance": ("#ef4444", "🔧"),
        }
        color, icon = colors.get(obj.status, ("#6b7280", ""))

        return format_html(
            '<span style="background-color: {}; color: white; padding: 4px 12px; '
            'border-radius: 12px; font-size: 11px; font-weight: bold;">{} {}</span>',
            color,
            icon,
            obj.get_status_display(),
        )

    @admin.display(description="Mileage", ordering="mileage")
    def mileage_display(self, obj):
        mileage_formatted = f"{obj.mileage:,}"
        return format_html(
            '<span style="font-family: monospace;">{} km</span>',
            mileage_formatted,
        )

    @admin.display(description="Active Booking")
    def current_booking_display(self, obj):
        booking = (
            obj.bookings.filter(status__in=["approved", "paid"])
            .select_related("user")
            .first()
        )

        if booking:
            if booking.user:
                name = booking.user.get_full_name() or booking.user.username
            else:
                name = (
                    getattr(booking, "guest_name", "Walk-in Guest") or "Walk-in Guest"
                )

            return format_html(
                '<a href="/admin/bookings/booking/{}/change/" '
                'style="font-weight: 500;">#{}</a><br>'
                '<small style="color: #6b7280;">{}</small>',
                booking.id,
                booking.id,
                name,
            )
        return format_html('<span style="color: #9ca3af;">—</span>')

    @admin.display(description="Updated", ordering="updated_at")
    def last_updated(self, obj):
        return format_html(
            '<span style="color: #6b7280; font-size: 12px;">{}</span>',
            obj.updated_at.strftime("%b %d, %H:%M"),
        )

    @admin.action(description="Mark as available")
    def mark_available(self, request, queryset):
        count = queryset.update(status="available")
        self.message_user(request, f"{count} instance(s) marked as available.")

    @admin.action(description="Mark for maintenance")
    def mark_maintenance(self, request, queryset):
        count = queryset.update(status="maintenance")
        self.message_user(request, f"{count} instance(s) marked for maintenance.")
