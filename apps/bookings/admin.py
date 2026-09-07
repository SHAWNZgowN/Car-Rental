from django.contrib import admin
from django.utils.html import format_html
from django.utils import timezone
from django.core.exceptions import ValidationError
from django.urls import reverse
from django.db.models import Sum, Count, Q
from decimal import Decimal
from .models import Booking, Payment, PickupLocation, BookingExtension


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
    
    def get_queryset(self, request):
        qs = super().get_queryset(request)
        return qs.select_related(
            'user', 'user__profile', 'car', 'car_instance', 'driver', 'pickup_location', 'payment'
        )
    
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
            # Walk-in Guest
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
        
        # Date status indicator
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
        
        html = '<div style="background: #fef2f2; padding: 12px; border-radius: 8px;">'
        
        if obj.declined_by:
            html += f'<p><strong>Declined by:</strong> {obj.declined_by.username}</p>'
        if obj.declined_at:
            html += f'<p><strong>Date:</strong> {obj.declined_at.strftime("%b %d, %Y at %H:%M")}</p>'
        if obj.decline_reasons:
            html += '<p><strong>Reasons:</strong></p><ul>'
            for reason in obj.decline_reasons:
                html += f'<li>{reason}</li>'
            html += '</ul>'
        elif obj.decline_reason:
            html += f'<p><strong>Reason:</strong> {obj.decline_reason}</p>'
        
        html += '</div>'
        return format_html(html)
    decline_info_display.short_description = 'Decline Details'
    
    @admin.action(description='Approve selected bookings')
    def approve_bookings(self, request, queryset):
        count = queryset.filter(status='pending').update(status='approved')
        self.message_user(request, f'{count} booking(s) approved.')
    
    @admin.action(description='Mark as completed')
    def mark_as_completed(self, request, queryset):
        count = queryset.filter(status='paid').update(status='completed')
        self.message_user(request, f'{count} booking(s) marked as completed.')
    
    @admin.action(description='Cancel selected bookings')
    def cancel_bookings(self, request, queryset):
        count = queryset.exclude(
            status__in=['completed', 'canceled']
        ).update(status='canceled')
        self.message_user(request, f'{count} booking(s) canceled.')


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


@admin.register(PickupLocation)
class PickupLocationAdmin(admin.ModelAdmin):
    """Enhanced Pickup Location management"""
    
    list_display = (
        'name_display',
        'coordinates_display',
        'map_button',
        'booking_count'
    )
    search_fields = ('name',)
    list_per_page = 20
    
    fieldsets = (
        ('Location Details', {
            'fields': ('name', 'google_maps_link')
        }),
        ('Coordinates', {
            'fields': (('latitude', 'longitude'),),
            'description': 'GPS coordinates for map display'
        }),
    )
    
    def get_queryset(self, request):
        qs = super().get_queryset(request)
        return qs.annotate(
            total_bookings=Count('booking')
        )
    
    def name_display(self, obj):
        return format_html(
            '<span style="font-weight: 500;">📍 {}</span>',
            obj.name
        )
    name_display.short_description = 'Location'
    name_display.admin_order_field = 'name'
    
    def coordinates_display(self, obj):
        if obj.latitude and obj.longitude:
            lat_formatted = '{:.6f}'.format(float(obj.latitude))
            lng_formatted = '{:.6f}'.format(float(obj.longitude))
            return format_html(
                '<span style="font-family: monospace; font-size: 11px; color: #6b7280;">'
                '{}, {}</span>',
                lat_formatted, lng_formatted
            )
        return format_html('<span style="color: #9ca3af;">Not set</span>')
    coordinates_display.short_description = 'Coordinates'
    
    def map_button(self, obj):
        if obj.google_maps_link:
            return format_html(
                '<a href="{}" target="_blank" style="background-color: #10b981; '
                'color: white; padding: 6px 12px; text-decoration: none; '
                'border-radius: 6px; font-size: 12px; font-weight: 500;">'
                '🗺️ Open Map</a>',
                obj.google_maps_link
            )
        return format_html(
            '<span style="color: #9ca3af; font-size: 12px;">No link</span>'
        )
    map_button.short_description = 'Map'
    
    def booking_count(self, obj):
        count = getattr(obj, 'total_bookings', 0)
        if count > 0:
            return format_html(
                '<span style="background: #e0e7ff; color: #4338ca; padding: 2px 8px; '
                'border-radius: 10px; font-size: 11px;">{} bookings</span>',
                count
            )
        return format_html('<span style="color: #9ca3af;">—</span>')
    booking_count.short_description = 'Usage'

    def get_form(self, request, obj=None, **kwargs):
        form = super().get_form(request, obj, **kwargs)
        form.base_fields['latitude'].help_text = 'Enter latitude (between -90 and 90)'
        form.base_fields['longitude'].help_text = 'Enter longitude (between -180 and 180)'
        form.base_fields['google_maps_link'].help_text = 'Paste the complete Google Maps URL'
        return form

    def clean_coordinates(self, latitude, longitude):
        try:
            lat = float(latitude)
            lng = float(longitude)
            if not (-90 <= lat <= 90):
                raise ValidationError('Latitude must be between -90 and 90 degrees')
            if not (-180 <= lng <= 180):
                raise ValidationError('Longitude must be between -180 and 180 degrees')
        except ValueError:
            raise ValidationError('Coordinates must be valid numbers')

    def save_model(self, request, obj, form, change):
        if obj.latitude is not None and obj.longitude is not None:
            self.clean_coordinates(obj.latitude, obj.longitude)
        super().save_model(request, obj, form, change)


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
