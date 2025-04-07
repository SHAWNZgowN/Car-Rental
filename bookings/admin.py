from django.contrib import admin
from .models import Booking

# Register your models here.
class BookingAdmin(admin.ModelAdmin):
    list_display = ('user', 'car', 'pickup_date', 'pickup_time', 'return_date', 'return_time', 'grand_total', 'status')
    readonly_fields = ('grand_total', 'total_price',)

admin.site.register(Booking, BookingAdmin)