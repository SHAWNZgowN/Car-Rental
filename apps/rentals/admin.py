from django.contrib import admin
from django.utils.html import format_html
from django.urls import reverse
from django.db.models import Count, Q
from .models import Car, CarInstance, Driver


@admin.register(Car)
class CarAdmin(admin.ModelAdmin):
    """Enhanced Car Type administration with fleet overview"""
    
    list_display = (
        'car_display',
        'brand_category',
        'specs_display',
        'price_display',
        'fleet_status',
        'driver_service_display'
    )
    list_filter = (
        'brand', 
        'category',
        'transmission',
        'fuel_type',
        'driver_available'
    )
    search_fields = ('name', 'brand')
    ordering = ('brand', 'name')
    list_per_page = 20
    
    fieldsets = (
        ('Vehicle Information', {
            'fields': (('name', 'brand'), 'image', 'category')
        }),
        ('Specifications', {
            'fields': (
                ('fuel_type', 'transmission'),
                ('seats', 'price')
            )
        }),
        ('Driver Service', {
            'fields': (
                'driver_available', 
                ('driver_price_per_day', 'driver_weekend_rate'),
                'max_driver_bookings',
                'driver_notes'
            ),
            'classes': ('collapse',),
            'description': 'Configure driver service options for this vehicle type'
        }),
        ('Legacy Fields', {
            'fields': ('quantity', 'mileage', 'plate_number', 'status'),
            'classes': ('collapse',),
            'description': '⚠️ Deprecated - Use CarInstance for individual vehicles'
        }),
    )
    
    readonly_fields = ('quantity', 'mileage', 'plate_number', 'status')
    
    actions = ['enable_driver_service', 'disable_driver_service']
    
    def get_queryset(self, request):
        qs = super().get_queryset(request)
        return qs.annotate(
            total_instances=Count('instances'),
            available_instances=Count(
                'instances',
                filter=Q(instances__status='available')
            ),
            booked_instances=Count(
                'instances',
                filter=Q(instances__status='booked')
            ),
            in_use_instances=Count(
                'instances',
                filter=Q(instances__status='in_use')
            )
        )
    
    def car_display(self, obj):
        image_html = ''
        if obj.image:
            image_html = format_html(
                '<img src="{}" style="width: 50px; height: 35px; object-fit: cover; '
                'border-radius: 4px; margin-right: 10px; vertical-align: middle;">',
                obj.image.url
            )
        return format_html(
            '{}{}',
            image_html,
            format_html('<span style="font-weight: 600;">{}</span>', obj.name)
        )
    car_display.short_description = 'Vehicle'
    car_display.admin_order_field = 'name'
    
    def brand_category(self, obj):
        return format_html(
            '<span style="font-weight: 500;">{}</span><br>'
            '<small style="color: #6b7280; text-transform: uppercase;">{}</small>',
            obj.get_brand_display(), obj.get_category_display()
        )
    brand_category.short_description = 'Brand / Category'
    brand_category.admin_order_field = 'brand'
    
    def specs_display(self, obj):
        fuel_icons = {'gasoline': '⛽', 'diesel': '🛢️'}
        trans_icons = {'manual': '⚙️', 'automatic': '🅰️'}
        
        return format_html(
            '<span style="font-size: 12px;">'
            '{} {} | {} {} | 👥 {}</span>',
            fuel_icons.get(obj.fuel_type, ''),
            obj.get_fuel_type_display(),
            trans_icons.get(obj.transmission, ''),
            obj.get_transmission_display(),
            obj.seats
        )
    specs_display.short_description = 'Specs'
    
    def price_display(self, obj):
        price_formatted = '{:,.0f}'.format(obj.price)
        return format_html(
            '<span style="font-family: monospace; font-weight: bold; font-size: 14px;">'
            '₱{}</span><small style="color: #6b7280;">/day</small>',
            price_formatted
        )
    price_display.short_description = 'Daily Rate'
    price_display.admin_order_field = 'price'
    
    def fleet_status(self, obj):
        total = getattr(obj, 'total_instances', 0)
        available = getattr(obj, 'available_instances', 0)
        booked = getattr(obj, 'booked_instances', 0)
        in_use = getattr(obj, 'in_use_instances', 0)
        
        if total == 0:
            return format_html(
                '<span style="color: #ef4444;">No instances</span>'
            )
        
        # Visual bar representation
        available_pct = (available / total) * 100 if total > 0 else 0
        booked_pct = (booked / total) * 100 if total > 0 else 0
        in_use_pct = (in_use / total) * 100 if total > 0 else 0
        
        bar_html = format_html(
            '<div style="width: 80px; height: 8px; background: #e5e7eb; border-radius: 4px; overflow: hidden; display: flex;">'
            '<div style="width: {}%; background: #10b981;" title="Available"></div>'
            '<div style="width: {}%; background: #f59e0b;" title="Booked"></div>'
            '<div style="width: {}%; background: #3b82f6;" title="In Use"></div>'
            '</div>',
            available_pct, booked_pct, in_use_pct
        )
        
        return format_html(
            '{}<br>'
            '<small style="color: #6b7280;">'
            '<span style="color: #10b981;">●</span> {} '
            '<span style="color: #f59e0b;">●</span> {} '
            '<span style="color: #3b82f6;">●</span> {}</small>',
            bar_html, available, booked, in_use
        )
    fleet_status.short_description = 'Fleet Status'
    
    def driver_service_display(self, obj):
        if obj.driver_available:
            weekday_formatted = '{:,.0f}'.format(obj.driver_price_per_day)
            weekend_formatted = '{:,.0f}'.format(obj.driver_weekend_rate)
            return format_html(
                '<span style="color: #10b981;">✓ Available</span><br>'
                '<small style="color: #6b7280;">₱{} / ₱{}</small>',
                weekday_formatted, weekend_formatted
            )
        return format_html('<span style="color: #9ca3af;">—</span>')
    driver_service_display.short_description = 'Driver Service'
    
    @admin.action(description='Enable driver service for selected cars')
    def enable_driver_service(self, request, queryset):
        count = queryset.update(driver_available=True)
        self.message_user(request, f'Driver service enabled for {count} car(s).')
    
    @admin.action(description='Disable driver service for selected cars')
    def disable_driver_service(self, request, queryset):
        count = queryset.update(driver_available=False)
        self.message_user(request, f'Driver service disabled for {count} car(s).')


