from django.contrib import admin
from django.utils.html import format_html
from django.core.exceptions import ValidationError
from .models import Booking, Payment, PickupLocation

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
