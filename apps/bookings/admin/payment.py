from django.contrib import admin
from django.utils.html import format_html

from apps.bookings.models import Payment


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    """Enhanced Payment admin with financial tracking"""
    
    list_display = (
        'payment_id_display',
        'booking_link',
        'customer_display',
        'amount_display',
        'status_badge',
        'payment_method_display',
        'time_display'
    )
    list_filter = (
        'status', 
        ('created_at', admin.DateFieldListFilter),
    )
    search_fields = (
        'payment_intent_id', 
        'booking__user__username',
        'booking__user__email',
        'booking__guest_name',
    )
    readonly_fields = (
        'booking',
        'payment_intent_id',
        'created_at',
        'updated_at'
    )
    ordering = ('-created_at',)
    list_per_page = 30
    date_hierarchy = 'created_at'
    
    fieldsets = (
        ('Payment Information', {
            'fields': ('booking', 'amount', 'status')
        }),
        ('Payment Details', {
            'fields': ('payment_intent_id',),
            'classes': ('collapse',)
        }),
        ('Timestamps', {
            'fields': ('created_at', 'updated_at'),
            'classes': ('collapse',)
        }),
    )
    
    def get_queryset(self, request):
        qs = super().get_queryset(request)
        return qs.select_related('booking', 'booking__user', 'booking__car')
    
    def payment_id_display(self, obj):
        return format_html(
            '<span style="font-family: monospace; font-size: 11px;">{}</span>',
            obj.payment_intent_id[:20] + '...' if obj.payment_intent_id and len(obj.payment_intent_id) > 20 else (obj.payment_intent_id or '—')
        )
    payment_id_display.short_description = 'Payment ID'
    
    def booking_link(self, obj):
        return format_html(
            '<a href="/admin/bookings/booking/{}/change/" style="font-weight: bold;">Booking #{}</a>',
            obj.booking.id, obj.booking.id
        )
    booking_link.short_description = 'Booking'
    
    def customer_display(self, obj):
        if obj.booking and obj.booking.user:
            return format_html(
                '<a href="/admin/auth/user/{}/change/">{}</a>',
                obj.booking.user.id, 
                obj.booking.user.get_full_name() or obj.booking.user.username
            )
        elif obj.booking:
            return format_html(
                '<span>{} (Walk-in)</span>',
                obj.booking.guest_name
            )
        return '—'
    customer_display.short_description = 'Customer'
    
    def amount_display(self, obj):
        amount_formatted = '{:,.2f}'.format(obj.amount)
        return format_html(
            '<span style="font-family: monospace; font-weight: bold; font-size: 14px;">₱{}</span>',
            amount_formatted
        )
    amount_display.short_description = 'Amount'
    amount_display.admin_order_field = 'amount'
    
    def status_badge(self, obj):
        colors = {
            'pending': '#f59e0b',
            'processing': '#3b82f6',
            'succeeded': '#10b981',
            'failed': '#ef4444',
        }
        color = colors.get(obj.status, '#6b7280')
        icon = '✓' if obj.status == 'succeeded' else ('✕' if obj.status == 'failed' else '⏳')
        
        return format_html(
            '<span style="background-color: {}; color: white; padding: 3px 10px; '
            'border-radius: 12px; font-size: 11px; font-weight: bold;">{} {}</span>',
            color, icon, obj.get_status_display().upper()
        )
    status_badge.short_description = 'Status'
    
    def payment_method_display(self, obj):
        return format_html(
            '<span style="color: #6b7280;">💳 Online</span>'
        )
    payment_method_display.short_description = 'Method'
    
    def time_display(self, obj):
        return format_html(
            '<span style="color: #6b7280;">{}</span>',
            obj.created_at.strftime('%b %d, %Y %H:%M')
        )
    time_display.short_description = 'Date'
    time_display.admin_order_field = 'created_at'