@admin.register(CarInstance)
class CarInstanceAdmin(admin.ModelAdmin):
    """Enhanced CarInstance management for individual vehicles"""
    
    list_display = (
        'plate_display',
        'car_type_display',
        'status_badge',
        'mileage_display',
        'current_booking_display',
        'last_updated'
    )
    list_filter = (
        'status', 
        'car__brand', 
        'car__category'
    )
    search_fields = (
        'plate_number', 
        'car__name', 
        'car__brand'
    )
    ordering = ('car__brand', 'car__name', 'plate_number')
    list_per_page = 25
    autocomplete_fields = ['car']
    
    fieldsets = (
        ('Vehicle Identity', {
            'fields': ('car', 'plate_number')
        }),
        ('Status & Mileage', {
            'fields': (('status', 'mileage'),)
        }),
        ('Timestamps', {
            'fields': ('created_at', 'updated_at'),
            'classes': ('collapse',)
        }),
    )
    
    readonly_fields = ('created_at', 'updated_at')
    
    actions = ['mark_available', 'mark_maintenance']
    
    def get_queryset(self, request):
        qs = super().get_queryset(request)
        return qs.select_related('car').prefetch_related(
            'bookings__user'
        )
    
    def plate_display(self, obj):
        return format_html(
            '<span style="font-family: monospace; font-weight: bold; '
            'background: #f3f4f6; padding: 4px 8px; border-radius: 4px;">{}</span>',
            obj.plate_number
        )
    plate_display.short_description = 'Plate Number'
    plate_display.admin_order_field = 'plate_number'
    
    def car_type_display(self, obj):
        image_html = ''
        if obj.car.image:
            image_html = format_html(
                '<img src="{}" style="width: 40px; height: 28px; object-fit: cover; '
                'border-radius: 3px; margin-right: 8px; vertical-align: middle;">',
                obj.car.image.url
            )
        return format_html(
            '{}<a href="/admin/rentals/car/{}/change/">{} {}</a>',
            image_html, obj.car.id, obj.car.brand.title(), obj.car.name
        )
    car_type_display.short_description = 'Car Type'
    car_type_display.admin_order_field = 'car__name'
    
    def status_badge(self, obj):
        colors = {
            'available': ('#10b981', '✓'),
            'booked': ('#f59e0b', '📅'),
            'in_use': ('#3b82f6', '🚗'),
            'maintenance': ('#ef4444', '🔧')
        }
        color, icon = colors.get(obj.status, ('#6b7280', ''))
        
        return format_html(
            '<span style="background-color: {}; color: white; padding: 4px 12px; '
            'border-radius: 12px; font-size: 11px; font-weight: bold;">{} {}</span>',
            color, icon, obj.get_status_display()
        )
    status_badge.short_description = 'Status'
    status_badge.admin_order_field = 'status'
    
    def mileage_display(self, obj):
        mileage_formatted = '{:,}'.format(obj.mileage)
        return format_html(
            '<span style="font-family: monospace;">{} km</span>',
            mileage_formatted
        )
    mileage_display.short_description = 'Mileage'
    mileage_display.admin_order_field = 'mileage'
    
    def current_booking_display(self, obj):
        booking = obj.bookings.filter(
            status__in=['approved', 'paid']
        ).select_related('user').first()
        
        if booking:
            if booking.user:
                name = booking.user.get_full_name() or booking.user.username
            else:
                name = getattr(booking, 'guest_name', 'Walk-in Guest') or 'Walk-in Guest'
                
            return format_html(
                '<a href="/admin/bookings/booking/{}/change/" '
                'style="font-weight: 500;">#{}</a><br>'
                '<small style="color: #6b7280;">{}</small>',
                booking.id, booking.id, name
            )
        return format_html('<span style="color: #9ca3af;">—</span>')
    current_booking_display.short_description = 'Active Booking'
    
    def last_updated(self, obj):
        return format_html(
            '<span style="color: #6b7280; font-size: 12px;">{}</span>',
            obj.updated_at.strftime('%b %d, %H:%M')
        )
    last_updated.short_description = 'Updated'
    last_updated.admin_order_field = 'updated_at'
    
    @admin.action(description='Mark as available')
    def mark_available(self, request, queryset):
        count = queryset.update(status='available')
        self.message_user(request, f'{count} instance(s) marked as available.')
    
    @admin.action(description='Mark for maintenance')
    def mark_maintenance(self, request, queryset):
        count = queryset.update(status='maintenance')
        self.message_user(request, f'{count} instance(s) marked for maintenance.')


