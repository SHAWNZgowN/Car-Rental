from django.contrib import admin
from django.utils.html import format_html
from .models import Car

@admin.register(Car)
class CarAdmin(admin.ModelAdmin):
    list_display = (
        "name", 
        "brand", 
        "category", 
        "price", 
        "driver_service_status",
        "driver_rate_display",
        "status"
    )
    list_filter = (
        "status", 
        "brand", 
        "category",
        "driver_available"
    )
    search_fields = ("name", "brand", "plate_number")
    
    fieldsets = (
        ('Basic Information', {
            'fields': ('name', 'brand', 'image', 'category', 'status', 'plate_number')
        }),
        ('Vehicle Details', {
            'fields': ('fuel_type', 'transmission', 'mileage', 'seats', 'price', 'quantity')
        }),
        ('Driver Service', {
            'fields': (
                'driver_available', 
                'driver_price_per_day',
                'driver_weekend_rate',
                'max_driver_bookings',
                'driver_notes'
            ),
            'classes': ('collapse',),
            'description': 'Configure driver service availability and rates for this vehicle'
        }),
    )

    def driver_service_status(self, obj):
        if obj.driver_available:
            return format_html(
                '<span style="color: #10b981;">✓ Available</span>'
            )
        return format_html(
            '<span style="color: #ef4444;">✗ Not Available</span>'
        )
    driver_service_status.short_description = "Driver Service"

    def driver_rate_display(self, obj):
        if obj.driver_available:
            return format_html(
                '₱{} / ₱{} <span style="color: #6b7280;">(Weekday/Weekend)</span>',
                obj.driver_price_per_day,
                obj.driver_weekend_rate
            )
        return "-"
    driver_rate_display.short_description = "Driver Rates"