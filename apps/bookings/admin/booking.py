from django.contrib import admin
from django.utils import timezone
from django.utils.html import format_html, format_html_join

from apps.bookings.models import Booking
from .actions import approve_bookings, cancel_bookings, export_selected, mark_as_completed


@admin.register(Booking)
class BookingAdmin(admin.ModelAdmin):
    """Enhanced Booking admin with comprehensive management features"""
    
    list_display = (
        'booking_id_display',
        'customer_display',
        'car_display',
        'date_range_display',
        'driver_indicator',
        'financial_summary',
        'status_badge',
        'action_date_display'
    )
    list_filter = (
        'status',
        'with_driver',
        'payment_method',
        ('pickup_date', admin.DateFieldListFilter),
        'car__brand',
        'car__category',
        'pickup_location',
    )
    search_fields = (
        'id',
        'user__username',
        'user__email',
        'user__first_name',
        'user__last_name',
        'car__name',
        'car__brand',
        'car_instance__plate_number',
        'guest_name',
        'guest_contact',
        'guest_license_number',
    )
    readonly_fields = (
        'id',
        'total_price', 
        'grand_total',
        'convenience_fee',
        'driver_fee',
        'created_at',
        'updated_at',
        'decline_info_display',
    )
    ordering = ('-created_at',)
    list_per_page = 25
    date_hierarchy = 'pickup_date'
    autocomplete_fields = ['user', 'car', 'car_instance', 'driver', 'pickup_location']
    
    fieldsets = (
        ('Booking Details', {
            'fields': ('id', 'user', 'car', 'car_instance', 'status')
        }),
        ('Schedule', {
            'fields': (
                ('pickup_date', 'pickup_time'),
                'return_date',
                'pickup_location',
                'number_of_days'
            )
        }),
        ('Driver Service', {
            'fields': ('with_driver', 'driver'),
            'description': 'Driver assignment and fees'
        }),
        ('Financial Details', {
            'fields': (
                'daily_rate',
                'total_price',
                'driver_fee',
                'convenience_fee',
                'grand_total',
                'payment_method'
            ),
            'classes': ('collapse',)
        }),
        ('Penalty Information', {
            'fields': ('penalty_status', 'penalty_amount'),
            'classes': ('collapse',)
        }),
        ('Decline Information', {
            'fields': ('decline_info_display',),
            'classes': ('collapse',),
            'description': 'Details about booking decline'
        }),
        ('System Info', {
            'fields': ('is_active', 'created_at', 'updated_at'),
            'classes': ('collapse',)
        }),
    )
    
    actions = [
        'approve_bookings',
        'mark_as_completed',
        'cancel_bookings',
        'export_selected'
    ]

    approve_bookings = approve_bookings
    mark_as_completed = mark_as_completed
    cancel_bookings = cancel_bookings
    export_selected = export_selected
    
    def get_queryset(self, request):
        qs = super().get_queryset(request)
        return qs.select_related(
            'user', 'user__profile', 'car', 'car_instance', 'driver', 'pickup_location', 'payment'
        ).prefetch_related('penalties')
    
    def booking_id_display(self, obj):
        return format_html(
            '<span style="font-family: monospace; font-weight: bold; '
            'background: #f3f4f6; padding: 4px 8px; border-radius: 4px;">#{}</span>',
            obj.id
        )
    booking_id_display.short_description = 'ID'
    booking_id_display.admin_order_field = 'id'
    
    def customer_display(self, obj):
        if obj.user:
            full_name = obj.user.get_full_name() or obj.user.username
            verification = ''
            if hasattr(obj.user, 'profile'):
                if obj.user.profile.status == 'Verified':
                    verification = ' <span style="color: #10b981;">✓</span>'
            
            return format_html(
                '<a href="/admin/auth/user/{}/change/" style="font-weight: 500;">{}</a>{}<br>'
                '<small style="color: #6b7280;">{}</small>',
                obj.user.id, full_name, verification, obj.user.email
            )
        else:
            return format_html(
                '<span style="font-weight: 500;">{}</span> '
                '<span style="background: #e5e7eb; color: #374151; padding: 2px 6px; border-radius: 4px; font-size: 10px;">Guest</span><br>'
                '<small style="color: #6b7280;">{}</small>',
                obj.guest_name, obj.guest_contact or 'No contact'
            )
    customer_display.short_description = 'Customer'
    customer_display.admin_order_field = 'user__username'
    
    def car_display(self, obj):
        plate = ''
        if obj.car_instance:
            plate = f'<br><small style="color: #6b7280; font-family: monospace;">{obj.car_instance.plate_number}</small>'
        
        return format_html(
            '<a href="/admin/rentals/car/{}/change/">{} {}</a>{}',
            obj.car.id, obj.car.brand.title(), obj.car.name, plate
        )
    car_display.short_description = 'Vehicle'
    car_display.admin_order_field = 'car__name'
    
    def date_range_display(self, obj):
        today = timezone.now().date()
        pickup = obj.pickup_date
        return_date = obj.return_date
        
        if pickup == today:
            indicator = '🔔 Today'
            color = '#f59e0b'
        elif pickup > today:
            days_until = (pickup - today).days
            indicator = f'In {days_until}d'
            color = '#3b82f6'
        elif return_date >= today:
            indicator = '🚗 Active'
            color = '#10b981'
        else:
            indicator = 'Past'
            color = '#9ca3af'
        
        return format_html(
            '<span style="font-family: monospace;">'
            '{} → {}</span><br>'
            '<small style="color: {};">{} ({} days)</small>',
            pickup.strftime('%b %d'),
            return_date.strftime('%b %d'),
            color, indicator, obj.number_of_days
        )
    date_range_display.short_description = 'Period'
    date_range_display.admin_order_field = 'pickup_date'
    
    def driver_indicator(self, obj):
        if obj.with_driver:
            driver_name = obj.driver.full_name if obj.driver else 'Unassigned'
            return format_html(
                '<span style="color: #8b5cf6;">🚘 {}</span>',
                driver_name
            )
        return format_html('<span style="color: #9ca3af;">Self-drive</span>')
    driver_indicator.short_description = 'Driver'
    
    def financial_summary(self, obj):
        penalty_html = ''
        if obj.penalty_amount > 0:
            penalty_formatted = '{:,.2f}'.format(obj.penalty_amount)
            penalty_html = format_html(
                '<br><span style="color: #ef4444;">+₱{} penalty</span>',
                penalty_formatted
            )
        
        grand_total_formatted = '{:,.2f}'.format(obj.grand_total)
        return format_html(
            '<span style="font-family: monospace; font-weight: bold; font-size: 14px;">₱{}</span>{}',
            grand_total_formatted, penalty_html
        )
    financial_summary.short_description = 'Total'
    financial_summary.admin_order_field = 'grand_total'
    
    def status_badge(self, obj):
        colors = {
            'pending': ('#f59e0b', 'white'),
            'approved': ('#3b82f6', 'white'),
            'paid': ('#10b981', 'white'),
            'completed': ('#059669', 'white'),
            'canceled': ('#6b7280', 'white'),
            'declined': ('#ef4444', 'white'),
            'penalty': ('#dc2626', 'white'),
            'unpaid': ('#f97316', 'white'),
        }
        bg, fg = colors.get(obj.status, ('#6b7280', 'white'))
        
        icons = {
            'pending': '⏳',
            'approved': '✓',
            'paid': '💰',
            'completed': '✅',
            'canceled': '✕',
            'declined': '✕',
            'penalty': '⚠️',
        }
        icon = icons.get(obj.status, '')
        
        return format_html(
            '<span style="background-color: {}; color: {}; padding: 4px 12px; '
            'border-radius: 12px; font-size: 11px; font-weight: bold; white-space: nowrap;">'
            '{} {}</span>',
            bg, fg, icon, obj.get_status_display().upper()
        )
    status_badge.short_description = 'Status'
    status_badge.admin_order_field = 'status'
    
    def action_date_display(self, obj):
        action_date = obj.get_action_date()
        if action_date:
            return format_html(
                '<span style="color: #6b7280; font-size: 12px;">{}</span>',
                action_date.strftime('%b %d, %H:%M')
            )
        return format_html('<span style="color: #9ca3af;">—</span>')
    action_date_display.short_description = 'Last Action'
    
    def decline_info_display(self, obj):
        if obj.status != 'declined':
            return format_html('<span style="color: #9ca3af;">N/A</span>')
        
        reasons_html = ''
        if obj.decline_reasons:
            items = format_html_join('', '<li>{}</li>', ((r,) for r in obj.decline_reasons))
            reasons_html = format_html('<p><strong>Reasons:</strong></p><ul>{}</ul>', items)
        elif obj.decline_reason:
            reasons_html = format_html('<p><strong>Reason:</strong> {}</p>', obj.decline_reason)
        
        declined_by = obj.declined_by.username if obj.declined_by else 'N/A'
        declined_at = obj.declined_at.strftime("%b %d, %Y at %H:%M") if obj.declined_at else 'N/A'
        return format_html(
            '<div style="background: #fef2f2; padding: 12px; border-radius: 8px;">'
            '<p><strong>Declined by:</strong> {}</p>'
            '<p><strong>Date:</strong> {}</p>'
            '{}'
            '</div>',
            declined_by,
            declined_at,
            reasons_html,
        )
    decline_info_display.short_description = 'Decline Details'