@admin.register(Driver)
class DriverAdmin(admin.ModelAdmin):
    """Enhanced Driver Pool management"""
    
    list_display = (
        'driver_display',
        'phone_display',
        'status_badge',
        'documents_status',
        'current_assignment',
        'time_info'
    )
    list_filter = ('status',)
    search_fields = ('first_name', 'last_name', 'phone_number')
    ordering = ('last_name', 'first_name')
    list_per_page = 20
    
    fieldsets = (
        ('Personal Information', {
            'fields': (
                ('first_name', 'last_name'),
                'phone_number'
            )
        }),
        ('License Documents', {
            'fields': (('license_front', 'license_back'),),
            'description': 'Upload front and back images of driver\'s license'
        }),
        ('Availability', {
            'fields': ('status',),
            'description': 'Set availability status for booking assignments'
        }),
        ('Timestamps', {
            'fields': ('created_at', 'updated_at'),
            'classes': ('collapse',)
        }),
    )
    
    readonly_fields = ('created_at', 'updated_at')
    
    actions = ['mark_available', 'mark_unavailable']
    
    def driver_display(self, obj):
        initials = f"{obj.first_name[0]}{obj.last_name[0]}".upper() if obj.first_name and obj.last_name else "??"
        return format_html(
            '<div style="display: flex; align-items: center;">'
            '<span style="background: #6366f1; color: white; width: 36px; height: 36px; '
            'border-radius: 50%; display: inline-flex; align-items: center; justify-content: center; '
            'font-weight: bold; margin-right: 10px;">{}</span>'
            '<span style="font-weight: 500;">{}</span>'
            '</div>',
            initials, obj.full_name
        )
    driver_display.short_description = 'Driver'
    driver_display.admin_order_field = 'last_name'
    
    def phone_display(self, obj):
        return format_html(
            '<span style="font-family: monospace;">📱 {}</span>',
            obj.phone_number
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
            return format_html(
                '<span style="color: #10b981;">✓ Complete</span>'
            )
        elif obj.license_front or obj.license_back:
            return format_html(
                '<span style="color: #f59e0b;">⚠️ Partial</span>'
            )
        return format_html(
            '<span style="color: #ef4444;">✕ Missing</span>'
        )
    documents_status.short_description = 'Documents'
    
    def current_assignment(self, obj):
        from apps.bookings.models import Booking
        
        active_booking = Booking.objects.filter(
            driver=obj,
            status__in=[Booking.Status.APPROVED, Booking.Status.PAID]
        ).select_related('user', 'car').first()
        
        if active_booking:
            return format_html(
                '<a href="/admin/bookings/booking/{}/change/">'
                'Booking #{}</a><br>'
                '<small style="color: #6b7280;">{} → {}</small>',
                active_booking.id,
                active_booking.id,
                active_booking.pickup_date.strftime('%b %d'),
                active_booking.return_date.strftime('%b %d')
            )
        return format_html('<span style="color: #9ca3af;">No assignment</span>')
    current_assignment.short_description = 'Current Booking'
    
    def time_info(self, obj):
        return format_html(
            '<small style="color: #6b7280;">'
            'Added: {}<br>'
            'Updated: {}</small>',
            obj.created_at.strftime('%b %d, %Y'),
            obj.updated_at.strftime('%b %d, %Y')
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