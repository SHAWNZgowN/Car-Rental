from django.contrib import admin
from django.utils.html import format_html
from .models import Car, CarInstance, Driver

@admin.register(Car)
class CarAdmin(admin.ModelAdmin):
    list_display = (
        "name", 
        "brand", 
        "category", 
        "price", 
        "instance_summary",
        "driver_service_status",
        "driver_rate_display"
    )
    list_filter = (
        "brand", 
        "category",
        "driver_available"
    )
    search_fields = ("name", "brand")
    
    fieldsets = (
        ('Basic Information', {
            'fields': ('name', 'brand', 'image', 'category')
        }),
        ('Vehicle Type Details', {
            'fields': ('fuel_type', 'transmission', 'seats', 'price'),
            'description': 'These apply to all instances of this car type'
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
            'description': 'Configure driver service availability and rates for this vehicle type'
        }),
        ('Deprecated Fields (Read-Only)', {
            'fields': ('quantity', 'mileage', 'plate_number', 'status'),
            'classes': ('collapse',),
            'description': 'These fields are obsolete. Instance-specific data is now managed via CarInstance model.'
        }),
    )
    
    readonly_fields = ('quantity', 'mileage', 'plate_number', 'status')

    def instance_summary(self, obj):
        """Display instance counts"""
        total = obj.instance_count()
        available = obj.available_instance_count()
        if available > 0:
            return format_html(
                '<span style="color: #10b981; font-weight: bold;">{} Available</span> / {} Total',
                available, total
            )
        return format_html(
            '<span style="color: #ef4444; font-weight: bold;">0 Available</span> / {} Total',
            total
        )
    instance_summary.short_description = "Instances"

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


@admin.register(CarInstance)
class CarInstanceAdmin(admin.ModelAdmin):
    list_display = (
        "plate_number",
        "car_link",
        "status_badge",
        "mileage_display",
        "current_booking_link",
        "updated_at"
    )
    list_filter = ("status", "car__brand", "car__category")
    search_fields = ("plate_number", "car__name", "car__brand")
    ordering = ("car__name", "plate_number")
    
    fieldsets = (
        ('Instance Identity', {
            'fields': ('car', 'plate_number')
        }),
        ('Instance Status', {
            'fields': ('status', 'mileage')
        }),
        ('Timestamps', {
            'fields': ('created_at', 'updated_at'),
            'classes': ('collapse',)
        }),
    )
    
    readonly_fields = ('created_at', 'updated_at')
    
    def car_link(self, obj):
        """Display car with link to car admin"""
        return format_html(
            '<a href="/admin/rentals/car/{}/change/">{}</a>',
            obj.car.id,
            f"{obj.car.brand} {obj.car.name}"
        )
    car_link.short_description = "Car Type"
    
    def status_badge(self, obj):
        """Display status with colored badge"""
        colors = {
            'available': '#10b981',
            'booked': '#f59e0b',
            'in_use': '#3b82f6',
            'maintenance': '#ef4444'
        }
        color = colors.get(obj.status, '#6b7280')
        return format_html(
            '<span style="background-color: {}; color: white; padding: 4px 12px; border-radius: 12px; font-size: 11px; font-weight: bold;">{}</span>',
            color,
            obj.get_status_display()
        )
    status_badge.short_description = "Status"
    
    def mileage_display(self, obj):
        """Display mileage with formatting"""
        return format_html(
            '<span style="font-family: monospace;">{} km</span>',
            f"{obj.mileage:,}"
        )
    mileage_display.short_description = "Mileage"
    
    def current_booking_link(self, obj):
        """Display current booking if any"""
        booking = obj.bookings.filter(
            status__in=['approved', 'paid', 'in_use']
        ).first()
        
        if booking:
            return format_html(
                '<a href="/admin/bookings/booking/{}/change/">Booking #{}</a><br><small>{}</small>',
                booking.id,
                booking.id,
                booking.user.get_full_name() or booking.user.username
            )
        return format_html('<span style="color: #9ca3af;">—</span>')
    current_booking_link.short_description = "Current Booking"
    
    def get_queryset(self, request):
        """Optimize queryset with select_related"""
        qs = super().get_queryset(request)
        return qs.select_related('car').prefetch_related('bookings')


@admin.register(Driver)
class DriverAdmin(admin.ModelAdmin):
    """Admin interface for managing the global driver pool."""
    
    list_display = (
        "full_name_display",
        "phone_number",
        "status_badge",
        "current_booking_display",
        "created_at"
    )
    list_filter = ("status",)
    search_fields = ("first_name", "last_name", "phone_number")
    ordering = ("last_name", "first_name")
    
    fieldsets = (
        ('Personal Information', {
            'fields': ('first_name', 'last_name', 'phone_number')
        }),
        ('License Documents', {
            'fields': ('license_front', 'license_back'),
            'description': 'Upload front and back images of the driver\'s license'
        }),
        ('Availability', {
            'fields': ('status',),
            'description': 'Set to Unavailable for drivers on leave, sick, etc.'
        }),
        ('Timestamps', {
            'fields': ('created_at', 'updated_at'),
            'classes': ('collapse',)
        }),
    )
    
    readonly_fields = ('created_at', 'updated_at')
    
    def full_name_display(self, obj):
        """Display full name"""
        return obj.full_name
    full_name_display.short_description = "Name"
    full_name_display.admin_order_field = "last_name"
    
    def status_badge(self, obj):
        """Display status with colored badge"""
        if obj.status == Driver.Status.AVAILABLE:
            return format_html(
                '<span style="background-color: #10b981; color: white; padding: 4px 12px; border-radius: 12px; font-size: 11px; font-weight: bold;">✓ Available</span>'
            )
        return format_html(
            '<span style="background-color: #ef4444; color: white; padding: 4px 12px; border-radius: 12px; font-size: 11px; font-weight: bold;">✗ Unavailable</span>'
        )
    status_badge.short_description = "Status"
    
    def current_booking_display(self, obj):
        """Display current active booking if any"""
        from bookings.models import Booking
        
        active_booking = Booking.objects.filter(
            driver=obj,
            status__in=[Booking.Status.APPROVED, Booking.Status.PAID]
        ).first()
        
        if active_booking:
            return format_html(
                '<a href="/admin/bookings/booking/{}/change/">Booking #{}</a><br>'
                '<small>{} → {}</small>',
                active_booking.id,
                active_booking.id,
                active_booking.pickup_date.strftime('%b %d'),
                active_booking.return_date.strftime('%b %d')
            )
        return format_html('<span style="color: #9ca3af;">No active booking</span>')
    current_booking_display.short_description = "Current Booking"