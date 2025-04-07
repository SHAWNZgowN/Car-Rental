from django.contrib import admin
from .models import Car

# Register the Car model with the Django admin
@admin.register(Car)
class CarAdmin(admin.ModelAdmin):
    list_display = ("name", "brand", "category", "status", "price")
    list_filter = ("status", "brand", "category")
    search_fields = ("name", "brand")