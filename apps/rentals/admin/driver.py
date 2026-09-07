from django.contrib import admin
from django.utils.html import format_html

from apps.rentals.models import Driver


@admin.register(Driver)
class DriverAdmin(admin.ModelAdmin):
    """Enhanced Driver Pool management"""

    list_display = (
        'driver_display',
        'phone_display',
        'status_badge',
        'documents_status',
        'current_assignment',
        'time_info',
    )
    list_filter = ('status',)
    search_fields = ('first_name', 'last_name', 'phone_number')
    ordering = ('last_name', 'first_name')
    list_per_page = 20

    fieldsets = (
        (
            'Personal Information',
            {'fields': (('first_name', 'last_name'), 'phone_number')},
        ),
        (
            'License Documents',
            {
                'fields': (('license_front', 'license_back'),),
                'description': "Upload front and back images of driver's license",
            },
        ),
        (
            'Availability',
            {
                'fields': ('status',),
                'description': 'Set availability status for booking assignments',
            },
        ),
        (
            'Timestamps',
            {
                'fields': ('created_at', 'updated_at'),
                'classes': ('collapse',),
            },
        ),
    )

    readonly_fields = ('created_at', 'updated_at')

    actions = ['mark_available', 'mark_unavailable']

    def driver_display(self, obj):
        initials = (
            f"{obj.first_name[0]}{obj.last_name[0]}".upper()
            if obj.first_name and obj.last_name
            else "??"
        )
        return format_html(
            '<div style="display: flex; align-items: center;">'
            '<span style="background: #6366f1; color: white; width: 36px; height: 36px; '
            'border-radius: 50%; display: inline-flex; align-items: center; justify-content: center; '
            'font-weight: bold; margin-right: 10px;">{}</span>'
            '<span style="font-weight: 500;">{}</span>'
            '</div>',
            initials,
            obj.full_name,
        )

    driver_display.short_description = 'Driver'
    driver_display.admin_order_field = 'last_name'

    def phone_display(self, obj):
        return format_html(
            '<span style="font-family: monospace;">📱 {}</span>',
            obj.phone_number,
        )

    phone_display.short_description = 'Phone'

    def status_badge(self, obj):
        if obj.status == Driver.Status.AVAILABLE:
            return format_html(
                '<span style="background-color: #10b981; color: white; padding: 4px 12px; '
                'border-radius: 12px; font-size: 11px; font-weight: bold;">✓ Available</span>'
            )
        return format_html(
            '<span style="background-color: #ef4444; color: white; padding: 4px 12px; '
            'border-radius: 12px; font-size: 11px; font-weight: bold;">✕ Unavailable</span>'
        )

    status_badge.short_description = 'Status'

    def documents_status(self, obj):
        if obj.license_front and obj.license_back:
            return format_html('<span style="color: #10b981;">✓ Complete</span>')
        elif obj.license_front or obj.license_back:
            return format_html('<span style="color: #f59e0b;">⚠️ Partial</span>')
        return format_html('<span style="color: #ef4444;">✕ Missing</span>')

    documents_status.short_description = 'Documents'

    def current_assignment(self, obj):
        from apps.bookings.models import Booking

        active_booking = (
            Booking.objects.filter(
                driver=obj, status__in=[Booking.Status.APPROVED, Booking.Status.PAID]
            )
            .select_related('user', 'car')
            .first()
        )

        if active_booking:
            return format_html(
                '<a href="/admin/bookings/booking/{}/change/">'
                'Booking #{}</a><br>'
                '<small style="color: #6b7280;">{} → {}</small>',
                active_booking.id,
                active_booking.id,
                active_booking.pickup_date.strftime('%b %d'),
                active_booking.return_date.strftime('%b %d'),
            )
        return format_html('<span style="color: #9ca3af;">No assignment</span>')

    current_assignment.short_description = 'Current Booking'

    def time_info(self, obj):
        return format_html(
            '<small style="color: #6b7280;">'
            'Added: {}<br>'
            'Updated: {}</small>',
            obj.created_at.strftime('%b %d, %Y'),
            obj.updated_at.strftime('%b %d, %Y'),
        )

    time_info.short_description = 'Dates'

    @admin.action(description='Mark as available')
    def mark_available(self, request, queryset):
        count = queryset.update(status=Driver.Status.AVAILABLE)
        self.message_user(request, f'{count} driver(s) marked as available.')

    @admin.action(description='Mark as unavailable')
    def mark_unavailable(self, request, queryset):
        count = queryset.update(status=Driver.Status.UNAVAILABLE)
        self.message_user(request, f'{count} driver(s) marked as unavailable.')
