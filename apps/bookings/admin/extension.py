from django.contrib import admin
from django.utils import timezone
from django.utils.html import format_html

from apps.bookings.models import BookingExtension


@admin.register(BookingExtension)
class BookingExtensionAdmin(admin.ModelAdmin):
    """Enhanced Booking Extension management"""
    
    list_display = (
        'extension_id_display',
        'booking_link', 
        'customer_display',
        'extension_period', 
        'days_badge',
        'total_display',
        'status_badge',
        'reservation_indicator',
        'time_ago'
    )
    list_filter = (
        'status', 
        ('created_at', admin.DateFieldListFilter),
    )
    search_fields = (
        'booking__id', 
        'booking__user__username', 
        'booking__user__email',
        'booking__guest_name',
        'payment_intent_id',
        'receipt_number'
    )
    readonly_fields = (
        'booking',
        'previous_return_date',
        'new_return_date', 
        'number_of_days',
        'subtotal',
        'driver_fee',
        'convenience_fee',
        'total',
        'receipt_number',
        'created_at',
        'updated_at',
        'reservation_status_display'
    )
    ordering = ('-created_at',)
    list_per_page = 25
    date_hierarchy = 'created_at'
    
    fieldsets = (
        ('Booking Information', {
            'fields': ('booking', 'status')
        }),
        ('Extension Period', {
            'fields': (
                ('previous_return_date', 'new_return_date'),
                'number_of_days'
            )
        }),
        ('Financial Details', {
            'fields': (
                ('subtotal', 'driver_fee'),
                ('convenience_fee', 'total')
            )
        }),
        ('Payment Information', {
            'fields': ('payment_intent_id', 'receipt_number'),
            'classes': ('collapse',)
        }),
        ('Reservation Details', {
            'fields': ('reserved_until', 'reservation_status_display'),
            'classes': ('collapse',)
        }),
        ('Timestamps', {
            'fields': ('created_at', 'updated_at'),
            'classes': ('collapse',)
        })
    )
    
    def get_queryset(self, request):
        qs = super().get_queryset(request)
        return qs.select_related('booking', 'booking__user', 'booking__car')
    
    def extension_id_display(self, obj):
        return format_html(
            '<span style="font-family: monospace; font-weight: bold; '
            'background: #fef3c7; padding: 4px 8px; border-radius: 4px;">EXT-{}</span>',
            obj.id
        )
    extension_id_display.short_description = 'ID'
    extension_id_display.admin_order_field = 'id'
    
    def booking_link(self, obj):
        if obj.booking:
            return format_html(
                '<a href="/admin/bookings/booking/{}/change/" '
                'style="font-weight: 500;">Booking #{}</a>',
                obj.booking.id, obj.booking.id
            )
        return '—'
    booking_link.short_description = 'Booking'
    
    def customer_display(self, obj):
        if obj.booking and obj.booking.user:
            user = obj.booking.user
            name = user.get_full_name() or user.username
            return format_html(
                '<a href="/admin/auth/user/{}/change/">{}</a>',
                user.id, name
            )
        elif obj.booking and obj.booking.guest_name:
            return format_html(
                '<span>{} (Walk-in)</span>',
                obj.booking.guest_name
            )
        return '—'
    customer_display.short_description = 'Customer'
    
    def extension_period(self, obj):
        return format_html(
            '<span style="font-family: monospace;">{} → {}</span>',
            obj.previous_return_date.strftime('%b %d'),
            obj.new_return_date.strftime('%b %d')
        )
    extension_period.short_description = 'Period'
    
    def days_badge(self, obj):
        return format_html(
            '<span style="background: #dbeafe; color: #1e40af; padding: 2px 8px; '
            'border-radius: 10px; font-size: 11px; font-weight: 500;">+{} days</span>',
            obj.number_of_days
        )
    days_badge.short_description = 'Days'
    
    def total_display(self, obj):
        total_formatted = '{:,.2f}'.format(obj.total)
        return format_html(
            '<span style="font-family: monospace; font-weight: bold;">₱{}</span>',
            total_formatted
        )
    total_display.short_description = 'Total'
    total_display.admin_order_field = 'total'
    
    def status_badge(self, obj):
        colors = {
            'pending': ('#f59e0b', '⏳'),
            'reserved': ('#3b82f6', '🔒'),
            'paid': ('#10b981', '✓'),
            'failed': ('#ef4444', '✕'),
            'cancelled': ('#6b7280', '✕')
        }
        color, icon = colors.get(obj.status, ('#6b7280', ''))
        return format_html(
            '<span style="background-color: {}; color: white; padding: 3px 10px; '
            'border-radius: 12px; font-weight: bold; font-size: 11px;">{} {}</span>',
            color, icon, obj.get_status_display().upper()
        )
    status_badge.short_description = 'Status'
    
    def reservation_indicator(self, obj):
        if obj.status == BookingExtension.Status.RESERVED:
            if obj.is_reservation_expired():
                return format_html(
                    '<span style="color: #ef4444; font-weight: bold;">⚠️ Expired</span>'
                )
            remaining = obj.reserved_until - timezone.now()
            minutes = int(remaining.total_seconds() / 60)
            return format_html(
                '<span style="color: #10b981;">⏱️ {}m left</span>',
                minutes
            )
        return format_html('<span style="color: #9ca3af;">—</span>')
    reservation_indicator.short_description = 'Reservation'
    
    def reservation_status_display(self, obj):
        if obj.status == BookingExtension.Status.RESERVED:
            if obj.is_reservation_expired():
                return format_html(
                    '<div style="background: #fef2f2; padding: 8px; border-radius: 6px;">'
                    '<span style="color: #dc2626; font-weight: bold;">⚠️ RESERVATION EXPIRED</span>'
                    '</div>'
                )
            remaining = obj.reserved_until - timezone.now()
            minutes = int(remaining.total_seconds() / 60)
            return format_html(
                '<div style="background: #ecfdf5; padding: 8px; border-radius: 6px;">'
                '<span style="color: #059669;">✓ Active — {} minutes remaining</span>'
                '</div>',
                minutes
            )
        return '—'
    reservation_status_display.short_description = 'Reservation Status'
    
    def time_ago(self, obj):
        now = timezone.now()
        diff = now - obj.created_at
        
        if diff.days > 7:
            return obj.created_at.strftime('%b %d')
        elif diff.days > 0:
            return f'{diff.days}d ago'
        elif diff.seconds > 3600:
            return f'{diff.seconds // 3600}h ago'
        elif diff.seconds > 60:
            return f'{diff.seconds // 60}m ago'
        return 'Just now'
    time_ago.short_description = 'Created'
    time_ago.admin_order_field = 'created_at'
    
    def has_add_permission(self, request):
        return False
