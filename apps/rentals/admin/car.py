from django.contrib import admin
from django.db.models import Count, Q
from django.utils.html import format_html

from apps.rentals.models import Car


@admin.register(Car)
class CarAdmin(admin.ModelAdmin):
    """Enhanced Car Type administration with fleet overview"""

    list_display = (
        'car_display',
        'brand_category',
        'specs_display',
        'price_display',
        'fleet_status',
        'driver_service_display',
    )
    list_filter = (
        'brand',
        'category',
        'transmission',
        'fuel_type',
        'driver_available',
    )
    search_fields = ('name', 'brand')
    ordering = ('brand', 'name')
    list_per_page = 20

    fieldsets = (
        ('Vehicle Information', {'fields': (('name', 'brand'), 'image', 'category')}),
        (
            'Specifications',
            {'fields': (('fuel_type', 'transmission'), ('seats', 'price'))},
        ),
        (
            'Driver Service',
            {
                'fields': (
                    'driver_available',
                    ('driver_price_per_day', 'driver_weekend_rate'),
                    'max_driver_bookings',
                    'driver_notes',
                ),
                'classes': ('collapse',),
                'description': 'Configure driver service options for this vehicle type',
            },
        ),
        (
            'Legacy Fields',
            {
                'fields': ('quantity', 'mileage', 'plate_number', 'status'),
                'classes': ('collapse',),
                'description': '⚠️ Deprecated - Use CarInstance for individual vehicles',
            },
        ),
    )

    readonly_fields = ('quantity', 'mileage', 'plate_number', 'status')

    actions = ['enable_driver_service', 'disable_driver_service']

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        return qs.annotate(
            total_instances=Count('instances'),
            available_instances=Count(
                'instances', filter=Q(instances__status='available')
            ),
            booked_instances=Count('instances', filter=Q(instances__status='booked')),
            in_use_instances=Count('instances', filter=Q(instances__status='in_use')),
        )

    def car_display(self, obj):
        image_html = ''
        if obj.image:
            image_html = format_html(
                '<img src="{}" style="width: 50px; height: 35px; object-fit: cover; '
                'border-radius: 4px; margin-right: 10px; vertical-align: middle;">',
                obj.image.url,
            )
        return format_html(
            '{}{}',
            image_html,
            format_html('<span style="font-weight: 600;">{}</span>', obj.name),
        )

    car_display.short_description = 'Vehicle'
    car_display.admin_order_field = 'name'

    def brand_category(self, obj):
        return format_html(
            '<span style="font-weight: 500;">{}</span><br>'
            '<small style="color: #6b7280; text-transform: uppercase;">{}</small>',
            obj.get_brand_display(),
            obj.get_category_display(),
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
            obj.seats,
        )

    specs_display.short_description = 'Specs'

    def price_display(self, obj):
        price_formatted = '{:,.0f}'.format(obj.price)
        return format_html(
            '<span style="font-family: monospace; font-weight: bold; font-size: 14px;">'
            '₱{}</span><small style="color: #6b7280;">/day</small>',
            price_formatted,
        )

    price_display.short_description = 'Daily Rate'
    price_display.admin_order_field = 'price'

    def fleet_status(self, obj):
        total = getattr(obj, 'total_instances', 0)
        available = getattr(obj, 'available_instances', 0)
        booked = getattr(obj, 'booked_instances', 0)
        in_use = getattr(obj, 'in_use_instances', 0)

        if total == 0:
            return format_html('<span style="color: #ef4444;">No instances</span>')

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
            available_pct,
            booked_pct,
            in_use_pct,
        )

        return format_html(
            '{}<br>'
            '<small style="color: #6b7280;">'
            '<span style="color: #10b981;">●</span> {} '
            '<span style="color: #f59e0b;">●</span> {} '
            '<span style="color: #3b82f6;">●</span> {}</small>',
            bar_html,
            available,
            booked,
            in_use,
        )

    fleet_status.short_description = 'Fleet Status'

    def driver_service_display(self, obj):
        if obj.driver_available:
            weekday_formatted = '{:,.0f}'.format(obj.driver_price_per_day)
            weekend_formatted = '{:,.0f}'.format(obj.driver_weekend_rate)
            return format_html(
                '<span style="color: #10b981;">✓ Available</span><br>'
                '<small style="color: #6b7280;">₱{} / ₱{}</small>',
                weekday_formatted,
                weekend_formatted,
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
