from django.contrib import admin
from .models import Booking, Payment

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
