from django.contrib import admin
from django.core.exceptions import ValidationError
from django.db.models import Count
from django.utils.html import format_html

from apps.bookings.models import PickupLocation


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
