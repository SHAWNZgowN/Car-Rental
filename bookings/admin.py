from django.contrib import admin
from django.utils.html import format_html
from django.core.exceptions import ValidationError
from .models import Booking, Payment, PickupLocation, BookingExtension

# Register your models here.
class BookingAdmin(admin.ModelAdmin):
    list_display = ('user', 'car', 'pickup_date', 'pickup_time', 'return_date', 'return_time', 'grand_total', 'status')
    list_filter = ['status']
    readonly_fields = ('grand_total', 'total_price',)
    
admin.site.register(Booking, BookingAdmin)

class PaymentAdmin(admin.ModelAdmin):
    list_display = ('id', 'booking', 'amount', 'status', 'payment_intent_id', 'created_at')
    list_filter = ('status', 'created_at')
    search_fields = ('payment_intent_id', 'booking__id', 'booking__user__username')

admin.site.register(Payment, PaymentAdmin)

@admin.register(PickupLocation)
class PickupLocationAdmin(admin.ModelAdmin):
    list_display = ('name', 'show_map_link', 'latitude', 'longitude')
    search_fields = ('name',)
    
    def show_map_link(self, obj):
        if obj.google_maps_link:
            return format_html(
                '<a href="{}" target="_blank" class="button" style="background-color: #4CAF50; '
                'border: none; color: white; padding: 5px 10px; text-align: center; '
                'text-decoration: none; display: inline-block; border-radius: 4px;">'
                '<i class="fas fa-map-marker-alt"></i> View on Map</a>',
                obj.google_maps_link
            )
        return "No map link available"
    
    show_map_link.short_description = 'Map Link'
    show_map_link.allow_tags = True

    def get_form(self, request, obj=None, **kwargs):
        form = super().get_form(request, obj, **kwargs)
        
        # Add help text for coordinate fields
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
        # Validate coordinates before saving
        if obj.latitude is not None and obj.longitude is not None:
            self.clean_coordinates(obj.latitude, obj.longitude)
        super().save_model(request, obj, form, change)

    class Media:
        css = {
            'all': ['https://cdnjs.cloudflare.com/ajax/libs/font-awesome/5.15.4/css/all.min.css']
        }


@admin.register(BookingExtension)
class BookingExtensionAdmin(admin.ModelAdmin):
    """
    Admin interface for managing booking extensions.
    """
    list_display = (
        'id', 
        'booking_link', 
        'customer_name',
        'extension_period', 
        'number_of_days',
        'total',
        'status_badge',
        'created_at'
    )
    list_filter = ('status', 'created_at', 'reserved_until')
    search_fields = (
        'booking__id', 
        'booking__user__username', 
        'booking__user__email',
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
        'reservation_status'
    )
    ordering = ('-created_at',)
    
    fieldsets = (
        ('Booking Information', {
            'fields': ('booking', 'status')
        }),
        ('Extension Period', {
            'fields': (
                'previous_return_date',
                'new_return_date',
                'number_of_days'
            )
        }),
        ('Financial Details', {
            'fields': (
                'subtotal',
                'driver_fee',
                'convenience_fee',
                'total'
            )
        }),
        ('Payment Information', {
            'fields': (
                'payment_intent_id',
                'receipt_number'
            )
        }),
        ('Reservation Details', {
            'fields': (
                'reserved_until',
                'reservation_status'
            ),
            'classes': ('collapse',)
        }),
        ('Timestamps', {
            'fields': ('created_at', 'updated_at'),
            'classes': ('collapse',)
        })
    )
    
    def booking_link(self, obj):
        """Display clickable link to related booking"""
        if obj.booking:
            return format_html(
                '<a href="/admin/bookings/booking/{}/change/" target="_blank">Booking #{}</a>',
                obj.booking.id,
                obj.booking.id
            )
        return '-'
    booking_link.short_description = 'Booking'
    
    def customer_name(self, obj):
        """Display customer username/email"""
        if obj.booking and obj.booking.user:
            return obj.booking.user.username or obj.booking.user.email
        return '-'
    customer_name.short_description = 'Customer'
    
    def extension_period(self, obj):
        """Display extension date range"""
        return f"{obj.previous_return_date.strftime('%b %d')} → {obj.new_return_date.strftime('%b %d, %Y')}"
    extension_period.short_description = 'Extension Period'
    
    def status_badge(self, obj):
        """Display colored status badge"""
        colors = {
            'pending': '#FFA500',
            'reserved': '#2196F3',
            'paid': '#4CAF50',
            'failed': '#F44336',
            'cancelled': '#9E9E9E'
        }
        color = colors.get(obj.status, '#000000')
        return format_html(
            '<span style="background-color: {}; color: white; padding: 3px 10px; '
            'border-radius: 12px; font-weight: bold; font-size: 11px;">{}</span>',
            color,
            obj.get_status_display().upper()
        )
    status_badge.short_description = 'Status'
    
    def reservation_status(self, obj):
        """Display if reservation is expired (for RESERVED extensions)"""
        if obj.status == BookingExtension.Status.RESERVED:
            if obj.is_reservation_expired():
                return format_html(
                    '<span style="color: red; font-weight: bold;">⚠️ EXPIRED</span>'
                )
            else:
                from django.utils import timezone
                remaining = obj.reserved_until - timezone.now()
                minutes = int(remaining.total_seconds() / 60)
                return format_html(
                    '<span style="color: green;">✓ Active ({} min remaining)</span>',
                    minutes
                )
        return '-'
    reservation_status.short_description = 'Reservation Status'
    
    def has_add_permission(self, request):
        """Prevent manual creation of extensions (should be created via views)"""
        return False
